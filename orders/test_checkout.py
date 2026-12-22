from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError

from catalogue.models import ProductUnit

from .models import CartItem, Order, OrderItem, OrderStatus, PaymentStatus, PurchaseType
from .services import add_to_cart, checkout_cart, get_cart_summary
from .tests import StoreData


class CheckoutTests(StoreData):
    def add(self, quantity=1):
        return add_to_cart(user=self.customer, product_id=self.guitar.pk, quantity=quantity)

    def checkout(self, outcome="SUCCESS", **options):
        return checkout_cart(user=self.customer, outcome=outcome, **options)

    def test_pending_order_and_lines_exist_at_payment_then_confirmed(self):
        item = self.add()

        def approve(*, amount, outcome):
            order = Order.objects.get()
            self.assertEqual(order.status, OrderStatus.PENDING)
            self.assertEqual(order.payment_status, PaymentStatus.PENDING)
            self.assertIsNone(order.paid_at)
            self.assertEqual(order.items.get().purchase_price, amount)
            self.assertEqual(self.guitar.available_units, 2)
            return PaymentStatus.PAID

        with patch("orders.services.process_mock_payment", side_effect=approve):
            order = self.checkout()
        order.refresh_from_db()
        self.assertEqual(order.user, self.customer)
        self.assertEqual(order.total_amount, Decimal("500.00"))
        self.assertEqual(order.status, OrderStatus.CONFIRMED)
        self.assertEqual(order.payment_status, PaymentStatus.PAID)
        self.assertGreaterEqual(order.paid_at, order.created_at)
        purchase = order.items.get()
        self.assertEqual(purchase.product_unit, self.first)
        self.assertTrue(purchase.product_unit.sold)
        self.assertEqual(purchase.purchase_type, PurchaseType.FIXED_PRICE)
        self.assertIsNone(purchase.auction)
        self.assertFalse(item.cart.items.exists())
        self.assertEqual(self.guitar.available_units, 1)

    def test_multiple_products_current_prices_and_price_history(self):
        self.add(2)
        recorder = self.listing("Recorder")
        add_to_cart(user=self.customer, product_id=recorder.pk)
        self.guitar.price = Decimal("10000.00")
        self.guitar.save()
        recorder.price = Decimal("800.00")
        recorder.save()
        order = self.checkout()
        self.assertEqual(order.total_amount, Decimal("20800.00"))
        self.assertEqual(order.items.count(), 3)
        self.assertEqual(order.items.values("product_unit").distinct().count(), 3)
        self.assertEqual(ProductUnit.objects.filter(sold=True).count(), 3)
        self.assertEqual(recorder.available_units, 1)
        self.assertEqual(self.guitar.available_units, 0)
        recorder.price = Decimal("999.00")
        recorder.save()
        self.assertCountEqual(order.items.values_list("purchase_price", flat=True), [10000, 10000, 800])

    def test_empty_or_other_customers_cart_cannot_be_purchased(self):
        add_to_cart(user=self.other, product_id=self.guitar.pk)
        with self.assertRaises(ValidationError) as caught:
            self.checkout()
        self.assertEqual(caught.exception.code, "empty_cart")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(CartItem.objects.get().cart.user, self.other)

    def test_deactivated_account_cannot_check_out(self):
        self.add()
        self.customer.is_active = False
        self.customer.save()
        with self.assertRaises(ValidationError):
            self.checkout()
        self.assertFalse(Order.objects.exists())

    def test_one_short_line_rejects_whole_cart_before_payment(self):
        self.add(2)
        violin = self.listing("Violin")
        add_to_cart(user=self.customer, product_id=violin.pk)
        self.first.sold = True
        self.first.save()
        with patch("orders.services.process_mock_payment") as payment:
            with self.assertRaises(ValidationError):
                self.checkout()
            payment.assert_not_called()
        self.assertEqual(CartItem.objects.count(), 2)
        self.assertFalse(Order.objects.exists())
        self.assertEqual(violin.available_units, 2)
        self.assertEqual(self.guitar.available_units, 1)

    def test_failure_keeps_items_and_retry_is_a_new_order(self):
        item = self.add(2)
        failed = self.checkout("FAILURE")
        self.assertEqual(failed.status, OrderStatus.CANCELLED)
        self.assertEqual(failed.payment_status, PaymentStatus.FAILED)
        self.assertIsNone(failed.paid_at)
        self.assertEqual(CartItem.objects.get(), item)
        self.assertEqual(self.guitar.available_units, 2)
        self.assertEqual(failed.items.count(), 2)
        paid = self.checkout()
        self.assertNotEqual(paid.pk, failed.pk)
        failed.refresh_from_db()
        self.assertEqual(failed.payment_status, PaymentStatus.FAILED)
        self.assertEqual(paid.payment_status, PaymentStatus.PAID)
        self.assertEqual(Order.objects.count(), 2)
        self.assertCountEqual(
            paid.items.values_list("product_unit_id", flat=True),
            failed.items.values_list("product_unit_id", flat=True),
        )
        self.assertFalse(CartItem.objects.exists())

    def test_duplicate_submission_and_old_summary_after_cart_refill(self):
        self.add()
        stamp = get_cart_summary(user=self.customer)["updated_at"]
        self.checkout(expected_updated_at=stamp)
        with self.assertRaises(ValidationError):
            self.checkout()
        self.add()
        with self.assertRaises(ValidationError) as error:
            self.checkout(expected_updated_at=stamp)
        self.assertEqual(error.exception.code, "cart_changed")
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(self.guitar.available_units, 1)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_paid_unit_cannot_be_resold_after_manual_stock_edit(self):
        self.add()
        self.checkout()
        self.first.sold = False
        self.first.save()
        self.add()
        self.assertEqual(self.checkout().items.get().product_unit, self.second)
        with self.assertRaises(ValidationError):
            self.add()

    def test_payment_exception_or_unknown_outcome_rolls_back_order(self):
        item = self.add()
        with patch("orders.services.process_mock_payment", side_effect=RuntimeError("offline")):
            with self.assertRaises(RuntimeError):
                self.checkout()
        with self.assertRaises(ValidationError):
            self.checkout("UNKNOWN")
        self.assertFalse(Order.objects.exists())
        self.assertFalse(OrderItem.objects.exists())
        self.assertEqual(CartItem.objects.get(), item)
        self.assertEqual(self.guitar.available_units, 2)

    def test_late_inventory_failure_rolls_back_both_units_and_order(self):
        self.add(2)
        save = ProductUnit.save

        def fail_after_write(unit, **kwargs):
            save(unit, **kwargs)
            if unit.pk == self.second.pk:
                self.assertEqual(self.guitar.available_units, 0)
                raise IntegrityError("Simulated failure")

        with patch.object(ProductUnit, "save", fail_after_write), self.assertRaises(IntegrityError):
            self.checkout()
        self.assertEqual(self.guitar.available_units, 2)
        self.assertFalse(Order.objects.exists())
        self.assertFalse(OrderItem.objects.exists())
        self.assertEqual(CartItem.objects.get().quantity, 2)
