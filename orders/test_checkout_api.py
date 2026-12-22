"""Checkout and winner payments use the server's deterministic mock payment."""

from decimal import Decimal

from django.test import override_settings

from auctions.models import Bid
from auctions.services import place_bid
from auctions.test_lifecycle import at

from .api_testing import CustomerAPITestCase
from .models import Cart, CartItem, Order, OrderItem
from .test_auction_payments import win_auction
from .test_cart_services import buy_now_auction

CHECKOUT = "/api/checkout/"


class CheckoutAPITests(CustomerAPITestCase):
    """Verify current stock and prices are checked inside the purchase transaction."""

    def test_empty_or_changed_cart(self):
        self.assertEqual(self.submit(CHECKOUT, status=409)["code"], "empty_cart")
        stamp = self.add()["updated_at"]
        self.add()
        stale = self.submit(CHECKOUT, {"expected_updated_at": stamp}, 409)
        self.assertEqual(stale["code"], "cart_changed")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(CartItem.objects.get().quantity, 2)

    def test_success_multiple_products_current_prices_and_cart_version(self):
        self.add(quantity=2)
        flute = self.listing("Flute")
        cart = self.add(flute)
        self.guitar.price = Decimal("500.01")
        self.guitar.save()
        result = self.submit(CHECKOUT, {"expected_updated_at": cart["updated_at"]})["order"]
        self.assertEqual(result["status"], "CONFIRMED")
        self.assertEqual(result["payment_status"], "PAID")
        self.assertEqual(result["total_amount"], "1500.02")
        self.assertIsNotNone(result["paid_at"])
        self.assertEqual(Order.objects.get().user, self.customer)
        self.assertEqual(OrderItem.objects.count(), 3)
        self.assertEqual(self.guitar.available_units, 0)
        self.assertEqual(flute.available_units, 1)
        self.assertEqual(Cart.objects.get().pk, cart["id"])
        self.assertFalse(CartItem.objects.exists())
        self.assertEqual(self.submit(CHECKOUT, status=409)["code"], "empty_cart")

    def test_insufficient_stock_preserves_cart(self):
        self.add(quantity=2)
        self.first.sold = True
        self.first.save()
        self.assertEqual(self.submit(CHECKOUT, status=409)["code"], "insufficient_stock")
        self.assertEqual(self.guitar.available_units, 1)
        self.assertEqual(CartItem.objects.get().quantity, 2)
        self.assertFalse(Order.objects.exists())

    def test_customer_cannot_supply_prices_payment_controls_or_ownership(self):
        self.add()
        for key in ("payment_status", "status", "outcome", "total_amount", "quantity", "price",
                    "user_id", "items", "expected_updated_at"):
            error = self.submit(CHECKOUT, {key: "SUCCESS"}, 400)
            self.assertEqual(error["code"], "invalid_request")
        self.assertFalse(Order.objects.exists())

    def test_failed_payment_records_decline_and_allows_retry(self):
        cart = self.add()
        with override_settings(MOCK_PAYMENT_OUTCOME="FAILURE"):
            data = self.submit(CHECKOUT, status=402)
        self.assertEqual(data["code"], "payment_failed")
        receipt = data["order"]
        self.assertEqual(receipt["status"], "CANCELLED")
        self.assertEqual(receipt["payment_status"], "FAILED")
        self.assertEqual(Order.objects.get().pk, receipt["id"])
        self.assertIsNone(receipt["paid_at"])
        self.assertEqual(self.client.get("/api/cart/").json(), cart)
        self.assertEqual(self.guitar.available_units, 2)
        paid = self.submit(CHECKOUT)["order"]
        self.assertNotEqual(paid["id"], receipt["id"])
        self.assertEqual(self.guitar.available_units, 1)

    def test_buy_now_closes_without_a_bid(self):
        auction = buy_now_auction()
        self.add(auction.product_unit.product)
        order = self.submit(CHECKOUT)["order"]
        auction.refresh_from_db()
        self.assertEqual(order["total_amount"], "500.00")
        self.assertEqual(auction.status, "SOLD")
        self.assertTrue(auction.product_unit.sold)
        self.assertIsNone(auction.winner_id)
        self.assertEqual(OrderItem.objects.get().purchase_type, "BUY_NOW")
        self.assertFalse(Bid.objects.exists())
        self.assertEqual(self.client.get("/api/auctions/my-wins/").json()["count"], 0)

    def test_buy_now_rechecks_deadline_and_price_ceiling(self):
        auction = buy_now_auction()
        self.add(auction.product_unit.product)
        with at(auction.end_time):
            self.assertEqual(self.submit(CHECKOUT, status=409)["code"], "buy_now_unavailable")
        place_bid(auction_id=auction.pk, bidder=self.other, amount=500)
        self.assertEqual(self.submit(CHECKOUT, status=409)["code"], "buy_now_unavailable")
        self.assertFalse(Order.objects.exists())
        self.assertTrue(CartItem.objects.exists())


class WinnerPaymentAPITests(CustomerAPITestCase):
    """Only the actual winner can settle the reserved unit, outside the cart."""

    def test_payment_and_duplicate_rejection(self):
        cart = self.add()
        auction = win_auction(self.customer)
        path = f"/api/auctions/{auction.pk}/pay/"
        receipt = self.submit(path)
        self.assertEqual(receipt["auction"], {"id": auction.pk, "status": "SOLD"})
        self.assertEqual(receipt["order"]["total_amount"], "2100.25")
        self.assertEqual(receipt["order"]["payment_status"], "PAID")
        self.assertEqual(self.client.get("/api/cart/").json(), cart)
        self.assertEqual(OrderItem.objects.get().purchase_type, "AUCTION_WIN")
        auction.refresh_from_db()
        self.assertTrue(auction.product_unit.sold)
        self.assertEqual(self.submit(path, status=409)["code"], "not_awaiting_payment")
        self.assertEqual(Order.objects.count(), 1)

    def test_reject_wrong_customer_unknown_auction_and_client_amount(self):
        foreign = win_auction(self.other)
        self.assertEqual(self.submit(f"/api/auctions/{foreign.pk}/pay/", status=403)["code"], "not_winner")
        self.submit("/api/auctions/999999/pay/", status=404)
        auction = win_auction(self.customer)
        for key in ("amount", "outcome", "winner", "payment_status"):
            self.submit(f"/api/auctions/{auction.pk}/pay/", {key: 1}, 400)
        self.assertFalse(Order.objects.exists())

    def test_failed_payment_preserves_reservation_until_retry(self):
        auction = win_auction(self.customer)
        path = f"/api/auctions/{auction.pk}/pay/"
        with override_settings(MOCK_PAYMENT_OUTCOME="FAILURE"):
            result = self.submit(path, status=402)
        self.assertEqual(result["auction"]["status"], "AWAITING_PAYMENT")
        self.assertEqual(result["order"]["payment_status"], "FAILED")
        auction.refresh_from_db()
        self.assertFalse(auction.product_unit.sold)
        self.assertEqual(auction.product_unit.product.available_units, 0)
        win = self.client.get("/api/auctions/my-wins/").json()["results"][0]
        self.assertTrue(win["payment_required"])
        self.assertFalse(win["payment_completed"])
        self.assertEqual(win["order_id"], result["order"]["id"])
        self.assertEqual(self.submit(path)["order"]["payment_status"], "PAID")
        self.assertFalse(Cart.objects.exists())
