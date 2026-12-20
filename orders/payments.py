"""Local development and tests only. Never accept a payment outcome from a shopper."""

from decimal import Decimal

from django.core.exceptions import ValidationError

# Match the order's precision and return the status checkout will record.
from .models import Order, PaymentStatus


def process_mock_payment(*, amount, outcome):
    """Simulate an immediate response without card data or a network call."""
    if not isinstance(amount, Decimal) or not amount.is_finite():
        raise ValidationError("Use a finite Decimal amount.", code="invalid_amount")
    Order._meta.get_field("total_amount").clean(amount, None)
    if outcome == "SUCCESS":
        return PaymentStatus.PAID
    if outcome == "FAILURE":
        return PaymentStatus.FAILED
    raise ValidationError("Unsupported mock payment outcome.", code="invalid_outcome")
