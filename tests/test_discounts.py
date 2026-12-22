from __future__ import annotations

from decimal import (
    ROUND_CEILING,
    ROUND_DOWN,
    ROUND_FLOOR,
    ROUND_HALF_EVEN,
    ROUND_HALF_UP,
    ROUND_UP,
    Decimal,
)

import pytest

from promocodes import Discount, FixedDiscount, Money, PercentageDiscount


def eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


def money(amount: str, currency: str) -> Money:
    return Money(Decimal(amount), currency)


class RawDiscount(Discount):
    """A kind handing back an unclamped amount, to test what compute() adds."""

    def __init__(self, raw: Money) -> None:
        self._raw = raw

    def _amount_for(self, total: Money) -> Money:
        return self._raw


@pytest.mark.parametrize(
    "currency,total,percent,expected",
    [
        ("EUR", "49.99", "15", "7.50"),
        ("EUR", "80.00", "10", "8.00"),
        ("EUR", "10.10", "5", "0.51"),
        ("EUR", "0.10", "5", "0.01"),
        ("JPY", "1999", "10", "200"),
        ("JPY", "1005", "10", "101"),
        ("JPY", "1015", "10", "102"),
        ("BHD", "1.000", "12.5", "0.125"),
        ("BHD", "0.123", "50", "0.062"),
        ("BHD", "19.999", "7", "1.400"),
    ],
)
def test_a_percentage_is_rounded_to_the_currency_unit(
    currency: str, total: str, percent: str, expected: str
):
    basket = money(total, currency)
    discount = PercentageDiscount(Decimal(percent))

    taken = discount.compute(basket)

    assert str(taken) == f"{expected} {currency}"
    assert taken == money(expected, currency)
    assert discount.apply(basket) == basket - money(expected, currency)


@pytest.mark.parametrize(
    "rounding,expected",
    [
        (ROUND_HALF_UP, "0.51"),
        (ROUND_HALF_EVEN, "0.50"),
        (ROUND_DOWN, "0.50"),
        (ROUND_UP, "0.51"),
        (ROUND_FLOOR, "0.50"),
        (ROUND_CEILING, "0.51"),
    ],
    ids=["half up", "half even", "down", "up", "floor", "ceiling"],
)
def test_a_half_cent_is_rounded_the_way_the_campaign_asks(rounding: str, expected: str):
    discount = PercentageDiscount(Decimal("5"), rounding=rounding)

    assert str(discount.compute(eur("10.10"))) == f"{expected} EUR"


def test_half_up_is_the_default_rounding():
    assert PercentageDiscount(Decimal("5")).rounding == ROUND_HALF_UP


def test_a_percentage_may_be_given_as_an_int_or_a_string():
    assert PercentageDiscount(10).percent == Decimal("10")
    assert PercentageDiscount("12.5").compute(eur("100.00")) == eur("12.50")


def test_the_percentage_bounds_are_inclusive():
    assert PercentageDiscount(Decimal("0")).percent == Decimal("0")
    assert PercentageDiscount(Decimal("100")).percent == Decimal("100")


def test_a_zero_percentage_takes_nothing_off():
    assert PercentageDiscount(Decimal("0")).compute(eur("49.99")) == eur("0.00")
    assert PercentageDiscount(Decimal("0")).apply(eur("49.99")) == eur("49.99")


def test_a_discount_never_exceeds_the_total():
    assert FixedDiscount(eur("20.00")).compute(eur("5.00")) == eur("5.00")
    assert FixedDiscount(eur("20.00")).apply(eur("5.00")) == eur("0.00")
    assert FixedDiscount(money("5", "JPY")).compute(money("3", "JPY")) == money(
        "3", "JPY"
    )


def test_a_discount_worth_the_whole_total_leaves_nothing_to_pay():
    assert PercentageDiscount(Decimal("100")).compute(eur("49.99")) == eur("49.99")
    assert PercentageDiscount(Decimal("100")).apply(eur("49.99")) == eur("0.00")
    assert FixedDiscount(eur("49.99")).apply(eur("49.99")) == eur("0.00")


def test_a_discount_on_a_zero_total_is_zero():
    assert PercentageDiscount(Decimal("50")).compute(Money.zero("EUR")) == Money.zero(
        "EUR"
    )
    assert FixedDiscount(eur("5.00")).compute(Money.zero("EUR")) == Money.zero("EUR")
    assert FixedDiscount(eur("5.00")).apply(Money.zero("EUR")) == Money.zero("EUR")


def test_a_subclass_inherits_the_clamp():
    assert RawDiscount(eur("-5.00")).compute(eur("20.00")) == eur("0.00")
    assert RawDiscount(eur("-5.00")).apply(eur("20.00")) == eur("20.00")
    assert RawDiscount(eur("50.00")).compute(eur("20.00")) == eur("20.00")
    assert RawDiscount(eur("50.00")).apply(eur("20.00")) == eur("0.00")
    assert RawDiscount(eur("5.00")).apply(eur("20.00")) == eur("15.00")


def test_a_subclass_returning_a_foreign_amount_is_refused():
    with pytest.raises(ValueError):
        RawDiscount(money("5.00", "USD")).compute(eur("20.00"))


def test_a_capped_percentage_stops_at_the_cap():
    twenty = PercentageDiscount(Decimal("20"), up_to=eur("10.00"))

    assert twenty.compute(eur("100.00")) == eur("10.00")
    assert twenty.apply(eur("100.00")) == eur("90.00")


def test_a_capped_percentage_below_the_cap_is_the_percentage():
    twenty = PercentageDiscount(Decimal("20"), up_to=eur("10.00"))

    assert twenty.compute(eur("30.00")) == eur("6.00")
    assert twenty.apply(eur("30.00")) == eur("24.00")


def test_a_percentage_worth_exactly_its_cap_is_allowed():
    twenty = PercentageDiscount(Decimal("20"), up_to=eur("10.00"))

    assert twenty.compute(eur("50.00")) == eur("10.00")


def test_a_cap_is_compared_after_the_rounding():
    capped = PercentageDiscount(Decimal("10"), up_to=money("100", "JPY"))

    assert capped.compute(money("1005", "JPY")) == money("100", "JPY")
    assert capped.compute(money("995", "JPY")) == money("100", "JPY")


def test_a_zero_cap_takes_nothing_off():
    capped = PercentageDiscount(Decimal("50"), up_to=Money.zero("EUR"))

    assert capped.compute(eur("80.00")) == eur("0.00")
    assert capped.apply(eur("80.00")) == eur("80.00")


def test_the_cap_does_not_lift_the_clamp_to_the_total():
    capped = PercentageDiscount(Decimal("100"), up_to=eur("50.00"))

    assert capped.compute(eur("3.00")) == eur("3.00")
    assert capped.apply(eur("3.00")) == eur("0.00")


def test_an_uncapped_percentage_is_unchanged():
    twenty = PercentageDiscount(Decimal("20"))

    assert twenty.up_to is None
    assert twenty.compute(eur("100.00")) == eur("20.00")


@pytest.mark.parametrize(
    "build,error",
    [
        (lambda: PercentageDiscount(Decimal("20"), up_to=eur("-1.00")), ValueError),
        (lambda: PercentageDiscount(Decimal("20"), up_to=Decimal("10.00")), TypeError),
        (lambda: PercentageDiscount(Decimal("101")), ValueError),
        (lambda: PercentageDiscount(Decimal("100.01")), ValueError),
        (lambda: PercentageDiscount(Decimal("-1")), ValueError),
        (lambda: PercentageDiscount(Decimal("NaN")), ValueError),
        (lambda: PercentageDiscount(Decimal("Infinity")), ValueError),
        (lambda: PercentageDiscount(None), TypeError),
        (lambda: PercentageDiscount(10.0), TypeError),
        (lambda: PercentageDiscount(Decimal("20"), rounding="half_up"), ValueError),
        (
            lambda: PercentageDiscount(Decimal("20"), up_to=money("0.005", "EUR")),
            ValueError,
        ),
        (lambda: FixedDiscount(eur("-5.00")), ValueError),
        (lambda: FixedDiscount(Decimal("5.00")), TypeError),
        (lambda: FixedDiscount(money("0.005", "EUR")), ValueError),
        (lambda: FixedDiscount(money("5.5", "JPY")), ValueError),
    ],
    ids=[
        "a negative cap",
        "a cap that is not Money",
        "a percentage above 100",
        "a percentage just above 100",
        "a negative percentage",
        "a percentage that is not a number at all",
        "an infinite percentage",
        "a percentage that is not a number",
        "a percentage given as a float",
        "a rounding the decimal module does not define",
        "a cap finer than a cent",
        "a negative fixed amount",
        "a fixed amount that is not Money",
        "a fixed amount finer than a cent",
        "a fixed amount of half a yen",
    ],
)
def test_impossible_discounts_are_refused_at_construction(build, error):
    with pytest.raises(error):
        build()


def test_an_amount_the_currency_can_be_paid_in_is_accepted():
    assert FixedDiscount(eur("5.00")).amount == eur("5.00")
    assert FixedDiscount(money("5", "JPY")).amount == money("5", "JPY")
    assert FixedDiscount(money("0.125", "KWD")).amount == money("0.125", "KWD")
    assert PercentageDiscount(
        Decimal("20"), up_to=money("0.125", "KWD")
    ).up_to == money("0.125", "KWD")


def test_a_cap_in_another_currency_is_refused_when_the_discount_is_computed():
    capped = PercentageDiscount(Decimal("20"), up_to=money("10.00", "USD"))

    with pytest.raises(ValueError):
        capped.compute(eur("100.00"))


def test_a_fixed_discount_in_another_currency_is_refused():
    with pytest.raises(ValueError):
        FixedDiscount(money("5.00", "USD")).compute(eur("40.00"))
    with pytest.raises(ValueError):
        FixedDiscount(money("5.00", "USD")).apply(eur("40.00"))


@pytest.mark.parametrize(
    "discount",
    [
        PercentageDiscount(Decimal("10")),
        PercentageDiscount(Decimal("10"), up_to=Money(Decimal("1.00"), "EUR")),
        FixedDiscount(Money(Decimal("5.00"), "EUR")),
    ],
    ids=["a percentage", "a capped percentage", "a fixed amount"],
)
def test_a_negative_total_is_a_programming_error(discount: Discount):
    with pytest.raises(ValueError):
        discount.compute(eur("-0.01"))
    with pytest.raises(ValueError):
        discount.apply(eur("-1.00"))
