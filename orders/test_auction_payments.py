from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils import timezone

from auctions.models import AuctionStatus, Bid
from auctions.services import advance_auction, place_bid
from auctions.test_bid_placement import active_auction
from auctions.test_lifecycle import at
from auctions.tests import terms
from catalogue.models import ProductUnit

from .models import Cart, CartItem, Order, OrderStatus, PaymentStatus, PurchaseType
from .services import add_to_cart, checkout_cart, pay_for_won_auction
from .test_cart_services import buy_now_auction
from .tests import StoreData


def win_auction(winner):
    auction = active_auction()
    place_bid(auction_id=auction.pk, bidder=winner, amount="2100.25")
    with at(auction.end_time):
        advance_auction(auction.pk)
    auction.refresh_from_db()
    return auction


class BuyNowTests(StoreData):
    def setUp(self):
        self.auction = buy_now_auction()
        self.unit = self.auction.product_unit
        self.line = add_to_cart(user=self.customer, product_id=self.unit.product_id)

    def bid(self, amount):
        return place_bid(auction_id=self.auction.pk, bidder=self.other, amount=amount)

    def checkout(self, outcome="SUCCESS"):
        return checkout_cart(user=self.customer, outcome=outcome)

    def assert_unavailable(self):
        with patch("orders.services.process_mock_payment") as payment:
            with self.assertRaises(ValidationError):
                self.checkout()
            payment.assert_not_called()
        self.assertFalse(Order.objects.exists())
        self.assertTrue(CartItem.objects.filter(pk=self.line.pk).exists())

    def test_mixed_cart_buy_now_uses_listing_price_preserves_bids_and_stops_bidding(self):
        add_to_cart(user=self.customer, product_id=self.guitar.pk, quantity=2)
        bid = self.bid(220)
        before = list(Bid.objects.values())
        order = self.checkout()
        self.assertEqual(order.items.count(), 3)
        self.assertEqual(order.total_amount, 1500)
        self.assertEqual(order.payment_status, PaymentStatus.PAID)
        item = order.items.get(purchase_type=PurchaseType.BUY_NOW)
        self.assertEqual(item.auction, self.auction)
        self.assertEqual(item.product_unit, self.unit)
        self.assertEqual(item.purchase_price, Decimal("500.00"))
        self.assertEqual(item.order.user, self.customer)
        self.assertEqual(self.guitar.available_units, 0)
        self.assertFalse(CartItem.objects.exists())
        self.auction.refresh_from_db()
        self.assertTrue(self.auction.product_unit.sold)
        self.assertEqual(self.auction.status, AuctionStatus.SOLD)
        self.assertIsNone(self.auction.winner)
        self.assertEqual(self.auction.current_price, bid.amount)
        with self.assertRaises(ValidationError):
            self.bid(300)
        self.assertEqual(list(Bid.objects.values()), before)

    def test_decline_preserves_auction_for_bids_and_retry(self):
        add_to_cart(user=self.customer, product_id=self.guitar.pk)
        failed = self.checkout("FAILURE")
        self.assertEqual(failed.payment_status, PaymentStatus.FAILED)
        self.assertEqual(failed.items.get(purchase_type=PurchaseType.BUY_NOW).auction, self.auction)
        self.assertEqual(failed.items.count(), 2)
        self.assertEqual(self.guitar.available_units, 2)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.ACTIVE)
        self.assertFalse(self.auction.product_unit.sold)
        self.assertEqual(CartItem.objects.count(), 2)
        self.assertTrue(CartItem.objects.filter(pk=self.line.pk).exists())
        self.bid(120)
        self.assertEqual(self.checkout().payment_status, PaymentStatus.PAID)

    def test_before_start_and_exact_expiry_rejected_without_worker(self):
        with at(self.auction.start_time - timedelta(microseconds=1)):
            self.assert_unavailable()
        with at(self.auction.end_time):
            self.assert_unavailable()

    def test_expiry_during_order_preparation_aborts_before_payment(self):
        with patch("orders.services.timezone") as clock:
            clock.now.side_effect = [timezone.now(), self.auction.end_time]
            self.assert_unavailable()

    def test_cancelled_after_cart_addition(self):
        self.auction.status = AuctionStatus.CANCELLED
        self.auction.save()
        self.assert_unavailable()

    def test_closed_round_does_not_hide_current_buy_now_round(self):
        self.auction.status = AuctionStatus.CANCELLED
        self.auction.save()
        current = terms(product_unit=self.unit)
        current.save()
        with at(current.start_time):
            advance_auction(current.pk)
            order = self.checkout()
        self.assertEqual(order.items.get().auction, current)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.CANCELLED)

    def test_bid_reaches_or_exceeds_buy_now_price(self):
        for amount in (500, 550):
            self.bid(amount)
            self.assert_unavailable()

    def test_auction_winner_has_exclusive_claim(self):
        self.bid(200)
        with at(self.auction.end_time):
            advance_auction(self.auction.pk)
        self.assert_unavailable()
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.winner, self.other)
        self.assertEqual(self.auction.status, AuctionStatus.AWAITING_PAYMENT)
        self.assertFalse(self.unit.product.is_available)

    def test_failed_unit_save_rolls_back_sold_auction_and_payment(self):
        with patch.object(ProductUnit, "save", side_effect=IntegrityError("write failed")):
            with self.assertRaises(IntegrityError):
                self.checkout()
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.ACTIVE)
        self.assertFalse(self.auction.product_unit.sold)
        self.assertFalse(Order.objects.exists())
        self.assertEqual(CartItem.objects.get(), self.line)


class WinnerPaymentTests(StoreData):
    def setUp(self):
        self.auction = win_auction(self.customer)

    def pay(self, outcome="SUCCESS"):
        return pay_for_won_auction(user=self.customer, auction_id=self.auction.pk, outcome=outcome)

    def test_reserved_winner_payment_without_cart(self):
        self.assertFalse(self.auction.product_unit.product.is_available)
        order = self.pay()
        self.assertEqual(order.user, self.customer)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertEqual(order.payment_status, PaymentStatus.PAID)
        self.assertIsNotNone(order.paid_at)
        self.assertEqual(order.total_amount, Decimal("2100.25"))
        item = order.items.get()
        self.assertEqual(item.purchase_price, self.auction.current_price)
        self.assertEqual(item.purchase_type, PurchaseType.AUCTION_WIN)
        self.assertEqual(item.auction, self.auction)
        self.assertEqual(item.product_unit_id, self.auction.product_unit_id)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.SOLD)
        self.assertEqual(self.auction.winner, self.customer)
        self.assertEqual(self.auction.current_price, Decimal("2100.25"))
        self.assertTrue(self.auction.product_unit.sold)
        self.assertFalse(Cart.objects.exists())

    def test_wrong_customer_or_missing_auction(self):
        for user, key in ((self.other, self.auction.pk), (self.customer, 999999)):
            with self.assertRaises(ValidationError):
                pay_for_won_auction(user=user, auction_id=key, outcome="SUCCESS")
        self.assertFalse(Order.objects.exists())

    def test_failed_attempt_keeps_reservation_and_retry_preserves_cart(self):
        line = add_to_cart(user=self.customer, product_id=self.guitar.pk)
        failed = self.pay("FAILURE")
        self.assertEqual(failed.status, OrderStatus.CANCELLED)
        self.assertIsNone(failed.paid_at)
        self.auction.refresh_from_db()
        self.assertEqual(self.auction.status, AuctionStatus.AWAITING_PAYMENT)
        self.assertEqual(self.auction.winner, self.customer)
        self.assertFalse(self.auction.product_unit.sold)
        self.assertEqual(self.auction.product_unit.product.available_units, 0)
        paid = self.pay()
        failed.refresh_from_db()
        self.assertNotEqual(failed.pk, paid.pk)
        self.assertEqual(failed.payment_status, PaymentStatus.FAILED)
        self.assertEqual(paid.payment_status, PaymentStatus.PAID)
        self.assertEqual(CartItem.objects.get(), line)

    def test_already_sold_unit_rejected(self):
        ProductUnit.objects.filter(pk=self.auction.product_unit_id).update(sold=True)
        with self.assertRaises(ValidationError):
            self.pay()
        self.assertFalse(Order.objects.exists())

    def test_repeat_payment_for_sold_auction_rejected(self):
        paid = self.pay()
        with self.assertRaises(ValidationError):
            self.pay()
        self.assertEqual(Order.objects.get(), paid)
