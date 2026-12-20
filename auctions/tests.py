# Start competing auction requests together and simulate dates or failures with patch.
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

# Use a real customer to check that a scheduled auction cannot start with a winner.
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
# Separate model errors from database constraints and test locks on independent connections.
from django.db import IntegrityError, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

# Build real listings so auction validation can check unit counts and sale status.
from catalogue.models import Category, CategoryName, ListingType, Product, ProductUnit
from catalogue.services import save_product_with_stock

# Test scheduling and state changes on the auction model independently of bidding.
from .models import Auction, AuctionStatus


def listing(kind=ListingType.AUCTION):
    category, _ = Category.objects.get_or_create(name=CategoryName.STRING)
    return Product(
        category=category, name="Violin", description="Full size", listing_type=kind,
        price=None if kind == ListingType.AUCTION else 500, image="products/violin.jpg",
    )


def terms(**changes):
    start = timezone.now() + timedelta(hours=1)
    values = {
        "starting_price": 100, "reserve_price": 100, "minimum_increment": 5,
        "start_time": start, "end_time": start + timedelta(days=1),
    }
    return Auction(**{**values, **changes})


class AuctionTests(TestCase):
    def setUp(self):
        self.product = listing()
        self.product.save()
        self.unit = ProductUnit.objects.create(product=self.product)

    def test_price_rules_for_all_listing_types_in_python_and_postgresql(self):
        for kind in ListingType:
            for price in (None, -1, 0, 500):
                with self.subTest(kind=kind, price=price):
                    invalid = price is not None if kind == ListingType.AUCTION else not price or price < 0
                    product = listing(kind)
                    product.price = price
                    if invalid:
                        with self.assertRaises(ValidationError):
                            product.save()
                        with self.assertRaises(IntegrityError), transaction.atomic():
                            Product.objects.filter(pk=self.product.pk).update(listing_type=kind, price=price)
                    else:
                        product.save()
                        product.refresh_from_db()
                        self.assertEqual(product.price, price)

    def test_new_auction_defaults_and_protected_history(self):
        auction = terms(product_unit=self.unit)
        auction.save()
        auction.refresh_from_db()
        self.assertEqual(auction.current_price, auction.starting_price)
        self.assertIsNone(auction.winner_id)
        self.assertEqual(auction.status, AuctionStatus.SCHEDULED)
        self.assertTrue(timezone.is_aware(auction.start_time))
        with self.assertRaises(ProtectedError):
            self.unit.delete()

    def test_invalid_prices_dates_and_initial_state(self):
        user = get_user_model().objects.create_user(
            email="customer@example.com", first_name="Sam", last_name="Lee"
        )
        now = timezone.now()
        for changes in (
            {"starting_price": 0}, {"starting_price": -1}, {"reserve_price": 99},
            {"minimum_increment": 0}, {"minimum_increment": -1}, {"current_price": 120},
            {"winner": user}, {"status": "UNKNOWN"}, {"start_time": now, "end_time": now},
            {"end_time": now}, {"start_time": timezone.make_naive(now)},
            {"end_time": timezone.make_naive(now)}, {"end_time": None},
        ):
            with self.subTest(fields=list(changes)), self.assertRaises(ValidationError):
                terms(product_unit=self.unit, **changes).save()
        self.assertFalse(Auction.objects.exists())

    def test_only_future_starts_can_be_scheduled(self):
        now = timezone.now()
        with patch("auctions.models.timezone.now", return_value=now):
            for start, end in (
                (now - timedelta(days=2), now - timedelta(days=1)),
                (now - timedelta(minutes=1), now + timedelta(hours=1)),
                (now, now + timedelta(hours=1)),
            ):
                with self.subTest(start=start), self.assertRaises(ValidationError) as error:
                    terms(product_unit=self.unit, start_time=start, end_time=end).save()
                self.assertIn("start_time", error.exception.message_dict)
        self.assertFalse(Auction.objects.exists())

    def test_rescheduling_cannot_backdate_or_block_normal_status_changes(self):
        auction = terms(product_unit=self.unit)
        auction.save()
        original = auction.start_time
        auction.start_time = timezone.now() - timedelta(hours=1)
        with self.assertRaises(ValidationError) as error:
            auction.save()
        self.assertIn("start_time", error.exception.message_dict)
        auction.refresh_from_db()
        self.assertEqual(auction.start_time, original)
        with patch("auctions.models.timezone.now", return_value=auction.end_time):
            auction.status = AuctionStatus.UNSOLD
            auction.save()
            auction.status = AuctionStatus.SCHEDULED
            with self.assertRaises(ValidationError):
                auction.save()

    def test_reject_fixed_sold_and_inconsistent_inventory(self):
        fixed = listing(ListingType.FIXED_PRICE)
        fixed.save()
        fixed_unit = ProductUnit.objects.create(product=fixed)
        with self.assertRaises(ValidationError):
            terms(product_unit=fixed_unit).save()
        self.unit.sold = True
        self.unit.save()
        with self.assertRaises(ValidationError):
            terms(product_unit=self.unit).save()
        # Simulate existing invalid data inserted outside normal model validation.
        extra = ProductUnit.objects.bulk_create([ProductUnit(product=self.product)])[0]
        with self.assertRaises(ValidationError):
            terms(product_unit=extra).save()

    def test_ongoing_round_blocks_relisting_and_manual_sale(self):
        auction = terms(product_unit=self.unit)
        auction.save()
        for status in (AuctionStatus.SCHEDULED, AuctionStatus.ACTIVE, AuctionStatus.AWAITING_PAYMENT):
            with self.subTest(status=status):
                auction.status = status
                auction.save()
                with self.assertRaises(ValidationError):
                    terms(product_unit=self.unit).save()
                with self.assertRaises(ValidationError):
                    self.unit.sold = True
                    self.unit.save()
                self.unit.refresh_from_db()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Auction.objects.bulk_create([terms(product_unit=self.unit, current_price=100)])

    def test_unsold_and_cancelled_rounds_do_not_block_new_auction(self):
        for status in (AuctionStatus.UNSOLD, AuctionStatus.CANCELLED):
            auction = terms(product_unit=self.unit)
            auction.save()
            auction.status = status
            auction.save()
        terms(product_unit=self.unit).save()
        self.assertEqual(self.unit.auctions.count(), 3)

    def test_database_checks_when_validation_is_bypassed(self):
        auction = terms(product_unit=self.unit)
        auction.save()
        for changes in (
            {"status": "INVALID"}, {"starting_price": 0, "current_price": 0},
            {"reserve_price": 99}, {"minimum_increment": 0}, {"current_price": 101},
            {"end_time": auction.start_time},
        ):
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                Auction.objects.filter(pk=auction.pk).update(**changes)

    def test_locked_terms_and_unit_cannot_be_edited(self):
        auction = terms(product_unit=self.unit)
        auction.save()
        auction.status = AuctionStatus.ACTIVE
        auction.save()
        auction.minimum_increment = 30
        with self.assertRaises(ValidationError):
            auction.save()
        auction.refresh_from_db()
        other = listing()
        other.save()
        auction.product_unit = ProductUnit.objects.create(product=other)
        with self.assertRaises(ValidationError):
            auction.save()

    def test_service_rejects_missing_terms_and_rolls_back_failed_auction(self):
        with self.assertRaises(ValidationError):
            save_product_with_stock(listing(), 1)
        with self.assertRaises(ValidationError):
            save_product_with_stock(listing(), 1, auction=terms(reserve_price=1))
        with patch.object(Auction, "save", side_effect=IntegrityError("Simulated failure")):
            with self.assertRaises(IntegrityError):
                save_product_with_stock(listing(), 1, auction=terms())
        self.assertEqual(list(Product.objects.all()), [self.product])
        self.assertEqual(list(ProductUnit.objects.all()), [self.unit])
        self.assertFalse(Auction.objects.exists())


@skipUnlessDBFeature("has_select_for_update")
class AuctionConcurrencyTests(TransactionTestCase):
    def test_only_one_concurrent_auction_can_be_created(self):
        product = listing()
        product.save()
        unit = ProductUnit.objects.create(product=product)
        ready = Barrier(2, timeout=10)

        def schedule():
            try:
                auction = terms(product_unit_id=unit.pk)
                ready.wait()
                auction.save()
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(schedule) for _ in range(2)]
            self.assertCountEqual([f.result(timeout=15) for f in futures], [True, False])
        self.assertEqual(unit.auctions.count(), 1)
