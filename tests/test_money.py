from decimal import Decimal
import unittest

from app.errors import DomainError
from app.money import gold_quantity, validate_amount


class MoneyTests(unittest.TestCase):
    def test_rounding_boundary(self):
        # This is deliberately sensitive to rounding DOWN vs HALF_UP.
        self.assertEqual(gold_quantity(Decimal("19.99"), Decimal("10000.00")), Decimal("0.0019"))
        self.assertEqual(gold_quantity(Decimal("333.33"), Decimal("10000.00")), Decimal("0.0333"))
        self.assertEqual(gold_quantity(Decimal("1.00"), Decimal("10000.00")), Decimal("0.0001"))

    def test_invalid_amounts(self):
        for number in ("-5000", "100000000000", "0.5", "0", "NaN", "Infinity", "1.001", 1.23, True):
            with self.subTest(number=number), self.assertRaises(DomainError):
                validate_amount(number)

    def test_limits_and_zero_quantity(self):
        self.assertEqual(validate_amount("50000"), Decimal("50000.00"))
        with self.assertRaises(DomainError):
            validate_amount("50000.01")
        self.assertEqual(validate_amount("1"), Decimal("1.00"))
        with self.assertRaisesRegex(DomainError, "too small"):
            gold_quantity(Decimal("1.00"), Decimal("100000.00"))
