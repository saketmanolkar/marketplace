# Use a barrier to coordinate stock updates and patch to simulate a partial insert.
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

# Distinguish a rejected quantity from a database failure during a batch.
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connections
# Override the stock limit locally and use separate transactions for lock tests.
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

# Race restocking against converting the same listing to a single-unit auction.
from auctions.models import Auction

from .models import Category, CategoryName, ListingType, Product, ProductUnit
from .services import save_product_with_stock


def upcoming_auction():
    start = timezone.now() + timedelta(days=1)
    return Auction(
        starting_price=100, reserve_price=150, minimum_increment=5,
        start_time=start, end_time=start + timedelta(hours=2),
    )


def new_listing():
    category, _ = Category.objects.get_or_create(name=CategoryName.STRING)
    return Product(
        category=category, name="Guitar", description="Acoustic", price="500.00",
        image="products/guitar.jpg",
    )


class InventoryTests(TestCase):
    @override_settings(CATALOGUE_MAX_UNITS_PER_SAVE=3)
    def test_service_checks_quantities_even_without_an_admin_form(self):
        product = new_listing()
        for value in (0, -1, 4, 1.5, True, "2"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                save_product_with_stock(product, value)
        product.listing_type = ListingType.AUCTION
        product.price = None
        with self.assertRaises(ValidationError):
            save_product_with_stock(product, 2, auction=upcoming_auction())
        self.assertFalse(Product.objects.exists())
        save_product_with_stock(product, 1, auction=upcoming_auction())
        with self.assertRaises(ValidationError):
            save_product_with_stock(product, 1)
        self.assertEqual(product.units.count(), 1)

    def test_failed_batch_rolls_back_new_product_and_partial_inventory(self):
        with patch.object(ProductUnit.objects, "bulk_create", self.fail_after_one_unit):
            with self.assertRaises(IntegrityError):
                save_product_with_stock(new_listing(), 5)
        self.assertFalse(Product.objects.exists())
        self.assertFalse(ProductUnit.objects.exists())

    def test_failed_restock_rolls_back_product_edit_and_partial_inventory(self):
        product = new_listing()
        save_product_with_stock(product, 1)
        original = product.units.get()
        product.name = "Edited"
        with patch.object(ProductUnit.objects, "bulk_create", self.fail_after_one_unit):
            with self.assertRaises(IntegrityError):
                save_product_with_stock(product, 10)
        product.refresh_from_db()
        self.assertEqual(product.name, "Guitar")
        self.assertEqual(product.units.get(), original)

    @staticmethod
    # Write a real row before failing so a missing rollback would leave visible stock.
    def fail_after_one_unit(units, **kwargs):
        units[0].save()
        raise IntegrityError("Simulated batch failure")


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentStockTests(TransactionTestCase):
    def setUp(self):
        self.product = new_listing()
        save_product_with_stock(self.product, 1)

    def run_together(self, first, second):
        # Each thread reads the original product on its own database connection.
        ready = Barrier(2, timeout=10)

        def submit(kind, quantity):
            try:
                product = Product.objects.get(pk=self.product.pk)
                product.listing_type = kind
                auction = None
                if kind == ListingType.AUCTION:
                    product.price = None
                    auction = upcoming_auction()
                ready.wait()
                save_product_with_stock(product, quantity, auction=auction)
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(submit, *args) for args in (first, second)]
            return [task.result(timeout=15) for task in tasks]

    def test_simultaneous_fixed_price_restock_keeps_both_batches(self):
        results = self.run_together((ListingType.FIXED_PRICE, 2), (ListingType.FIXED_PRICE, 3))
        self.assertEqual(results, [True, True])
        self.assertEqual(self.product.available_units, 6)

    def test_restock_and_auction_conversion_cannot_both_succeed(self):
        restocked, converted = self.run_together(
            (ListingType.FIXED_PRICE, 1), (ListingType.AUCTION, 0)
        )
        self.assertNotEqual(restocked, converted)
        self.product.refresh_from_db()
        expected_type = ListingType.FIXED_PRICE if restocked else ListingType.AUCTION
        self.assertEqual(self.product.listing_type, expected_type)
        self.assertEqual(self.product.units.count(), 2 if restocked else 1)
        self.assertEqual(Auction.objects.count(), int(converted))
