# Run bids on separate threads and synchronize their start with a barrier.
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
from decimal import Decimal
# Pass PostgreSQL connection IDs back to the test and time lock waits with a monotonic clock.
from queue import Queue
from threading import Barrier
from time import monotonic
# Simulate clock boundaries and failures that must roll back the entire bid.
from unittest.mock import patch

# Exercise real customer accounts and Django's anonymous visitor case.
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
# TransactionTestCase allows separate connections to see committed writes and contend for locks.
from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

# Build real listings and verify bidding leaves inventory, carts and orders alone.
from catalogue.models import ListingType, Product, ProductUnit
from catalogue.services import save_product_with_stock
from orders.models import Cart, CartItem, Order, OrderItem, PurchaseType

# Use the shared auction fixtures and call the same service a future view would call.
from .models import Auction, AuctionStatus, Bid
from .services import place_bid
from .tests import listing, terms


def customer(number, **flags):
    return get_user_model().objects.create_user(
        email=f"customer{number}@example.com", first_name="Sam", last_name="Lee", **flags
    )


def active_auction(kind=ListingType.AUCTION):
    # Schedule a future start on a simulated earlier clock, then activate at real time.
    with patch("auctions.models.timezone.now", return_value=timezone.now() - timedelta(hours=2)):
        auction = terms(starting_price=1000, reserve_price=2000, minimum_increment=100)
        save_product_with_stock(listing(kind), 1, auction=auction)
    auction.status = AuctionStatus.ACTIVE
    auction.save()
    auction.refresh_from_db()
    return auction


class BidPlacementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.auction = active_auction()
        cls.first = customer(1)
        cls.second = customer(2)

    def bid(self, amount, **changes):
        values = {"auction_id": self.auction.pk, "bidder": self.first, "amount": amount}
        return place_bid(**{**values, **changes})

    def assert_rejected(self, code, amount=1000, **changes):
        # Every rejection must leave both sides of the transaction untouched.
        before = list(Bid.objects.order_by("pk").values())
        prices = list(Auction.objects.order_by("pk").values())
        with self.assertRaises(ValidationError) as error:
            self.bid(amount, **changes)
        self.assertEqual(error.exception.code, code)
        self.assertEqual(list(Bid.objects.order_by("pk").values()), before)
        self.assertEqual(list(Auction.objects.order_by("pk").values()), prices)
        return error.exception

    def test_first_bid_at_starting_price_returns_record_and_updates_timestamp(self):
        before = self.auction.updated_at
        bid = self.bid(1000)
        self.assertIsInstance(bid, Bid)
        self.assertEqual(Bid.objects.get(), bid)
        self.assertEqual(bid.auction, self.auction)
        self.assertEqual(bid.bidder, self.first)
        self.assertEqual(bid.amount, Decimal("1000.00"))
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, bid.amount)
        self.assertGreater(self.auction.updated_at, before)

    def test_first_bid_above_start_but_below_reserve(self):
        bid = self.bid("1050.23")
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.current_price, Decimal("1050.23"))
        self.assertLess(bid.amount, self.auction.reserve_price)

    def test_minimum_increments_repeat_bids_and_immutable_history(self):
        error = self.assert_rejected("below_starting_price", 900)
        self.assertEqual(error.params["minimum"], 1000)
        self.assertNotIn("2000", str(error))
        first = self.bid(Decimal("1000.00"))
        for amount in (1000, "1050", "1099.99"):
            error = self.assert_rejected("below_minimum_bid", amount, bidder=self.second)
            self.assertEqual(error.params["minimum"], 1100)
        self.bid("1100.00", bidder=self.second)
        self.bid(1500, bidder=self.second)
        self.assert_rejected("below_minimum_bid", 1550)
        self.bid(1600)
        history = self.auction.bids.order_by("id").values_list("bidder_id", "amount")
        self.assertEqual(
            list(history),
            [
                (self.first.pk, 1000),
                (self.second.pk, 1100),
                (self.second.pk, 1500),
                (self.first.pk, 1600),
            ],
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.filter(pk=first.pk).update(amount=3000)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Bid.objects.filter(pk=first.pk).delete()
        first.refresh_from_db()
        self.assertEqual(first.amount, 1000)

    def test_one_customer_can_bid_on_both_listing_types_without_buy_now_ceiling(self):
        other = active_auction(ListingType.AUCTION_BUY_NOW)
        product = other.product_unit.product
        price = product.price
        self.bid(1100)
        bid = self.bid("9999999999.99", auction_id=other.pk)
        self.assertGreater(bid.amount, price)
        product.refresh_from_db()
        self.assertEqual(product.price, price)
        self.assertEqual(product.listing_type, ListingType.AUCTION_BUY_NOW)
        self.assertCountEqual(
            self.first.bids.values_list("auction_id", flat=True), [self.auction.pk, other.pk]
        )

    def test_bid_only_changes_price_timestamp_and_bid_history(self):
        fixed = listing(ListingType.FIXED_PRICE)
        save_product_with_stock(fixed, 1)
        cart = Cart.objects.create(user=self.first)
        CartItem.objects.create(cart=cart, product=fixed, quantity=1)
        order = Order.objects.create(user=self.first, total_amount=500)
        OrderItem.objects.create(
            order=order,
            product_unit=fixed.units.get(),
            purchase_price=500,
            purchase_type=PurchaseType.FIXED_PRICE,
        )
        models = (Cart, CartItem, Order, OrderItem, Product, ProductUnit)
        before = [list(model.objects.order_by("pk").values()) for model in models]
        original = Auction.objects.values().get()
        self.bid(1300)
        self.assertEqual(before, [list(model.objects.order_by("pk").values()) for model in models])
        updated = Auction.objects.values().get()
        self.assertEqual(updated["current_price"], 1300)
        changed = {key for key in original if updated[key] != original[key]}
        self.assertEqual(changed, {"updated_at", "current_price"})

    def test_reject_anonymous_unsaved_and_wrong_model(self):
        self.assert_rejected("authentication_required", bidder=AnonymousUser())
        self.assert_rejected("authentication_required", bidder=None)
        self.assert_rejected("invalid_bidder", bidder=get_user_model()(pk=self.first.pk))
        self.assert_rejected("authentication_required", bidder=self.auction)

    def test_reject_deleted_user_even_with_stale_primary_key(self):
        get_user_model().objects.filter(pk=self.first.pk).delete()
        self.assert_rejected("invalid_bidder")

    def test_reject_inactive_and_administrative_accounts(self):
        self.assert_rejected("inactive_bidder", bidder=customer(3, is_active=False))
        self.assert_rejected("admin_bidder", bidder=customer(4, is_staff=True))
        self.assert_rejected("admin_bidder", bidder=customer(5, is_superuser=True))
        admin = get_user_model().objects.create_superuser(
            email="admin@example.com", first_name="Alex", last_name="Lee"
        )
        self.assert_rejected("admin_bidder", bidder=admin)

    def test_recheck_stale_bidder_flags(self):
        account = get_user_model().objects.filter(pk=self.first.pk)
        account.update(is_active=False)
        self.assertTrue(self.first.is_active)
        self.assert_rejected("inactive_bidder")
        account.update(is_active=True, is_staff=True)
        self.assert_rejected("admin_bidder")
        account.update(is_staff=False, is_superuser=True)
        self.assert_rejected("admin_bidder")

    def test_missing_and_invalid_auction_ids(self):
        for key in (-1, None, False, "missing", 1.5):
            with self.subTest(key=key):
                self.assert_rejected("auction_not_found", auction_id=key)

    def test_every_non_active_status_is_rejected(self):
        for status in AuctionStatus:
            if status != AuctionStatus.ACTIVE:
                with self.subTest(status=status):
                    Auction.objects.filter(pk=self.auction.pk).update(status=status)
                    self.assert_rejected("auction_not_active")

    def test_window_includes_start_and_excludes_end(self):
        start, end = self.auction.start_time, self.auction.end_time
        tick = timedelta(microseconds=1)
        with patch("auctions.services.timezone.now", return_value=start - tick):
            self.assert_rejected("auction_not_started")
        with patch("auctions.services.timezone.now", return_value=start):
            self.bid(1000)
        with patch("auctions.services.timezone.now", return_value=end - tick):
            self.bid(1100)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end + timedelta(minutes=2))
        end = self.auction.end_time
        for moment in (end, end + tick):
            with patch("auctions.services.timezone.now", return_value=moment):
                self.assert_rejected("auction_expired", 1200)

    def test_sold_unit(self):
        ProductUnit.objects.filter(pk=self.auction.product_unit_id).update(sold=True)
        self.assert_rejected("unit_sold")

    def test_fixed_price_listing(self):
        Product.objects.filter(pk=self.auction.product_unit.product_id).update(
            listing_type=ListingType.FIXED_PRICE, price=500
        )
        self.assert_rejected("invalid_listing_type")

    def test_invalid_amounts_are_never_rounded(self):
        for amount in (
            None,
            "",
            " ",
            "abc",
            "1_000",
            "10..5",
            [],
            True,
            False,
            1100.0,
            -1,
            0,
            "0.00",
            Decimal("-0.01"),
            "1000.001",
            Decimal("1200.000"),
            "10000000000.00",
            "1000000000000",
            "NaN",
            "Infinity",
            "-Infinity",
            Decimal("NaN"),
            Decimal("sNaN"),
            Decimal("Infinity"),
            float("nan"),
            float("inf"),
        ):
            with self.subTest(amount=amount):
                self.assert_rejected("invalid_amount", amount)

    def test_price_without_bid_history_must_equal_starting_price(self):
        Auction.objects.filter(pk=self.auction.pk).update(current_price=1400)
        self.assert_rejected("inconsistent_price", 1600)

    def test_stored_price_above_or_below_highest_bid_is_rejected(self):
        Bid.objects.create(auction=self.auction, bidder=self.first, amount=1500)
        self.assert_rejected("inconsistent_price", 1100)
        Auction.objects.filter(pk=self.auction.pk).update(current_price=1600)
        self.assert_rejected("inconsistent_price", 1800)

    def test_latest_bid_cannot_be_lower_than_the_highest(self):
        self.bid(1500)
        Bid.objects.create(auction=self.auction, bidder=self.second, amount=1100)
        self.assert_rejected("inconsistent_price", 1700)

    def test_auction_save_failure_after_bid_insert_rolls_back(self):
        self.bid(1100)
        before = Auction.objects.values().get()
        save = Auction.save

        def fail_save(auction, **kwargs):
            self.assertEqual(auction.bids.count(), 2)
            save(auction, **kwargs)
            self.assertEqual(Auction.objects.get(pk=auction.pk).current_price, 1300)
            raise IntegrityError("Simulated price update failure")

        with patch.object(Auction, "save", fail_save), self.assertRaises(IntegrityError):
            self.bid(1300, bidder=self.second)
        self.assertEqual(Auction.objects.values().get(), before)
        self.assertEqual(self.auction.bids.get().amount, 1100)


@skipUnlessDBFeature("has_select_for_update")
class BidConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.auction = active_auction()
        self.customers = [customer(i) for i in range(5)]

    def submit(self, auction_id, bidder, amount, *, barrier=None, pid_queue=None):
        # Django gives each thread a separate database connection.
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SET statement_timeout = '15s'")
                if pid_queue is not None:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(cursor.fetchone()[0])
            if barrier is not None:
                barrier.wait()
            try:
                place_bid(auction_id=auction_id, bidder=bidder, amount=amount)
            except ValidationError as error:
                return error.code
            return "accepted"
        finally:
            connections.close_all()

    # The database decides which bidder goes first. Check accepted rows against each worker's result.
    def race(self, amounts):
        barrier = Barrier(len(amounts), timeout=10)
        with ThreadPoolExecutor(max_workers=len(amounts)) as pool:
            tasks = [
                pool.submit(
                    self.submit, self.auction.pk, self.customers[i], amount, barrier=barrier
                )
                for i, amount in enumerate(amounts)
            ]
            results = [task.result(timeout=20) for task in tasks]

        # Check every accepted bidder and amount, regardless of who acquired the lock first.
        accepted = [
            (self.customers[i].pk, amounts[i])
            for i, result in enumerate(results)
            if result == "accepted"
        ]
        self.assertCountEqual(
            self.auction.bids.exclude(bidder=self.customers[-1]).values_list("bidder_id", "amount"),
            accepted,
        )
        return results

    def opening_bid(self):
        # Reserve the last customer for the pre-existing bid in race tests.
        place_bid(auction_id=self.auction.pk, bidder=self.customers[-1], amount=1000)

    def assert_history(self, amounts, auction=None):
        auction = auction or self.auction
        auction.refresh_from_db()
        self.assertEqual(auction.current_price, amounts[-1] if amounts else auction.starting_price)
        self.assertEqual(
            list(auction.bids.order_by("id").values_list("amount", flat=True)), amounts
        )

    def test_identical_bids_only_one_succeeds(self):
        self.opening_bid()
        results = self.race([1100, 1100])
        self.assertCountEqual(results, ["accepted", "below_minimum_bid"])
        self.assert_history([1000, 1100])

    def test_different_bids_highest_always_succeeds(self):
        self.opening_bid()
        low, high = self.race([1100, 1200])
        self.assertEqual(high, "accepted")
        self.assertIn(low, ("accepted", "below_minimum_bid"))
        self.assert_history([1000, 1100, 1200] if low == "accepted" else [1000, 1200])

    def test_multiple_bidders_only_increasing_bids_are_recorded(self):
        self.opening_bid()
        amounts = [1300, 1100, 1400, 1200]
        results = self.race(amounts)
        self.assertEqual(results[2], "accepted")
        self.assertEqual(set(results) - {"accepted", "below_minimum_bid"}, set())
        accepted = sorted(
            amount for amount, result in zip(amounts, results) if result == "accepted"
        )
        self.assertEqual(results.count("below_minimum_bid"), len(amounts) - len(accepted))
        self.assert_history([1000, *accepted])

    def test_competing_first_bids_at_starting_price(self):
        results = self.race([1000, 1000])
        self.assertCountEqual(results, ["accepted", "below_minimum_bid"])
        self.assert_history([1000])

    # Keep the product locked in the calling transaction until the worker is waiting.
    def blocked_bid(self, pool, amount):
        # The caller holds the product until its transaction exits. Observe an actual
        # PostgreSQL lock wait before changing state, rather than guessing a delay.
        unit = self.auction.product_unit
        Product.objects.select_for_update().get(pk=unit.product_id)
        pid_queue = Queue()
        worker = pool.submit(
            self.submit, self.auction.pk, self.customers[0], amount, pid_queue=pid_queue
        )
        pid = pid_queue.get(timeout=5)
        deadline = monotonic() + 5
        with connection.cursor() as cursor:
            while monotonic() < deadline:
                cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                if cursor.fetchone()[0]:
                    break
                # Bound the polling rate while PostgreSQL reports the lock state.
                if wait([worker], timeout=0.01).done:
                    self.fail(f"Bid finished before waiting for the product: {worker.result()}")
            else:
                self.fail("PostgreSQL did not report a blocked bidder.")

        # The waiting service must not already hold either downstream lock.
        ProductUnit.objects.select_for_update(nowait=True).get(pk=unit.pk)
        Auction.objects.select_for_update(nowait=True).get(pk=self.auction.pk)
        return worker

    def test_waiting_bid_uses_newly_committed_price(self):
        self.opening_bid()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                waiting = self.blocked_bid(pool, 1100)
                place_bid(auction_id=self.auction.pk, bidder=self.customers[1], amount=1200)
            self.assertEqual(waiting.result(timeout=15), "below_minimum_bid")
        self.assert_history([1000, 1200])

    def test_auction_expires_while_waiting(self):
        with patch("auctions.services.timezone") as clock, ThreadPoolExecutor(
            max_workers=1
        ) as pool:
            clock.now.return_value = self.auction.end_time - timedelta(seconds=1)
            with transaction.atomic():
                waiting = self.blocked_bid(pool, 1000)
                clock.now.return_value = self.auction.end_time
            self.assertEqual(waiting.result(timeout=15), "auction_expired")
        self.assert_history([])

    def test_waiting_bid_sees_account_deactivation(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                waiting = self.blocked_bid(pool, 1000)
                get_user_model().objects.filter(pk=self.customers[0].pk).update(is_active=False)
            self.assertEqual(waiting.result(timeout=15), "inactive_bidder")
        self.assert_history([])

    def test_separate_auction_completes_while_first_is_blocked(self):
        other = active_auction(ListingType.AUCTION_BUY_NOW)
        with ThreadPoolExecutor(max_workers=2) as pool:
            with transaction.atomic():
                waiting = self.blocked_bid(pool, 1000)
                independent = pool.submit(self.submit, other.pk, self.customers[0], 1500)
                self.assertEqual(independent.result(timeout=5), "accepted")
                self.assertFalse(waiting.done())
                self.assert_history([1500], other)
            self.assertEqual(waiting.result(timeout=15), "accepted")
        self.assert_history([1000])
        self.assert_history([1500], other)
