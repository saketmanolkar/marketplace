from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .models import PaymentStatus
from .payments import process_mock_payment


class MockPaymentTests(SimpleTestCase):
    def test_deterministic_outcomes_without_database_access(self):
        for outcome, expected in (("SUCCESS", PaymentStatus.PAID), ("FAILURE", PaymentStatus.FAILED)):
            for _ in range(2):
                self.assertEqual(
                    process_mock_payment(amount=Decimal("10.05"), outcome=outcome), expected
                )

    def test_invalid_amounts_and_precision(self):
        for amount in (True, None, 1.2, "12.00", Decimal("0"), Decimal("-1"), Decimal("NaN"),
                       Decimal("Infinity"), Decimal("1.001"), Decimal("10000000000.00")):
            with self.subTest(amount=amount), self.assertRaises(ValidationError):
                process_mock_payment(amount=amount, outcome="SUCCESS")

    def test_unknown_outcomes_do_not_count_as_declines(self):
        for outcome in (True, None, "success", "PAID", "UNKNOWN"):
            with self.assertRaises(ValidationError):
                process_mock_payment(amount=Decimal("1.00"), outcome=outcome)
