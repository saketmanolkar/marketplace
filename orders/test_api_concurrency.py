"""Concurrent HTTP requests through separate sessions and PostgreSQL connections."""

from concurrent.futures import ThreadPoolExecutor, wait
from queue import Queue
from threading import Barrier
from time import monotonic
from unittest.mock import patch

from django.db import connection, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from auctions.test_bid_placement import active_auction, customer
from catalogue.models import Product
from catalogue.services import save_product_with_stock
from catalogue.test_inventory import new_listing

from .api_testing import session_client
from .models import CartItem, Order, OrderItem
from .services import add_to_cart
from .test_auction_payments import win_auction
from .test_cart_services import buy_now_auction


class ConcurrentAPITests(TransactionTestCase):
    """Use committed fixtures so each request can block on the other transaction."""

    def setUp(self):
        """Create two different customers in the isolated database."""
        self.first = customer(1)
        self.second = customer(2)

    def race(self, *requests):
        """Start clients together after session creation and return results in input order."""
        ready = Barrier(len(requests), timeout=10)

        def send(client, path, data):
            """Each worker owns its database connection throughout dispatch."""
            try:
                ready.wait()
                response = client.post(path, data, format="json")
                return response.status_code, response.json()
            finally:
                connections.close_all()

        browsers = [(session_client(user), path, body) for user, path, body in requests]
        with ThreadPoolExecutor(max_workers=len(requests)) as pool:
            tasks = [pool.submit(send, *args) for args in browsers]
            return [task.result(timeout=20) for task in tasks]

    def test_identical_bids(self):
        auction = active_auction()
        path = f"/api/auctions/{auction.pk}/bids/"
        results = self.race((self.first, path, {"amount": 1000}), (self.second, path, {"amount": 1000}))
        self.assertCountEqual([status for status, _ in results], [201, 409])
        self.assertEqual(dict(results)[409]["code"], "below_minimum_bid")
        self.assertEqual(auction.bids.count(), 1)

    def test_competing_bids_give_consistent_receipts(self):
        auction = active_auction()
        path = f"/api/auctions/{auction.pk}/bids/"
        low, high = self.race((self.first, path, {"amount": 1000}), (self.second, path, {"amount": 1200}))
        self.assertEqual(high[0], 201)
        auction.refresh_from_db()
        self.assertEqual(auction.current_price, 1200)
        if low[0] == 201:
            self.assertEqual(low[1]["auction"]["current_bid"], "1000.00")
            self.assertEqual(low[1]["auction"]["bid_count"], 1)
            self.assertEqual(auction.bids.count(), 2)
        else:
            self.assertEqual(low[0], 409)
            self.assertEqual(low[1]["code"], "below_minimum_bid")
            self.assertEqual(auction.bids.count(), 1)
        self.assertEqual(high[1]["auction"]["bid_count"], auction.bids.count())

    def test_expiry_while_waiting_for_listing_lock(self):
        """Observe the actual blocked connection before advancing the service clock."""
        auction = active_auction()
        client = session_client(self.first)
        pids = Queue()

        def identify_connection(execute, sql, params, many, context):
            """Capture the thread's PostgreSQL connection after Django opens it."""
            if "FOR UPDATE" in sql:
                pids.put(connection.connection.info.backend_pid)
            return execute(sql, params, many, context)

        def send():
            """Do not use the main thread's transaction for the HTTP request."""
            try:
                with connection.execute_wrapper(identify_connection):
                    return client.post(f"/api/auctions/{auction.pk}/bids/", {"amount": 1100}, format="json")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool, patch("auctions.services.timezone") as clock:
            clock.now.return_value = timezone.now()
            with transaction.atomic(), connection.cursor() as cursor:
                Product.objects.select_for_update().get(pk=auction.product_unit.product_id)
                future = pool.submit(send)
                pid = pids.get(timeout=5)
                deadline = monotonic() + 5
                while monotonic() < deadline:
                    cursor.execute("SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))", [pid])
                    if cursor.fetchone()[0]:
                        break
                    if wait([future], timeout=0.01).done:
                        self.fail(f"Unexpected early result: {future.result()}")
                else:
                    self.fail("The request never waited on the listing lock.")
                clock.now.return_value = auction.end_time
            response = future.result(timeout=10)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["code"], "auction_expired")
        self.assertFalse(auction.bids.exists())

    def assert_single_sale(self, results, reason):
        """There must be exactly one paid order and one allocated instrument."""
        self.assertCountEqual([status for status, _ in results], [201, 409])
        self.assertEqual(dict(results)[409]["code"], reason)
        self.assertEqual(Order.objects.get().payment_status, "PAID")
        self.assertTrue(OrderItem.objects.get().product_unit.sold)

    def test_simultaneous_checkout_of_one_cart(self):
        product = new_listing()
        save_product_with_stock(product, 2)
        add_to_cart(user=self.first, product_id=product.pk)
        checkout = (self.first, "/api/checkout/", {})
        self.assert_single_sale(self.race(checkout, checkout), "empty_cart")
        self.assertEqual(product.available_units, 1)

    def test_two_customers_compete_for_last_unit(self):
        product = new_listing()
        save_product_with_stock(product, 1)
        for user in (self.first, self.second):
            add_to_cart(user=user, product_id=product.pk)
        results = self.race((self.first, "/api/checkout/", {}), (self.second, "/api/checkout/", {}))
        self.assert_single_sale(results, "insufficient_stock")
        self.assertEqual(CartItem.objects.count(), 1)

    def test_bid_at_buy_now_price_competes_with_checkout(self):
        auction = buy_now_auction()
        product = auction.product_unit.product
        add_to_cart(user=self.first, product_id=product.pk)
        purchase, bid = self.race(
            (self.first, "/api/checkout/", {}),
            (self.second, f"/api/auctions/{auction.pk}/bids/", {"amount": str(product.price)}),
        )
        auction.refresh_from_db()
        if purchase[0] == 201:
            self.assertEqual(auction.status, "SOLD")
            self.assertEqual(bid[0], 409)
            self.assertEqual(bid[1]["code"], "auction_not_active")
            self.assertFalse(auction.bids.exists())
        else:
            self.assertEqual(purchase[0], 409)
            self.assertEqual(purchase[1]["code"], "buy_now_unavailable")
            self.assertEqual(bid[0], 201)
            self.assertEqual(auction.current_price, product.price)
            self.assertFalse(Order.objects.exists())

    def test_double_winner_payment(self):
        auction = win_auction(self.first)
        payment = (self.first, f"/api/auctions/{auction.pk}/pay/", {})
        self.assert_single_sale(self.race(payment, payment), "not_awaiting_payment")
        auction.refresh_from_db()
        self.assertEqual(auction.status, "SOLD")
