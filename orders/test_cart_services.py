from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.utils import timezone

from auctions.models import AuctionStatus
from auctions.services import advance_auction, place_bid
from auctions.tests import listing, terms
from catalogue.models import ListingType, ProductUnit
from catalogue.services import save_product_with_stock

from .models import Cart, CartItem, Order
from .services import (
    add_to_cart, clear_cart, get_cart_summary, get_or_create_cart, remove_from_cart,
    update_cart_item,
)
from .tests import StoreData


def buy_now_auction():
    # Schedule in the past on a simulated clock, then activate through the real service.
    with patch("django.utils.timezone.now", return_value=timezone.now() - timedelta(hours=2)):
        auction = terms(starting_price=100, reserve_price=150)
        save_product_with_stock(listing(ListingType.AUCTION_BUY_NOW), 1, auction=auction)
    advance_auction(auction.pk)
    auction.refresh_from_db()
    return auction


class CartServiceTests(StoreData):
    def add(self, quantity=1):
        return add_to_cart(user=self.customer, product_id=self.guitar.pk, quantity=quantity)

    def test_one_cart_created_on_demand_and_empty_summary(self):
        summary = get_cart_summary(user=self.customer)
        self.assertEqual(summary["cart_id"], get_or_create_cart(user=self.customer).pk)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(summary["total_amount"], Decimal("0.00"))
        self.assertFalse(summary["can_checkout"])

    def test_invalid_customers_and_stale_account_flags(self):
        User = get_user_model()
        for user in (None, AnonymousUser(), User(pk=self.customer.pk)):
            with self.assertRaises(ValidationError):
                get_or_create_cart(user=user)
        account = User.objects.filter(pk=self.customer.pk)
        for flags in ({"is_active": False}, {"is_active": True, "is_staff": True},
                      {"is_staff": False, "is_superuser": True}):
            account.update(**flags)
            with self.assertRaises(ValidationError):
                self.add()
        account.delete()
        with self.assertRaises(ValidationError):
            get_cart_summary(user=self.customer)
        self.assertFalse(Cart.objects.exists())

    def test_increment_replace_remove_and_timestamp(self):
        cart = get_or_create_cart(user=self.customer)
        item = self.add()
        self.assertEqual(self.add().pk, item.pk)
        self.assertEqual(cart.items.get().quantity, 2)
        updated = update_cart_item(user=self.customer, cart_item_id=item.pk, quantity=1)
        self.assertEqual(updated.quantity, 1)
        remove_from_cart(user=self.customer, cart_item_id=item.pk)
        self.assertFalse(cart.items.exists())
        self.assertGreater(Cart.objects.get().updated_at, cart.updated_at)
        self.assertEqual(self.guitar.available_units, 2)

    def test_clear_only_own_cart_leaves_orders_and_inventory_untouched(self):
        order = Order.objects.create(user=self.customer, total_amount=100)
        self.add(2)
        other = add_to_cart(user=self.other, product_id=self.guitar.pk, quantity=2)
        clear_cart(user=self.customer)
        self.assertEqual(CartItem.objects.get(), other)
        self.assertEqual(Order.objects.get(), order)
        self.assertEqual(self.guitar.available_units, 2)

    def test_cannot_edit_or_remove_another_customers_item(self):
        item = self.add()
        with self.assertRaises(ValidationError):
            update_cart_item(user=self.other, cart_item_id=item.pk, quantity=2)
        with self.assertRaises(ValidationError):
            remove_from_cart(user=self.other, cart_item_id=item.pk)
        self.assertEqual(CartItem.objects.get().quantity, 1)

    def test_summary_live_prices_images_and_totals(self):
        item = self.add(2)
        violin = self.listing("Violin")
        add_to_cart(user=self.customer, product_id=violin.pk)
        self.guitar.price = Decimal("599.95")
        self.guitar.save()
        summary = get_cart_summary(user=self.customer)
        self.assertTrue(summary["can_checkout"])
        self.assertEqual(summary["total_amount"], Decimal("1699.90"))
        self.assertEqual(summary["total_quantity"], 3)
        self.assertEqual(summary["items"][0], {
            "cart_item_id": item.pk, "product_id": self.guitar.pk, "name": "Guitar",
            "unit_price": Decimal("599.95"), "image": self.guitar.image.url,
            "listing_type": ListingType.FIXED_PRICE, "quantity": 2, "available_units": 2,
            "is_available": True, "can_checkout": True, "reason": None,
            "subtotal": Decimal("1199.90"),
        })

    def test_invalid_quantities_and_excess_stock(self):
        item = self.add()
        for value in (0, -1, True, False, None, "1", 1.5, Decimal("1.5"), 3):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.add(value)
                with self.assertRaises(ValidationError):
                    update_cart_item(user=self.customer, cart_item_id=item.pk, quantity=value)
        with self.assertRaises(ValidationError):
            self.add(2)
        self.assertEqual(CartItem.objects.get().quantity, 1)

    def test_missing_products_and_invalid_ids(self):
        for key in (999999, True, None, 1.2, "bad"):
            with self.assertRaises(ValidationError):
                add_to_cart(user=self.customer, product_id=key)
        self.assertFalse(CartItem.objects.exists())

    def test_sold_out_item_remains_visible_and_removable(self):
        item = self.add()
        self.guitar.units.update(sold=True)
        with self.assertRaises(ValidationError):
            self.add()
        summary = get_cart_summary(user=self.customer)
        self.assertFalse(summary["can_checkout"])
        self.assertFalse(summary["items"][0]["is_available"])
        remove_from_cart(user=self.customer, cart_item_id=item.pk)
        self.assertEqual(ProductUnit.objects.filter(sold=True).count(), 2)

    def test_pure_auction_rejected_even_after_conversion(self):
        self.second.delete()
        item = self.add()
        self.guitar.listing_type = ListingType.AUCTION
        self.guitar.price = None
        save_product_with_stock(self.guitar, 0, auction=terms())
        with self.assertRaises(ValidationError):
            self.add()
        summary = get_cart_summary(user=self.customer)
        self.assertIsNone(summary["items"][0]["subtotal"])
        self.assertFalse(summary["can_checkout"])
        remove_from_cart(user=self.customer, cart_item_id=item.pk)

    def test_buy_now_single_quantity_no_reservation_or_auction_change(self):
        auction = buy_now_auction()
        product = auction.product_unit.product
        item = add_to_cart(user=self.customer, product_id=product.pk)
        with self.assertRaises(ValidationError):
            add_to_cart(user=self.customer, product_id=product.pk)
        with self.assertRaises(ValidationError):
            update_cart_item(user=self.customer, cart_item_id=item.pk, quantity=2)
        auction.refresh_from_db()
        self.assertEqual(auction.status, AuctionStatus.ACTIVE)
        self.assertEqual(product.available_units, 1)
        self.assertTrue(get_cart_summary(user=self.customer)["can_checkout"])
        place_bid(auction_id=auction.pk, bidder=self.other, amount=product.price)
        self.assertFalse(get_cart_summary(user=self.customer)["can_checkout"])
        with self.assertRaises(ValidationError):
            add_to_cart(user=self.other, product_id=product.pk)

    def test_scheduled_buy_now_unavailable(self):
        product = self.listing("Cello", ListingType.AUCTION_BUY_NOW)
        with self.assertRaises(ValidationError):
            add_to_cart(user=self.customer, product_id=product.pk)
