# Use synchronized worker threads to race closing against bidding and other closers.
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
# Capture command output in memory and pass connection IDs between test threads.
from io import StringIO
from queue import Queue
from threading import Barrier
# Use a monotonic clock for test timeouts even while patching the auction clock.
from time import monotonic
from unittest.mock import patch

# Inspect admin stock counts and invoke the worker through Django's command dispatcher.
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
# Exercise rollback, connection failures and real PostgreSQL row locks.
from django.db import IntegrityError, OperationalError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature

# Check the effect of a winner on availability before any order exists.
from catalogue.models import ListingType, Product, ProductUnit
from catalogue.services import save_product_with_stock
from orders.models import Order, OrderItem

# Reuse the same customers, listings and active rounds as the bid placement tests.
from .models import Auction, AuctionStatus, Bid
from .services import advance_auction, place_bid, process_due_auctions
from .test_bid_placement import active_auction, customer
from .tests import listing, terms


def scheduled_auction():
    auction = terms(starting_price=1000, reserve_price=2000, minimum_increment=100)
    save_product_with_stock(listing(), 1, auction=auction)
    return auction


# Freeze service time so an exact start or end can be tested without waiting.
def at(moment):
    return patch("auctions.services.timezone.now", return_value=moment)


class LifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.auction = scheduled_auction()
        cls.first = customer(1)
        cls.second = customer(2)

    def advance(self, moment):
        with at(moment):
            result = advance_auction(self.auction.pk)
        self.auction.refresh_from_db()
        return result

    def test_future_then_exact_start_then_active_before_end(self):
        original = self.auction.updated_at
        self.assertIsNone(self.advance(self.auction.start_time - timedelta(microseconds=1)))
        self.assertEqual(self.auction.status, AuctionStatus.SCHEDULED)
        self.assertEqual(self.auction.updated_at, original)
        self.assertEqual(self.advance(self.auction.start_time), AuctionStatus.ACTIVE)
        self.assertEqual(self.auction.status, AuctionStatus.ACTIVE)
        self.assertIsNone(self.advance(self.auction.end_time - timedelta(microseconds=1)))
        self.assertEqual(self.auction.status, AuctionStatus.ACTIVE)

    def test_missed_auction_closes_directly(self):
        self.assertEqual(
            self.advance(self.auction.end_time + timedelta(days=1)), AuctionStatus.UNSOLD
        )
        self.assertIsNone(self.auction.winner_id)
        self.assertTrue(self.auction.product_unit.product.is_available)

    def test_no_bids_at_exact_end(self):
        self.advance(self.auction.start_time)
        self.assertEqual(self.advance(self.auction.end_time), AuctionStatus.UNSOLD)
        self.assertIsNone(self.auction.winner_id)
        self.assertFalse(self.auction.product_unit.sold)

    def test_closed_or_reserved_states_are_untouched(self):
        for status in (
            AuctionStatus.CANCELLED,
            AuctionStatus.UNSOLD,
            AuctionStatus.SOLD,
            AuctionStatus.AWAITING_PAYMENT,
        ):
            with self.subTest(status=status):
                Auction.objects.filter(pk=self.auction.pk).update(status=status)
                before = Auction.objects.values().get()
                self.assertIsNone(self.advance(self.auction.start_time))
                self.assertIsNone(self.advance(self.auction.end_time))
                self.assertEqual(Auction.objects.values().get(), before)

    def test_highest_below_reserve_leaves_no_winner(self):
        self.advance(self.auction.start_time)
        with at(self.auction.start_time):
            place_bid(auction_id=self.auction.pk, bidder=self.first, amount=1999)
        self.assertEqual(self.advance(self.auction.end_time), AuctionStatus.UNSOLD)
        self.assertIsNone(self.auction.winner_id)
        self.assertTrue(self.auction.product_unit.product.is_available)

    def test_reserve_met_reserves_unsold_unit_without_creating_order(self):
        self.advance(self.auction.start_time)
        with at(self.auction.start_time):
            place_bid(auction_id=self.auction.pk, bidder=self.first, amount=1000)
            place_bid(auction_id=self.auction.pk, bidder=self.second, amount=2000)
        history = list(Bid.objects.order_by("pk").values())
        self.assertEqual(self.advance(self.auction.end_time), AuctionStatus.AWAITING_PAYMENT)
        self.assertEqual(self.auction.winner, self.second)
        self.assertEqual(self.auction.current_price, 2000)
        unit = self.auction.product_unit
        self.assertFalse(unit.sold)
        self.assertFalse(unit.product.is_available)
        self.assertEqual(unit.product.available_units, 0)
        self.assertFalse(Product.objects.available().filter(pk=unit.product_id).exists())
        product_admin = admin.site.get_model_admin(Product)
        product = product_admin.get_queryset(None).get(pk=unit.product_id)
        self.assertEqual(
            (
                product_admin.total_units(product),
                product_admin.sold_units(product),
                product_admin.stock(product),
            ),
            (1, 0, 0),
        )
        with self.assertRaises(ValidationError):
            terms(product_unit=unit).save()
        self.assertFalse(Order.objects.exists())
        self.assertFalse(OrderItem.objects.exists())
        before = Auction.objects.values().get()
        self.assertIsNone(self.advance(self.auction.end_time + timedelta(hours=1)))
        self.assertEqual(Auction.objects.values().get(), before)
        self.assertEqual(list(Bid.objects.order_by("pk").values()), history)

    def test_closure_uses_highest_record_even_if_cached_price_and_latest_bid_differ(self):
        self.advance(self.auction.start_time)
        # Direct Bid inserts deliberately leave the price unchanged.
        Bid.objects.create(auction=self.auction, bidder=self.first, amount=2600)
        Bid.objects.create(auction=self.auction, bidder=self.second, amount=2200)
        self.advance(self.auction.end_time)
        self.assertEqual(self.auction.status, AuctionStatus.AWAITING_PAYMENT)
        self.assertEqual(self.auction.winner, self.first)
        self.assertEqual(self.auction.current_price, 2600)

    def test_failed_close_rolls_back_winner_and_status(self):
        self.advance(self.auction.start_time)
        Bid.objects.create(auction=self.auction, bidder=self.first, amount=2500)
        before = Auction.objects.values().get()
        save = Auction.save

        def fail_after_save(instance, **kwargs):
            save(instance, **kwargs)
            raise IntegrityError("Simulated failure")

        with patch.object(Auction, "save", fail_after_save), self.assertRaises(IntegrityError):
            self.advance(self.auction.end_time)
        self.assertEqual(Auction.objects.values().get(), before)


# Each accepted late bid extends the current deadline, including previous extensions.
class AntiSnipingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.auction = active_auction(ListingType.AUCTION_BUY_NOW)
        cls.customer = customer(1)

    def bid(self, moment, amount):
        with at(moment):
            return place_bid(auction_id=self.auction.pk, bidder=self.customer, amount=amount)

    def test_just_outside_window_does_not_extend(self):
        end = self.auction.end_time
        self.bid(end - timedelta(minutes=2, microseconds=1), 1000)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end)

    def test_exact_boundary_adds_two_minutes_to_existing_end(self):
        end = self.auction.end_time
        bid = self.bid(end - timedelta(minutes=2), 1000)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end + timedelta(minutes=2))
        self.assertEqual(bid.auction.end_time, self.auction.end_time)

    def test_repeated_extensions_use_the_latest_deadline(self):
        end = self.auction.end_time
        self.bid(end - timedelta(minutes=1), 1000)
        self.bid(end - timedelta(seconds=1), 1100)  # Outside the new final two minutes.
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end + timedelta(minutes=2))
        self.bid(end + timedelta(minutes=1), 1200)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end + timedelta(minutes=4))
        self.assertEqual(self.auction.current_price, 1200)
        self.assertEqual(self.auction.bids.count(), 3)

    def test_failed_or_expired_bids_cannot_extend(self):
        end = self.auction.end_time
        for moment, amount, code in (
            (end - timedelta(seconds=5), 900, "below_starting_price"),
            (end - timedelta(seconds=1), "invalid", "invalid_amount"),
            (end, 1200, "auction_expired"),
            (end + timedelta(seconds=1), 1200, "auction_expired"),
        ):
            with self.subTest(code=code), self.assertRaises(ValidationError) as error:
                self.bid(moment, amount)
            self.assertEqual(error.exception.code, code)
            self.auction.refresh_from_db()
            self.assertEqual(self.auction.end_time, end)
        self.assertFalse(self.auction.bids.exists())

    def test_extension_failure_rolls_back_price_and_bid(self):
        end = self.auction.end_time
        before = Auction.objects.values().get()
        with patch("auctions.services.Auction.objects.filter") as filtered:
            filtered.return_value.update.side_effect = IntegrityError("Cannot extend")
            with self.assertRaises(IntegrityError):
                self.bid(end - timedelta(seconds=1), 1200)
        self.assertEqual(Auction.objects.values().get(), before)
        self.assertFalse(Bid.objects.exists())

    def test_active_auction_still_rejects_manual_deadline_edits(self):
        self.auction.end_time += timedelta(minutes=2)
        with self.assertRaises(ValidationError):
            self.auction.save()


WORKER = "auctions.management.commands.run_auction_worker"


# Run a bounded pass or simulate the stop signal so tests never leave a worker running.
class WorkerTests(TestCase):
    def run_once(self):
        output = StringIO()
        call_command("run_auction_worker", "--once", "--interval", "0.5", stdout=output)
        return output.getvalue()

    def test_once_recovers_missed_starts_and_ends_and_then_stays_idle(self):
        missed = scheduled_auction()
        active = active_auction()
        with at(missed.end_time):
            due = scheduled_auction()
        with at(due.start_time):
            future = scheduled_auction()
            output = self.run_once()
            self.assertIn(f"#{missed.pk} changed to UNSOLD", output)
            self.assertIn(f"#{active.pk} changed to UNSOLD", output)
            self.assertIn(f"#{due.pk} changed to ACTIVE", output)
            self.assertIn("Transitions: 3", output)
            self.assertEqual(self.run_once().strip(), "Transitions: 0")
        future.refresh_from_db()
        self.assertEqual(future.status, AuctionStatus.SCHEDULED)

    def test_idle_poll_only_selects_due_ids(self):
        scheduled_auction()
        active_auction()
        with self.assertNumQueries(1):
            self.assertEqual(process_due_auctions(), [])

    def test_bad_record_does_not_block_another_auction(self):
        bad = scheduled_auction()
        good = scheduled_auction()
        ProductUnit.objects.filter(pk=bad.product_unit_id).update(sold=True)
        with at(good.start_time), self.assertLogs("auctions.services", level="ERROR") as logs:
            self.assertEqual(process_due_auctions(), [(good.pk, AuctionStatus.ACTIVE)])
        self.assertIn(f"#{bad.pk}", logs.output[0])
        bad.refresh_from_db()
        self.assertEqual(bad.status, AuctionStatus.SCHEDULED)

    def test_invalid_intervals(self):
        for interval in ("0", "-1", "nan", "inf"):
            with self.subTest(interval=interval), self.assertRaises(CommandError):
                call_command("run_auction_worker", "--once", "--interval", interval)

    def test_default_interval_and_quiet_idle_passes(self):
        output = StringIO()
        with patch(f"{WORKER}.Event") as event, patch(f"{WORKER}.close_old_connections"), patch(
            f"{WORKER}.process_due_auctions", return_value=[]
        ):
            stop = event.return_value
            stop.is_set.side_effect = [False, False, True]
            call_command("run_auction_worker", stdout=output)
            self.assertEqual([c.args[0] for c in stop.wait.call_args_list], [1, 1])
            self.assertEqual(len(output.getvalue().splitlines()), 2)  # Startup and shutdown only.

    def test_once_reports_database_failure(self):
        with patch(f"{WORKER}.process_due_auctions", side_effect=OperationalError("offline")):
            with self.assertRaises(CommandError):
                self.run_once()

    def test_transient_database_error_backs_off_then_retries_and_stops(self):
        errors = StringIO()
        with patch(f"{WORKER}.Event") as event, patch(
            f"{WORKER}.close_old_connections"
        ) as cleanup, patch(
            f"{WORKER}.process_due_auctions", side_effect=[OperationalError("offline"), []]
        ) as process:
            stop = event.return_value
            stop.is_set.side_effect = [False, False, True]
            call_command(
                "run_auction_worker", "--interval", "0.25", stderr=errors, stdout=StringIO()
            )
            self.assertEqual(process.call_count, 2)
            self.assertEqual(cleanup.call_count, 2)
            self.assertEqual([c.args[0] for c in stop.wait.call_args_list], [1.0, 0.25])
            self.assertIn("Retrying", errors.getvalue())


@skipUnlessDBFeature("has_select_for_update")
class LifecycleConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.auction = active_auction()
        self.bidder = customer(1)

    def worker(self, function, *, barrier=None, pid_queue=None):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
                cursor.execute("SET statement_timeout = '15s'")
                if pid_queue is not None:
                    cursor.execute("SELECT pg_backend_pid()")
                    pid_queue.put(cursor.fetchone()[0])
            if barrier:
                barrier.wait()
            return function()
        finally:
            connections.close_all()

    def wait_for_lock(self, pool, function):
        # The main transaction owns the product. Wait for PostgreSQL to confirm
        # that the competing service is blocked, then let the caller commit.
        pids = Queue()
        future = pool.submit(self.worker, function, pid_queue=pids)
        pid = pids.get(timeout=5)
        deadline = monotonic() + 5
        with connection.cursor() as cursor:
            while monotonic() < deadline:
                cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                if cursor.fetchone()[0]:
                    return future
                if wait([future], timeout=0.01).done:
                    self.fail(f"Unexpected early result: {future.result()}")
        self.fail("No PostgreSQL lock wait observed.")

    def close(self):
        return advance_auction(self.auction.pk)

    def bid(self):
        return place_bid(auction_id=self.auction.pk, bidder=self.bidder, amount=2200)

    def test_two_closers_save_one_winner_once(self):
        self.bid()
        barrier = Barrier(2, timeout=10)
        with at(self.auction.end_time), ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(self.worker, self.close, barrier=barrier) for _ in range(2)]
            self.assertCountEqual(
                [task.result(timeout=15) for task in tasks], [AuctionStatus.AWAITING_PAYMENT, None]
            )
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.winner, self.bidder)
        self.assertFalse(self.auction.product_unit.sold)
        self.assertEqual(Bid.objects.count(), 1)

    def test_worker_scans_expired_deadline_but_sees_extension_after_lock(self):
        end = self.auction.end_time
        with ThreadPoolExecutor(max_workers=1) as pool, at(end):
            with transaction.atomic():
                with at(end - timedelta(seconds=10)):
                    self.bid()
                # The other connection sees the old deadline until this transaction commits.
                worker = self.wait_for_lock(pool, process_due_auctions)
            self.assertEqual(worker.result(timeout=15), [])
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.end_time, end + timedelta(minutes=2))
        self.assertEqual(self.auction.status, AuctionStatus.ACTIVE)
        self.assertIsNone(self.auction.winner_id)
        self.assertEqual(self.auction.bids.get().amount, 2200)
        with at(self.auction.end_time):
            self.assertEqual(self.close(), AuctionStatus.AWAITING_PAYMENT)

    def test_bid_waiting_behind_closure_cannot_reopen_auction(self):
        end = self.auction.end_time
        with ThreadPoolExecutor(max_workers=1) as pool, at(end):
            with transaction.atomic():
                self.assertEqual(self.close(), AuctionStatus.UNSOLD)
                worker = self.wait_for_lock(pool, self.bid)
            with self.assertRaises(ValidationError) as error:
                worker.result(timeout=15)
            self.assertEqual(error.exception.code, "auction_not_active")
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.UNSOLD)
        self.assertEqual(self.auction.end_time, end)
        self.assertFalse(Bid.objects.exists())
