# Use precise amounts and timestamps when checking purchase and payment records.
from datetime import timedelta
from decimal import Decimal
# Generate combinations of order status, payment status and payment time.
from itertools import product

# Use real customer accounts and distinguish validation errors from protected deletions.
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
# Run database checks inside savepoints to recover cleanly from expected constraint failures.
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

# Create the listing and auction history referenced by each purchase type.
from auctions.models import Auction, AuctionStatus
from catalogue.models import Category, CategoryName, ListingType, Product, ProductUnit
from catalogue.services import save_product_with_stock

# Test carts and order history independently of a checkout view.
from .models import Cart, CartItem, Order, OrderItem, OrderStatus, PaymentStatus, PurchaseType


class StoreData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = get_user_model().objects.create_user(
            email="sam@example.com", first_name="Sam", last_name="Lee"
        )
        cls.other = get_user_model().objects.create_user(
            email="alex@example.com", first_name="Alex", last_name="Shah"
        )
        cls.category = Category.objects.get(name=CategoryName.STRING)
        cls.guitar = cls.listing("Guitar")
        cls.first, cls.second = cls.guitar.units.order_by("pk")

    @classmethod
    def listing(cls, name, kind=ListingType.FIXED_PRICE):
        listing = Product(
            category=cls.category,
            name=name,
            description="Acoustic",
            listing_type=kind,
            price=None if kind == ListingType.AUCTION else 500,
            image="products/test.jpg",
        )
        if kind == ListingType.FIXED_PRICE:
            save_product_with_stock(listing, 2)
        else:
            start = timezone.now() + timedelta(hours=1)
            auction = Auction(
                starting_price=100,
                reserve_price=150,
                minimum_increment=5,
                start_time=start,
                end_time=start + timedelta(days=1),
            )
            save_product_with_stock(listing, 1, auction=auction)
        return listing

    def assert_rejected_by_both(self, model, **values):
        with self.assertRaises(ValidationError):
            model.objects.create(**values)
        # bulk_create skips save() and full_clean(), testing PostgreSQL independently.
        with self.assertRaises(IntegrityError), transaction.atomic():
            model.objects.bulk_create([model(**values)])


class CartTests(StoreData):
    def setUp(self):
        self.cart = Cart.objects.create(user=self.customer)

    def test_empty_cart_and_customer_uniqueness(self):
        self.assertEqual(self.customer.cart, self.cart)
        self.assertFalse(self.cart.items.exists())
        self.assert_rejected_by_both(Cart, user=self.customer)
        self.assert_rejected_by_both(Cart, user=None)
        with self.assertRaises(ValidationError):
            Cart.objects.create(user_id=-1)

    def test_quantities_and_different_products_do_not_reserve_units(self):
        violin = self.listing("Violin")
        before = list(ProductUnit.objects.order_by("pk").values_list("pk", "product_id", "sold"))
        line = CartItem.objects.create(cart=self.cart, product=self.guitar, quantity=2)
        CartItem.objects.create(cart=self.cart, product=violin, quantity=1)
        line.quantity = 5
        line.save()
        self.assertEqual(self.guitar.cart_items.get().quantity, 5)
        self.assertEqual(self.cart.items.count(), 2)
        self.assertEqual(
            before, list(ProductUnit.objects.order_by("pk").values_list("pk", "product_id", "sold"))
        )

    def test_cart_reads_the_current_listing_price(self):
        line = CartItem.objects.create(cart=self.cart, product=self.guitar, quantity=1)
        self.guitar.price = 600
        self.guitar.save()
        line.refresh_from_db()
        self.assertEqual(line.product.price, 600)

    def test_product_unique_within_each_cart(self):
        CartItem.objects.create(cart=self.cart, product=self.guitar, quantity=1)
        self.assert_rejected_by_both(CartItem, cart=self.cart, product=self.guitar, quantity=2)
        other = Cart.objects.create(user=self.other)
        CartItem.objects.create(cart=other, product=self.guitar, quantity=1)
        self.assertEqual(self.guitar.cart_items.count(), 2)

    def test_positive_quantity_and_required_relationships(self):
        valid = {"cart": self.cart, "product": self.guitar, "quantity": 1}
        for changes in (
            {"quantity": 0},
            {"quantity": -1},
            {"quantity": None},
            {"product": None},
            {"cart": None},
        ):
            with self.subTest(changes=changes):
                self.assert_rejected_by_both(CartItem, **{**valid, **changes})

    def test_pure_auction_rejected(self):
        instrument = self.listing("Cello", ListingType.AUCTION)
        with self.assertRaises(ValidationError):
            CartItem.objects.create(cart=self.cart, product=instrument, quantity=1)

    def test_buy_now_allows_only_one_on_creation_and_edit(self):
        instrument = self.listing("Cello", ListingType.AUCTION_BUY_NOW)
        with self.assertRaises(ValidationError):
            CartItem.objects.create(cart=self.cart, product=instrument, quantity=2)
        item = CartItem.objects.create(cart=self.cart, product=instrument, quantity=1)
        item.quantity = 2
        with self.assertRaises(ValidationError):
            item.save()
        self.assertEqual(instrument.available_units, 1)

    def test_removing_cart_only_removes_cart_items(self):
        order = Order.objects.create(user=self.customer, total_amount=500)
        purchase = OrderItem.objects.create(
            order=order,
            product_unit=self.first,
            purchase_price=500,
            purchase_type=PurchaseType.FIXED_PRICE,
        )
        CartItem.objects.create(cart=self.cart, product=self.guitar, quantity=2)
        self.cart.delete()
        self.assertFalse(CartItem.objects.exists())
        self.assertEqual(Product.objects.get(), self.guitar)
        self.assertEqual(self.guitar.units.count(), 2)
        self.assertEqual(Order.objects.get(), order)
        self.assertEqual(order.items.get(), purchase)

    def test_temporary_rows_can_be_removed_with_user_or_listing(self):
        CartItem.objects.create(cart=self.cart, product=self.guitar, quantity=2)
        self.guitar.delete()
        self.assertFalse(self.cart.items.exists())
        self.customer.delete()
        self.assertFalse(Cart.objects.exists())


class OrderTests(StoreData):
    def test_defaults_multiple_orders_and_no_cart_required(self):
        order = Order.objects.create(user=self.customer, total_amount="450.75")
        self.assertEqual(order.status, OrderStatus.PENDING)
        self.assertEqual(order.payment_status, PaymentStatus.PENDING)
        self.assertIsNone(order.paid_at)
        self.assertEqual(order.total_amount, Decimal("450.75"))
        another = Order.objects.create(user=self.customer, total_amount=100)
        self.assertEqual(
            list(self.customer.orders.order_by("-created_at", "-id")), [another, order]
        )
        self.assertFalse(Cart.objects.exists())

    def test_required_user_positive_total_and_valid_choices(self):
        valid = {"user": self.customer, "total_amount": 100}
        for changes in (
            {"user": None},
            {"total_amount": 0},
            {"total_amount": -1},
            {"total_amount": None},
            {"status": "UNKNOWN"},
            {"payment_status": "UNKNOWN"},
        ):
            with self.subTest(changes=changes):
                self.assert_rejected_by_both(Order, **{**valid, **changes})

    def test_all_order_payment_and_timestamp_combinations(self):
        created = timezone.now()
        for status, payment, paid_at in product(OrderStatus, PaymentStatus, [None, created]):
            with self.subTest(status=status, payment=payment, paid_at=paid_at):
                values = dict(
                    user=self.customer,
                    total_amount=100,
                    status=status,
                    payment_status=payment,
                    paid_at=paid_at,
                    created_at=created,
                )
                confirmed = status == OrderStatus.CONFIRMED
                if confirmed == (payment == PaymentStatus.PAID) == (paid_at is not None):
                    Order.objects.create(**values)
                else:
                    self.assert_rejected_by_both(Order, **values)
        self.assertEqual(Order.objects.count(), 5)

    def test_payment_time_cannot_precede_creation(self):
        created = timezone.now()
        self.assert_rejected_by_both(
            Order,
            user=self.customer,
            total_amount=100,
            created_at=created,
            status=OrderStatus.CONFIRMED,
            payment_status=PaymentStatus.PAID,
            paid_at=created - timedelta(seconds=1),
        )

    def test_order_update_checks_payment_fields_together(self):
        order = Order.objects.create(user=self.customer, total_amount=100)
        order.status = OrderStatus.CONFIRMED
        with self.assertRaises(ValidationError):
            order.save()
        order.payment_status = PaymentStatus.PAID
        order.paid_at = timezone.make_naive(timezone.now())
        with self.assertRaises(ValidationError):
            order.save()
        order.paid_at = timezone.now()
        order.save()
        order.refresh_from_db()
        self.assertGreaterEqual(order.paid_at, order.created_at)

    def test_order_protects_customer(self):
        order = Order.objects.create(user=self.customer, total_amount=100)
        with self.assertRaises(ProtectedError):
            self.customer.delete()
        self.assertEqual(Order.objects.get(), order)


class OrderItemTests(StoreData):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.order = Order.objects.create(user=cls.customer, total_amount=500)
        cls.buy_unit = cls.listing("Cello", ListingType.AUCTION_BUY_NOW).units.get()
        cls.buy_auction = cls.buy_unit.auctions.get()
        cls.win_unit = cls.listing("Violin", ListingType.AUCTION).units.get()
        cls.win = cls.win_unit.auctions.get()
        # Existing winner data is a fixture. No bidding or payment is performed.
        cls.win.status = AuctionStatus.AWAITING_PAYMENT
        cls.win.winner = cls.customer
        cls.win.current_price = 250
        cls.win.save()

    def fixed(self, **changes):
        data = dict(
            order=self.order,
            product_unit=self.first,
            purchase_price=500,
            purchase_type=PurchaseType.FIXED_PRICE,
        )
        return OrderItem.objects.create(**{**data, **changes})

    def test_distinct_physical_units_and_unique_unit_per_order(self):
        self.fixed()
        self.fixed(product_unit=self.second)
        self.assertEqual(self.order.items.count(), 2)
        self.assert_rejected_by_both(
            OrderItem,
            order=self.order,
            product_unit=self.first,
            purchase_price=500,
            purchase_type=PurchaseType.FIXED_PRICE,
        )
        self.assertEqual(self.guitar.available_units, 2)

    def test_cancelled_order_does_not_exclude_future_purchase(self):
        self.fixed()
        self.order.status = OrderStatus.CANCELLED
        self.order.payment_status = PaymentStatus.FAILED
        self.order.save()
        retry = Order.objects.create(user=self.other, total_amount=500)
        self.fixed(order=retry)
        self.assertEqual(self.first.order_items.count(), 2)

    def test_buy_now_and_winner_purchases_leave_inventory_unchanged(self):
        buy = self.fixed(
            product_unit=self.buy_unit, auction=self.buy_auction, purchase_type=PurchaseType.BUY_NOW
        )
        win = self.fixed(
            product_unit=self.win_unit,
            auction=self.win,
            purchase_type=PurchaseType.AUCTION_WIN,
            purchase_price=250,
        )
        self.assertEqual(self.buy_auction.order_items.get(), buy)
        self.assertEqual(self.win.order_items.get(), win)
        self.assertFalse(ProductUnit.objects.filter(sold=True).exists())
        self.win.refresh_from_db()
        self.assertEqual(self.win.status, AuctionStatus.AWAITING_PAYMENT)

    def test_required_fields_and_purchase_constraints(self):
        valid = dict(
            order=self.order,
            product_unit=self.first,
            purchase_type=PurchaseType.FIXED_PRICE,
            purchase_price=500,
        )
        for changes in (
            {"order": None},
            {"product_unit": None},
            {"purchase_price": None},
            {"purchase_price": 0},
            {"purchase_price": -10},
            {"purchase_type": "OTHER"},
            {"purchase_type": "OTHER", "auction": self.win},
            {"auction": self.buy_auction},
            {"purchase_type": PurchaseType.BUY_NOW, "product_unit": self.buy_unit},
            {"purchase_type": PurchaseType.AUCTION_WIN, "product_unit": self.win_unit},
        ):
            with self.subTest(changes=changes):
                self.assert_rejected_by_both(OrderItem, **{**valid, **changes})

    def test_reject_mismatched_listing_or_auction(self):
        for changes in (
            {"product_unit": self.buy_unit},
            {"product_unit": self.win_unit},
            {
                "purchase_type": PurchaseType.BUY_NOW,
                "product_unit": self.win_unit,
                "auction": self.win,
            },
            {
                "purchase_type": PurchaseType.BUY_NOW,
                "product_unit": self.buy_unit,
                "auction": self.win,
            },
            {"purchase_type": PurchaseType.AUCTION_WIN, "auction": self.win, "purchase_price": 250},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.fixed(**changes)

    def test_win_requires_actual_winner_and_final_price(self):
        wrong = Order.objects.create(user=self.other, total_amount=250)
        valid = dict(
            product_unit=self.win_unit,
            auction=self.win,
            purchase_type=PurchaseType.AUCTION_WIN,
            purchase_price=250,
        )
        for changes in (
            {"order": wrong},
            {"purchase_price": 245},
            {"auction": self.buy_auction, "product_unit": self.buy_unit, "purchase_price": 100},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.fixed(**{**valid, **changes})

    def test_price_and_type_survive_later_catalogue_changes(self):
        item = self.fixed(
            product_unit=self.buy_unit, auction=self.buy_auction, purchase_type=PurchaseType.BUY_NOW
        )
        self.buy_auction.status = AuctionStatus.CANCELLED
        self.buy_auction.save()
        instrument = self.buy_unit.product
        instrument.listing_type = ListingType.FIXED_PRICE
        instrument.price = 900
        instrument.save()
        item.refresh_from_db()
        item.full_clean()
        self.assertEqual(item.purchase_price, 500)
        self.assertEqual(item.purchase_type, PurchaseType.BUY_NOW)
        item.purchase_price = 900
        with self.assertRaises(ValidationError):
            item.save()

    def test_purchase_history_protects_order_unit_and_auction(self):
        self.fixed()
        self.fixed(
            product_unit=self.buy_unit, auction=self.buy_auction, purchase_type=PurchaseType.BUY_NOW
        )
        for parent in (self.order, self.first, self.buy_auction, self.guitar):
            with self.subTest(parent=parent), self.assertRaises(ProtectedError):
                parent.delete()
        self.assertEqual(OrderItem.objects.count(), 2)

    def test_foreign_keys_reject_missing_records_even_when_save_is_skipped(self):
        cart = Cart.objects.create(user=self.customer)
        for record in (
            Cart(user_id=-1),
            CartItem(cart_id=-1, product=self.guitar, quantity=1),
            CartItem(cart=cart, product_id=-1, quantity=1),
            Order(user_id=-1, total_amount=500),
            OrderItem(
                order_id=-1,
                product_unit=self.first,
                purchase_type=PurchaseType.FIXED_PRICE,
                purchase_price=500,
            ),
            OrderItem(
                order=self.order,
                product_unit_id=-1,
                purchase_type=PurchaseType.FIXED_PRICE,
                purchase_price=500,
            ),
            OrderItem(
                order=self.order,
                product_unit=self.buy_unit,
                auction_id=-1,
                purchase_type=PurchaseType.BUY_NOW,
                purchase_price=500,
            ),
        ):
            with self.subTest(model=record._meta.label):
                with self.assertRaises(ValidationError):
                    record.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    type(record).objects.bulk_create([record])
                    # PostgreSQL normally waits until commit to check foreign keys.
                    connection.check_constraints()
