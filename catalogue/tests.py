# Compare the stored fixed price exactly, including its fractional currency units.
from decimal import Decimal

# Use model metadata to check that listings have no seller field or reverse user relation.
from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist, ValidationError
# Isolate failed writes in a transaction so each database constraint can be checked in turn.
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

# Use the seeded categories and exercise listings with their individual physical units.
from .models import Category, CategoryName, ListingType, Product, ProductUnit


class ProductTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.get(name=CategoryName.STRING)

    def make_product(self, **changes):
        fields = {
            "category": self.category,
            "name": "Yamaha F310",
            "description": "Acoustic guitar",
            "specifications": {"strings": 6},
            "price": Decimal("8500.00"),
            "image": "products/guitar.jpg",
        }
        return Product.objects.create(**{**fields, **changes})

    def test_store_listing_needs_no_user(self):
        product = self.make_product()
        product.refresh_from_db()
        self.assertEqual(product.listing_type, ListingType.FIXED_PRICE)
        self.assertEqual(product.price, Decimal("8500.00"))
        self.assertEqual(product.specifications, {"strings": 6})
        self.assertEqual(self.category.products.get(), product)
        with self.assertRaises(FieldDoesNotExist):
            Product._meta.get_field("seller")
        self.assertFalse(hasattr(get_user_model(), "products"))

    def test_category_is_required_and_protected(self):
        for category in (None, Category(pk=-1)):
            with self.subTest(category=category), self.assertRaises(ValidationError) as error:
                self.make_product(category=category)
            self.assertIn("category", error.exception.message_dict)
        self.make_product()
        with self.assertRaises(ProtectedError):
            self.category.delete()

    def test_invalid_listing_fields_are_rejected_on_save(self):
        for field, invalid_values in (
            ("name", ("", "   ")),
            ("price", ("0", "-1.00", "0.001")),
            ("specifications", (None, [], ["strings"], "guitar", 6)),
            ("listing_type", ("OTHER",)),
        ):
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError) as error:
                        self.make_product(**{field: value})
                    self.assertIn(field, error.exception.message_dict)

    def test_database_checks_still_apply_when_save_is_bypassed(self):
        product = self.make_product()
        for field, value in (
            ("name", "   "),
            ("price", 0),
            ("specifications", []),
            ("listing_type", "OTHER"),
        ):
            with self.subTest(field=field), self.assertRaises(IntegrityError), transaction.atomic():
                Product.objects.filter(pk=product.pk).update(**{field: value})

    def test_no_inventory_before_units_are_added(self):
        for product in (Product(), self.make_product()):
            self.assertEqual(product.available_units, 0)
            self.assertFalse(product.is_available)
        self.assertFalse(Product.objects.available().exists())

    def test_five_units_two_sold_leave_three_available(self):
        product = self.make_product()
        units = [ProductUnit.objects.create(product=product) for _ in range(5)]
        self.assertTrue(all(not unit.sold for unit in units))
        self.assertEqual(product.available_units, 5)
        for unit in units[:2]:
            unit.sold = True
            unit.save()
        self.assertEqual(product.units.count(), 5)
        self.assertEqual(product.available_units, 3)
        self.assertTrue(product.is_available)

    def test_available_returns_each_in_stock_product_once(self):
        available = self.make_product()
        sold_out = self.make_product()
        self.make_product()  # No units.
        ProductUnit.objects.create(product=available)
        ProductUnit.objects.create(product=available)
        ProductUnit.objects.create(product=sold_out, sold=True)
        self.assertFalse(sold_out.is_available)
        self.assertEqual(sold_out.available_units, 0)
        self.assertEqual(list(Product.objects.available()), [available])

    def test_each_auction_type_allows_edits_but_only_one_unit_even_after_sale(self):
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            with self.subTest(kind=kind):
                price = None if kind == ListingType.AUCTION else "8500.00"
                product = self.make_product(listing_type=kind, price=price)
                unit = ProductUnit.objects.create(product=product)
                with self.assertRaises(ValidationError):
                    ProductUnit.objects.create(product=product)
                unit.sold = True
                unit.save()
                self.assertTrue(product.units.get().sold)
                with self.assertRaises(ValidationError):
                    ProductUnit.objects.create(product=product)
                self.assertEqual(product.units.count(), 1)

    def test_multi_unit_listing_cannot_become_an_auction(self):
        product = self.make_product()
        ProductUnit.objects.create(product=product)
        ProductUnit.objects.create(product=product, sold=True)
        for kind in (ListingType.AUCTION, ListingType.AUCTION_BUY_NOW):
            with self.subTest(kind=kind):
                product.listing_type = kind
                if kind == ListingType.AUCTION:
                    product.price = None
                with self.assertRaises(ValidationError) as error:
                    product.save()
                self.assertIn("listing_type", error.exception.message_dict)
                product.refresh_from_db()
                self.assertEqual(product.listing_type, ListingType.FIXED_PRICE)
