# Each worker uses its own PostgreSQL connection and starts at the same barrier.
from concurrent.futures import ThreadPoolExecutor, wait
from queue import Queue
from threading import Barrier
from time import monotonic
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import connection, connections, transaction
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone

from auctions.models import AuctionStatus
from auctions.services import advance_auction, place_bid, process_due_auctions
from auctions.test_bid_placement import customer
from catalogue.models import Product
from catalogue.services import save_product_with_stock
from catalogue.test_inventory import new_listing

from .models import Cart, CartItem, Order, OrderItem, PaymentStatus
from .services import add_to_cart, checkout_cart, pay_for_won_auction, update_cart_item
from .test_auction_payments import win_auction
from .test_cart_services import buy_now_auction


@skipUnlessDBFeature("has_select_for_update")
class PurchaseConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.first = customer(1)
        self.second = customer(2)

    def fixed(self, quantity):
        product = new_listing()
        save_product_with_stock(product, quantity)
        return product

    def race(self, *operations):
        ready = Barrier(len(operations), timeout=10)

        def run(operation):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SET statement_timeout = '15s'")
                ready.wait()
                return operation()
            except ValidationError as error:
                # Return only expected business errors. Database failures must fail the test.
                return error.code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            tasks = [pool.submit(run, operation) for operation in operations]
            return [task.result(timeout=20) for task in tasks]

    def test_concurrent_first_additions_increment_one_line(self):
        product = self.fixed(4)

        def add():
            return add_to_cart(user=self.first, product_id=product.pk).pk

        results = self.race(add, add, add, add)
        item = CartItem.objects.get()
        self.assertEqual(results, [item.pk] * 4)
        self.assertEqual(item.quantity, 4)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(product.available_units, 4)

    def checkout(self, user):
        return checkout_cart(user=user, outcome="SUCCESS").pk

    def both_add(self, product):
        for user in (self.first, self.second):
            add_to_cart(user=user, product_id=product.pk)

    def assert_one_purchase(self, unit):
        order = Order.objects.get()
        self.assertEqual(order.payment_status, PaymentStatus.PAID)
        self.assertEqual(OrderItem.objects.get().product_unit_id, unit.pk)
        unit.refresh_from_db()
        self.assertTrue(unit.sold)
        return order.pk

    def test_concurrent_replace_and_increment_are_serialized(self):
        product = self.fixed(5)
        item = add_to_cart(user=self.first, product_id=product.pk)
        replaced, added = self.race(
            lambda: update_cart_item(user=self.first, cart_item_id=item.pk, quantity=3).quantity,
            lambda: add_to_cart(user=self.first, product_id=product.pk).quantity,
        )
        self.assertEqual(replaced, 3)
        # Increment first gives 2 then 3. Replacement first gives 3 then 4.
        self.assertIn((added, CartItem.objects.get().quantity), ((2, 3), (4, 4)))

    def test_two_customers_last_unit(self):
        product = self.fixed(1)
        self.both_add(product)
        results = self.race(lambda: self.checkout(self.first), lambda: self.checkout(self.second))
        self.assertCountEqual(results, [self.assert_one_purchase(product.units.get()), "insufficient_stock"])
        self.assertNotEqual(CartItem.objects.get().cart.user, Order.objects.get().user)

    def test_two_requests_same_cart_even_with_spare_inventory(self):
        product = self.fixed(2)
        add_to_cart(user=self.first, product_id=product.pk)
        results = self.race(lambda: self.checkout(self.first), lambda: self.checkout(self.first))
        self.assertCountEqual(results, [self.assert_one_purchase(product.units.get(sold=True)), "empty_cart"])
        self.assertEqual(product.available_units, 1)
        self.assertFalse(CartItem.objects.exists())

    def test_reversed_product_order_allocates_distinct_stock(self):
        guitar, violin = self.fixed(2), self.fixed(2)
        for user, products in ((self.first, (guitar, violin)), (self.second, (violin, guitar))):
            for product in products:
                add_to_cart(user=user, product_id=product.pk)
        results = self.race(lambda: self.checkout(self.first), lambda: self.checkout(self.second))
        self.assertCountEqual(results, Order.objects.filter(payment_status=PaymentStatus.PAID)
                              .values_list("pk", flat=True))
        self.assertEqual(Order.objects.count(), 2)
        self.assertEqual(OrderItem.objects.values("product_unit_id").distinct().count(), 4)
        self.assertEqual(guitar.available_units + violin.available_units, 0)
        self.assertFalse(CartItem.objects.exists())

    def test_buy_now_two_customers(self):
        auction = buy_now_auction()
        self.both_add(auction.product_unit.product)
        results = self.race(lambda: self.checkout(self.first), lambda: self.checkout(self.second))
        self.assertCountEqual(results, [self.assert_one_purchase(auction.product_unit), "buy_now_unavailable"])
        auction.refresh_from_db()
        self.assertEqual(auction.status, AuctionStatus.SOLD)
        self.assertIsNone(auction.winner_id)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_bid_at_ceiling_or_buy_now_only_one_can_win(self):
        auction = buy_now_auction()
        product = auction.product_unit.product
        add_to_cart(user=self.first, product_id=product.pk)
        purchase, bid = self.race(
            lambda: self.checkout(self.first),
            lambda: place_bid(auction_id=auction.pk, bidder=self.second, amount=product.price).pk,
        )
        auction.refresh_from_db()
        if auction.status == AuctionStatus.SOLD:
            self.assertEqual(purchase, self.assert_one_purchase(auction.product_unit))
            self.assertEqual(bid, "auction_not_active")
            self.assertFalse(auction.bids.exists())
        else:
            self.assertEqual(auction.status, AuctionStatus.ACTIVE)
            self.assertEqual(auction.bids.get().pk, bid)
            self.assertEqual(auction.current_price, product.price)
            self.assertEqual(purchase, "buy_now_unavailable")
            self.assertFalse(auction.product_unit.sold)
            self.assertFalse(Order.objects.exists())

    def test_winner_double_payment(self):
        auction = win_auction(self.first)

        def pay():
            return pay_for_won_auction(user=self.first, auction_id=auction.pk, outcome="SUCCESS").pk

        results = self.race(pay, pay)
        self.assertCountEqual(results, [self.assert_one_purchase(auction.product_unit), "not_awaiting_payment"])
        auction.refresh_from_db()
        self.assertEqual(auction.status, AuctionStatus.SOLD)
        self.assertEqual(auction.winner, self.first)

    def wait_for_lock(self, pool, operation):
        # Observe the actual wait in PostgreSQL before letting the main transaction commit.
        pids = Queue()

        def worker():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '10s'")
                    cursor.execute("SET statement_timeout = '15s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pids.put(cursor.fetchone()[0])
                return operation()
            finally:
                connections.close_all()

        future = pool.submit(worker)
        pid = pids.get(timeout=5)
        deadline = monotonic() + 5
        with connection.cursor() as cursor:
            while monotonic() < deadline:
                cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                if cursor.fetchone()[0]:
                    return future
                if wait([future], timeout=0.01).done:
                    self.fail(f"Unexpected early result: {future.result()}")
        self.fail("Expected a PostgreSQL lock wait.")

    def test_worker_sees_old_deadline_but_cannot_overwrite_buy_now(self):
        auction = buy_now_auction()
        add_to_cart(user=self.first, product_id=auction.product_unit.product_id)
        with ThreadPoolExecutor(max_workers=1) as pool, patch("auctions.services.timezone") as clock:
            clock.now.return_value = auction.end_time
            with transaction.atomic():
                order_id = self.checkout(self.first)
                closing = self.wait_for_lock(pool, process_due_auctions)
            self.assertEqual(closing.result(timeout=15), [])
        auction.refresh_from_db()
        self.assertEqual(auction.status, AuctionStatus.SOLD)
        self.assertEqual(order_id, self.assert_one_purchase(auction.product_unit))

    def test_buy_now_waiting_behind_closure_respects_winner(self):
        auction = buy_now_auction()
        add_to_cart(user=self.first, product_id=auction.product_unit.product_id)
        place_bid(auction_id=auction.pk, bidder=self.second, amount=200)
        with ThreadPoolExecutor(max_workers=1) as pool, patch("auctions.services.timezone") as clock:
            clock.now.return_value = auction.end_time
            with transaction.atomic():
                self.assertEqual(advance_auction(auction.pk), AuctionStatus.AWAITING_PAYMENT)
                checkout = self.wait_for_lock(pool, lambda: self.checkout(self.first))
            with self.assertRaises(ValidationError) as error:
                checkout.result(timeout=15)
        self.assertEqual(error.exception.code, "buy_now_unavailable")
        auction.refresh_from_db()
        self.assertEqual(auction.winner, self.second)
        self.assertFalse(auction.product_unit.sold)
        self.assertFalse(Order.objects.exists())

    def test_buy_now_expires_while_waiting_even_without_worker(self):
        auction = buy_now_auction()
        product = auction.product_unit.product
        add_to_cart(user=self.first, product_id=product.pk)
        with ThreadPoolExecutor(max_workers=1) as pool, patch("orders.services.timezone") as clock:
            clock.now.return_value = timezone.now()
            with transaction.atomic():
                Product.objects.select_for_update().get(pk=product.pk)
                checkout = self.wait_for_lock(pool, lambda: self.checkout(self.first))
                clock.now.return_value = auction.end_time
            with self.assertRaises(ValidationError) as error:
                checkout.result(timeout=15)
        self.assertEqual(error.exception.code, "buy_now_unavailable")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(product.available_units, 1)
