from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

import pytest

from promocodes import Money, minor_unit_exponent

OPERATIONS = [
    lambda left, right: left + right,
    lambda left, right: left - right,
    lambda left, right: left < right,
    lambda left, right: left <= right,
    lambda left, right: left > right,
    lambda left, right: left >= right,
]
OPERATION_IDS = [
    "add",
    "subtract",
    "less",
    "less or equal",
    "greater",
    "greater or equal",
]


@pytest.mark.parametrize(
    "currency,exponent",
    [
        ("EUR", 2),
        ("eur", 2),
        ("USD", 2),
        ("XYZ", 2),
        ("JPY", 0),
        ("jpy", 0),
        ("KRW", 0),
        ("ISK", 0),
        ("BHD", 3),
        ("bhd", 3),
        ("KWD", 3),
        ("TND", 3),
    ],
)
def test_a_currency_is_settled_in_its_own_minor_unit(currency: str, exponent: int):
    assert minor_unit_exponent(currency) == exponent


@pytest.mark.parametrize(
    "amount,currency,expected",
    [
        ("7.4985", "EUR", "7.50"),
        ("1.005", "EUR", "1.01"),
        ("-1.005", "EUR", "-1.01"),
        ("5", "EUR", "5.00"),
        ("199.90", "JPY", "200"),
        ("1999.5", "JPY", "2000"),
        ("0.5", "JPY", "1"),
        ("1", "BHD", "1.000"),
        ("0.0615", "BHD", "0.062"),
        ("0.1255", "BHD", "0.126"),
    ],
)
def test_quantize_rounds_half_up_to_the_minor_unit(
    amount: str, currency: str, expected: str
):
    rounded = Money(Decimal(amount), currency).quantize()

    assert str(rounded) == f"{expected} {currency}"
    assert rounded == Money(Decimal(expected), currency)


@pytest.mark.parametrize(
    "rounding,expected",
    [(ROUND_HALF_UP, "1.01"), (ROUND_DOWN, "1.00"), (ROUND_HALF_EVEN, "1.00")],
    ids=["half up", "down", "half even"],
)
def test_quantize_takes_the_rounding_mode_it_is_given(rounding: str, expected: str):
    rounded = Money(Decimal("1.005"), "EUR").quantize(rounding)

    assert str(rounded) == f"{expected} EUR"


def test_quantize_refuses_a_rounding_the_decimal_module_does_not_define():
    with pytest.raises(ValueError):
        Money(Decimal("1.005"), "EUR").quantize("half_up")


def test_an_amount_may_be_given_as_an_int_or_a_string():
    assert Money(5, "EUR").amount == Decimal("5")
    assert Money("1.50", "EUR").amount == Decimal("1.50")


def test_a_currency_code_is_upper_cased():
    assert Money(Decimal("1.00"), "eur").currency == "EUR"
    assert Money.zero("jpy").currency == "JPY"


@pytest.mark.parametrize(
    "build,error",
    [
        (lambda: Money(1.5, "EUR"), TypeError),
        (lambda: Money(None, "EUR"), TypeError),
        (lambda: Money(Decimal("NaN"), "EUR"), ValueError),
        (lambda: Money(Decimal("Infinity"), "EUR"), ValueError),
        (lambda: Money(Decimal("1.00"), "EU"), ValueError),
        (lambda: Money(Decimal("1.00"), "EURO"), ValueError),
        (lambda: Money(Decimal("1.00"), "E1R"), ValueError),
        (lambda: Money(Decimal("1.00"), 978), ValueError),
        (lambda: Money(Decimal("1.00"), None), ValueError),
    ],
    ids=[
        "an amount given as a float",
        "an amount that is not a number",
        "an amount that is not a number at all",
        "an infinite amount",
        "a two-letter currency",
        "a four-letter currency",
        "a currency with a digit",
        "a numeric currency code",
        "a missing currency",
    ],
)
def test_impossible_amounts_are_refused_at_construction(build, error):
    with pytest.raises(error):
        build()


def test_amounts_in_one_currency_add_and_subtract():
    assert Money(Decimal("1.50"), "EUR") + Money(Decimal("2.25"), "EUR") == Money(
        Decimal("3.75"), "EUR"
    )
    assert Money(Decimal("1.50"), "EUR") - Money(Decimal("2.00"), "EUR") == Money(
        Decimal("-0.50"), "EUR"
    )
    assert -Money(Decimal("1.50"), "EUR") == Money(Decimal("-1.50"), "EUR")


def test_no_float_ever_touches_an_amount():
    tenth = Money(Decimal("0.10"), "EUR")
    fifth = Money(Decimal("0.20"), "EUR")

    assert str(tenth + fifth) == "0.30 EUR"


@pytest.mark.parametrize("operation", OPERATIONS, ids=OPERATION_IDS)
def test_every_operation_refuses_a_foreign_currency(operation):
    with pytest.raises(ValueError):
        operation(Money(Decimal("1.00"), "EUR"), Money(Decimal("1.00"), "USD"))


@pytest.mark.parametrize("operation", OPERATIONS, ids=OPERATION_IDS)
def test_every_operation_refuses_something_that_is_not_money(operation):
    with pytest.raises(TypeError):
        operation(Money(Decimal("1.00"), "EUR"), Decimal("1.00"))


def test_amounts_compare_by_value_not_by_exponent():
    assert Money(Decimal("1.0"), "EUR") == Money(Decimal("1.00"), "EUR")
    assert len({Money(Decimal("1.0"), "EUR"), Money(Decimal("1.00"), "EUR")}) == 1
    assert Money(Decimal("1.00"), "EUR") != Money(Decimal("1.00"), "USD")
    assert Money(Decimal("1.00"), "EUR") != Decimal("1.00")


def test_order_follows_the_amount():
    small = Money(Decimal("1.00"), "EUR")
    large = Money(Decimal("2.00"), "EUR")

    assert (small < large, small <= large, small > large, small >= large) == (
        True,
        True,
        False,
        False,
    )
    assert (small < small, small <= small, small >= small) == (False, True, True)


def test_zero_and_sign_are_reported():
    assert Money.zero("EUR").is_zero is True
    assert Money(Decimal("0.00"), "EUR").is_negative is False
    assert Money(Decimal("-0.01"), "EUR").is_negative is True
    assert Money(Decimal("0.01"), "EUR").is_zero is False


def test_a_money_renders_as_amount_and_code():
    assert str(Money(Decimal("7.50"), "EUR")) == "7.50 EUR"
    assert str(Money.zero("JPY")) == "0 JPY"


def test_an_amount_cannot_be_rewritten_in_place():
    basket = Money(Decimal("1.00"), "EUR")

    with pytest.raises(FrozenInstanceError):
        basket.amount = Decimal("2.00")
