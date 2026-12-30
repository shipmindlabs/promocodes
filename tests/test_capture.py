from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Optional

import pytest

from promocodes import (
    Audience,
    CaptureRejected,
    FixedDiscount,
    InMemoryRedemptionStore,
    Money,
    PercentageDiscount,
    PromoCode,
    PromoCodeRejected,
    Quote,
    RedemptionConflict,
    Rejection,
    Reservation,
    UsageCounts,
    UsageLimits,
    ValidityWindow,
    capture,
    quote,
    redeem,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
TEN = PercentageDiscount(Decimal("10"))


def eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


def test_quote_prices_the_cart():
    promo = PromoCode("save10", PercentageDiscount(Decimal("10")))

    cart = quote(promo, eur("80.00"), customer="alice", now=START)

    assert cart.code == "SAVE10"
    assert cart.customer == "alice"
    assert cart.discount == eur("8.00")
    assert cart.payable == eur("72.00")
    assert cart.quoted_at == START
    assert cart.expires_at is None


def test_a_quote_keeps_the_basket_it_was_priced_for():
    cart = quote(PromoCode("SAVE10", TEN), eur("80.00"), now=START)

    assert cart.total == eur("80.00")
    assert cart.discount + cart.payable == cart.total
    assert cart.customer is None


def test_quote_carries_the_window_end():
    ends_at = START + timedelta(hours=1)
    promo = PromoCode(
        "FLASH",
        PercentageDiscount(Decimal("20")),
        window=ValidityWindow(START, ends_at),
    )

    cart = quote(promo, eur("50.00"), now=START)

    assert cart.expires_at == ends_at
    assert cart.is_expired(START + timedelta(minutes=30)) is False
    assert cart.is_expired(ends_at) is True


def test_quote_refuses_a_code_that_is_already_dead():
    promo = PromoCode(
        "FLASH",
        PercentageDiscount(Decimal("20")),
        window=ValidityWindow(START, START + timedelta(hours=1)),
    )

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("50.00"), now=START + timedelta(days=1))

    assert refused.value.rejection is Rejection.EXPIRED


def test_quote_refuses_a_code_whose_window_has_not_opened():
    promo = PromoCode("SOON", TEN, window=ValidityWindow(START + HOUR, None))

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("80.00"), now=START)

    assert refused.value.rejection is Rejection.NOT_STARTED


def test_a_quote_of_a_window_that_only_opens_never_expires():
    promo = PromoCode("SOON", TEN, window=ValidityWindow(START, None))

    cart = quote(promo, eur("80.00"), now=START)

    assert cart.expires_at is None
    assert cart.is_expired(START + timedelta(days=365)) is False


def test_quote_normalizes_the_code_and_the_customer():
    promo = PromoCode("  save10 ", TEN)

    cart = quote(promo, eur("80.00"), customer="  alice ", now=START)

    assert cart.code == "SAVE10"
    assert cart.customer == "alice"


def test_quote_defaults_to_the_current_time():
    promo = PromoCode(
        "OPEN",
        TEN,
        window=ValidityWindow(None, datetime(2100, 1, 1, tzinfo=timezone.utc)),
    )

    before = datetime.now(timezone.utc)
    cart = quote(promo, eur("50.00"))
    after = datetime.now(timezone.utc)

    assert before <= cart.quoted_at <= after
    assert cart.is_expired() is False


def test_a_quote_without_a_window_never_expires():
    cart = quote(PromoCode("OPEN", TEN), eur("50.00"), now=START)

    assert cart.expires_at is None
    assert cart.is_expired(START - timedelta(days=365)) is False
    assert cart.is_expired() is False


def test_is_expired_compares_against_an_aware_moment():
    promo = PromoCode("FLASH", TEN, window=ValidityWindow(START, START + HOUR))
    cart = quote(promo, eur("50.00"), now=START)

    with pytest.raises(TypeError):
        cart.is_expired(datetime(2026, 1, 1))


def test_a_quote_without_a_window_never_reaches_the_comparison():
    cart = quote(PromoCode("OPEN", TEN), eur("50.00"), now=START)

    assert cart.is_expired(datetime(2026, 1, 1)) is False


def test_a_quote_cannot_be_rewritten_in_place():
    cart = quote(PromoCode("SAVE10", TEN), eur("80.00"), now=START)

    with pytest.raises(FrozenInstanceError):
        cart.discount = eur("50.00")


def test_quotes_of_the_same_values_are_the_same_quote():
    promo = PromoCode("SAVE10", TEN)

    assert quote(promo, eur("80.00"), now=START) == quote(
        promo, eur("80.00"), now=START
    )
    assert quote(promo, eur("80.00"), now=START) != quote(
        promo, eur("90.00"), now=START
    )


def test_quote_refuses_a_code_whose_cap_is_already_spent():
    promo = PromoCode("CAP1", TEN, limits=UsageLimits(total=1))

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("80.00"), usage=UsageCounts(1, 0), now=START)

    assert refused.value.rejection is Rejection.EXHAUSTED


def test_quote_refuses_a_customer_who_already_spent_the_code():
    promo = PromoCode("ONCE", TEN, limits=UsageLimits(per_customer=1))

    with pytest.raises(PromoCodeRejected) as refused:
        quote(
            promo,
            eur("80.00"),
            customer="alice",
            usage=UsageCounts(3, 1),
            now=START,
        )

    assert refused.value.rejection is Rejection.CUSTOMER_LIMIT_REACHED


def test_quote_refuses_a_code_that_needs_a_customer():
    promo = PromoCode("ONCE", TEN, limits=UsageLimits(per_customer=1))

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("80.00"), now=START)

    assert refused.value.rejection is Rejection.CUSTOMER_REQUIRED


def test_quote_refuses_a_stranger_to_an_assigned_code():
    promo = PromoCode("VIP", TEN, audience=Audience.assigned_to("alice"))

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("80.00"), customer="carol", now=START)

    assert refused.value.rejection is Rejection.NOT_ASSIGNED


def test_quote_refuses_a_basket_below_the_minimum():
    promo = PromoCode(
        "SHIP5", FixedDiscount(eur("5.00")), minimum_total=eur("30.00")
    )

    with pytest.raises(PromoCodeRejected) as refused:
        quote(promo, eur("29.99"), now=START)

    assert refused.value.rejection is Rejection.BELOW_MINIMUM


@pytest.mark.parametrize(
    "call,error",
    [
        (lambda promo: quote("SAVE10", eur("80.00"), now=START), TypeError),
        (lambda promo: quote(promo, Decimal("80.00"), now=START), TypeError),
        (
            lambda promo: quote(promo, eur("80.00"), customer="  ", now=START),
            ValueError,
        ),
        (lambda promo: quote(promo, eur("80.00"), customer=7, now=START), TypeError),
        (
            lambda promo: quote(promo, eur("80.00"), usage=(0, 0), now=START),
            TypeError,
        ),
        (
            lambda promo: quote(promo, eur("80.00"), now=datetime(2026, 1, 1)),
            ValueError,
        ),
        (lambda promo: quote(promo, eur("80.00"), now="2026-01-01"), TypeError),
        (lambda promo: quote(promo, eur("-1.00"), now=START), ValueError),
    ],
    ids=[
        "a code that is not a PromoCode",
        "a total that is not Money",
        "a blank customer",
        "a customer that is not a string",
        "counters that are not UsageCounts",
        "a naive moment",
        "a moment that is not a datetime",
        "a basket that owes money",
    ],
)
def test_quote_validates_its_arguments(call, error):
    promo = PromoCode("SAVE10", TEN)

    with pytest.raises(error):
        call(promo)


def test_capture_spends_a_quote_that_is_still_good():
    promo = PromoCode(
        "SAVE10",
        PercentageDiscount(Decimal("10")),
        limits=UsageLimits(total=5, per_customer=1),
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), customer="alice", now=START)

    paid_at = START + timedelta(minutes=2)
    receipt = capture(promo, store, cart, now=paid_at)

    assert receipt.discount == eur("8.00")
    assert receipt.total == eur("72.00")
    assert receipt.usage == UsageCounts(1, 1)
    assert receipt.redeemed_at == paid_at


def test_capture_refuses_a_quote_whose_window_closed_meanwhile():
    promo = PromoCode(
        "FLASH",
        PercentageDiscount(Decimal("20")),
        window=ValidityWindow(START, START + timedelta(hours=1)),
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("50.00"), now=START)

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, cart, now=START + timedelta(hours=2))

    assert refused.value.rejection is Rejection.EXPIRED
    assert refused.value.quote is cart
    assert isinstance(refused.value, PromoCodeRejected)
    assert store.usage_for("FLASH") == UsageCounts(0, 0)


def test_capture_refuses_a_window_that_was_pushed_into_the_future():
    promo = PromoCode("SOON", TEN, window=ValidityWindow(START, None))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), now=START)

    edited = PromoCode("SOON", TEN, window=ValidityWindow(START + HOUR, None))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.NOT_STARTED
    assert store.usage_for("SOON") == UsageCounts(0, 0)


def test_capture_refuses_a_quote_whose_cap_was_spent_meanwhile():
    promo = PromoCode(
        "LASTONE", FixedDiscount(eur("5.00")), limits=UsageLimits(total=1)
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("40.00"), now=START)

    redeem(promo, store, eur("40.00"), now=START)

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, cart, now=START)

    assert refused.value.rejection is Rejection.EXHAUSTED
    assert store.usage_for("LASTONE") == UsageCounts(1, 0)


def test_capture_refuses_a_customer_who_spent_the_code_meanwhile():
    promo = PromoCode("ONCE", TEN, limits=UsageLimits(per_customer=1))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), customer="alice", now=START)

    redeem(promo, store, eur("80.00"), customer="alice", now=START)

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, cart, now=START + timedelta(minutes=1))

    assert refused.value.rejection is Rejection.CUSTOMER_LIMIT_REACHED
    assert store.usage_for("ONCE", customer="alice") == UsageCounts(1, 1)


def test_capture_refuses_a_customer_dropped_from_the_audience():
    quoted_for_alice = PromoCode(
        "VIP", TEN, audience=Audience.assigned_to("alice", "bob")
    )
    store = InMemoryRedemptionStore()
    cart = quote(quoted_for_alice, eur("80.00"), customer="alice", now=START)

    edited = PromoCode("VIP", TEN, audience=Audience.assigned_to("bob"))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.NOT_ASSIGNED
    assert store.usage_for("VIP", customer="alice") == UsageCounts(0, 0)


def test_a_per_customer_cap_added_since_an_anonymous_quote_is_refused():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE10", PercentageDiscount(Decimal("10"))), eur("80.00"), now=START
    )

    edited = PromoCode(
        "SAVE10",
        PercentageDiscount(Decimal("10")),
        limits=UsageLimits(per_customer=1),
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.CUSTOMER_REQUIRED
    assert store.usage_for("SAVE10") == UsageCounts(0, 0)


def test_a_minimum_added_since_the_quote_is_checked_against_the_quoted_total():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SHIP5", FixedDiscount(eur("5.00"))), eur("20.00"), now=START
    )

    edited = PromoCode(
        "SHIP5", FixedDiscount(eur("5.00")), minimum_total=eur("30.00")
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.BELOW_MINIMUM
    assert store.usage_for("SHIP5") == UsageCounts(0, 0)


def test_capture_spends_the_code_for_the_quoted_customer():
    promo = PromoCode(
        "SAVE10", TEN, limits=UsageLimits(total=5, per_customer=2)
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), customer="  alice ", now=START)

    receipt = capture(promo, store, cart, now=START)

    assert receipt.customer == "alice"
    assert store.usage_for("SAVE10", customer="alice") == UsageCounts(1, 1)
    assert store.usage_for("SAVE10", customer="bob") == UsageCounts(1, 0)


def test_capture_refuses_a_campaign_edited_since_the_quote():
    quoted_at_ten = PromoCode("SAVE10", PercentageDiscount(Decimal("10")))
    store = InMemoryRedemptionStore()
    cart = quote(quoted_at_ten, eur("80.00"), customer="alice", now=START)

    edited = PromoCode("SAVE10", PercentageDiscount(Decimal("5")))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START + timedelta(minutes=2))

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert refused.value.quote is cart
    assert isinstance(refused.value, PromoCodeRejected)
    assert store.usage_for("SAVE10", customer="alice") == UsageCounts(0, 0)


def test_a_capture_refusal_reads_as_the_reason_it_carries():
    quoted_at_ten = PromoCode("SAVE10", PercentageDiscount(Decimal("10")))
    store = InMemoryRedemptionStore()
    cart = quote(quoted_at_ten, eur("80.00"), now=START)

    edited = PromoCode("SAVE10", PercentageDiscount(Decimal("5")))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.code == "SAVE10"
    assert refused.value.rejection.slug == "terms_changed"
    assert str(refused.value) == (
        "SAVE10: the discount changed since the code was quoted"
    )


def test_capture_refuses_a_fixed_amount_that_was_raised():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SHIP5", FixedDiscount(eur("5.00"))), eur("40.00"), now=START
    )

    edited = PromoCode("SHIP5", FixedDiscount(eur("12.00")))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("SHIP5") == UsageCounts(0, 0)


def test_the_terms_are_compared_before_the_clock():
    window = ValidityWindow(START, START + HOUR)
    quoted_at_twenty = PromoCode(
        "FLASH", PercentageDiscount(Decimal("20")), window=window
    )
    store = InMemoryRedemptionStore()
    cart = quote(quoted_at_twenty, eur("50.00"), now=START)

    edited = PromoCode("FLASH", PercentageDiscount(Decimal("10")), window=window)

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START + timedelta(hours=2))

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("FLASH") == UsageCounts(0, 0)


def test_the_terms_are_compared_before_the_counters():
    limits = UsageLimits(total=1)
    quoted_at_ten = PromoCode(
        "LASTONE", PercentageDiscount(Decimal("10")), limits=limits
    )
    store = InMemoryRedemptionStore()
    cart = quote(quoted_at_ten, eur("80.00"), now=START)

    redeem(quoted_at_ten, store, eur("80.00"), now=START)
    edited = PromoCode(
        "LASTONE", PercentageDiscount(Decimal("5")), limits=limits
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("LASTONE") == UsageCounts(1, 0)


def test_a_rounding_mode_edited_since_the_quote_is_a_change():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE5", PercentageDiscount(Decimal("5"))), eur("10.10"), now=START
    )
    assert cart.discount == eur("0.51")

    edited = PromoCode(
        "SAVE5", PercentageDiscount(Decimal("5"), rounding=ROUND_DOWN)
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("SAVE5") == UsageCounts(0, 0)


def test_a_cap_added_since_the_quote_is_a_change():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE20", PercentageDiscount(Decimal("20"))),
        eur("100.00"),
        now=START,
    )

    edited = PromoCode(
        "SAVE20", PercentageDiscount(Decimal("20"), up_to=eur("10.00"))
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("SAVE20") == UsageCounts(0, 0)


def test_a_cap_too_high_to_bite_is_not_a_change():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE20", PercentageDiscount(Decimal("20"))),
        eur("30.00"),
        now=START,
    )

    edited = PromoCode(
        "SAVE20", PercentageDiscount(Decimal("20"), up_to=eur("10.00"))
    )
    receipt = capture(edited, store, cart, now=START)

    assert receipt.discount == eur("6.00")
    assert receipt.total == eur("24.00")


def test_a_raise_the_basket_clamps_away_is_not_a_change():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SHIP5", FixedDiscount(eur("5.00"))), eur("4.00"), now=START
    )
    assert cart.discount == eur("4.00")
    assert cart.payable == eur("0.00")

    edited = PromoCode("SHIP5", FixedDiscount(eur("20.00")))
    receipt = capture(edited, store, cart, now=START)

    assert receipt.discount == eur("4.00")
    assert receipt.total == eur("0.00")


def test_a_discount_worth_the_same_amount_is_not_a_change():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE10", PercentageDiscount(Decimal("10"))), eur("80.00"), now=START
    )

    rewritten = PromoCode("SAVE10", FixedDiscount(eur("8.00")))
    receipt = capture(rewritten, store, cart, now=START)

    assert receipt.discount == cart.discount
    assert receipt.total == cart.payable


def test_a_quote_that_takes_nothing_off_captures_unchanged():
    promo = PromoCode("ZERO", PercentageDiscount(Decimal("0")))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), now=START)

    assert cart.discount == eur("0.00")
    assert cart.payable == eur("80.00")

    receipt = capture(promo, store, cart, now=START)

    assert receipt.discount == eur("0.00")
    assert receipt.total == eur("80.00")


def test_a_quote_in_a_zero_decimal_currency_captures_unchanged():
    promo = PromoCode("JP10", PercentageDiscount(Decimal("10")))
    store = InMemoryRedemptionStore()
    cart = quote(promo, Money(Decimal("1005"), "JPY"), now=START)

    assert cart.discount == Money(Decimal("101"), "JPY")

    receipt = capture(promo, store, cart, now=START)

    assert receipt.discount == Money(Decimal("101"), "JPY")
    assert receipt.total == Money(Decimal("904"), "JPY")


def test_an_explicit_total_charges_the_terms_of_the_moment():
    store = InMemoryRedemptionStore()
    cart = quote(
        PromoCode("SAVE10", PercentageDiscount(Decimal("10"))), eur("80.00"), now=START
    )

    edited = PromoCode("SAVE10", PercentageDiscount(Decimal("5")))
    receipt = capture(edited, store, cart, total=eur("80.00"), now=START)

    assert receipt.discount == eur("4.00")
    assert receipt.total == eur("76.00")


def test_capture_reprices_the_amount_actually_charged():
    promo = PromoCode("HALF", PercentageDiscount(Decimal("50")))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("100.00"), now=START)

    receipt = capture(promo, store, cart, total=eur("40.00"), now=START)

    assert receipt.discount == eur("20.00")
    assert receipt.total == eur("20.00")


def test_capture_refuses_a_basket_that_fell_below_the_minimum():
    promo = PromoCode(
        "SHIP5", FixedDiscount(eur("5.00")), minimum_total=eur("30.00")
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("35.00"), now=START)

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, cart, total=eur("20.00"), now=START)

    assert refused.value.rejection is Rejection.BELOW_MINIMUM
    assert store.usage_for("SHIP5") == UsageCounts(0, 0)


def test_a_basket_that_grew_is_charged_on_the_larger_total():
    promo = PromoCode(
        "SHIP5", FixedDiscount(eur("5.00")), minimum_total=eur("30.00")
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("35.00"), now=START)

    receipt = capture(promo, store, cart, total=eur("60.00"), now=START)

    assert receipt.discount == eur("5.00")
    assert receipt.total == eur("55.00")


def test_a_basket_that_emptied_still_spends_the_code():
    promo = PromoCode("SHIP5", FixedDiscount(eur("5.00")))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("40.00"), now=START)

    receipt = capture(promo, store, cart, total=Money.zero("EUR"), now=START)

    assert receipt.discount == eur("0.00")
    assert receipt.total == eur("0.00")
    assert store.usage_for("SHIP5") == UsageCounts(1, 0)


def test_a_fixed_discount_cannot_be_charged_in_another_currency():
    promo = PromoCode("SHIP5", FixedDiscount(eur("5.00")))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("40.00"), now=START)

    with pytest.raises(ValueError) as refused:
        capture(promo, store, cart, total=Money(Decimal("40.00"), "USD"), now=START)

    assert not isinstance(refused.value, CaptureRejected)


def test_a_minimum_cannot_be_checked_against_another_currency():
    promo = PromoCode(
        "SHIP5", FixedDiscount(eur("5.00")), minimum_total=eur("30.00")
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("40.00"), now=START)

    with pytest.raises(ValueError) as refused:
        capture(promo, store, cart, total=Money(Decimal("40.00"), "USD"), now=START)

    assert not isinstance(refused.value, CaptureRejected)
    assert store.usage_for("SHIP5") == UsageCounts(0, 0)


def test_capture_replays_a_redelivered_confirmation():
    promo = PromoCode(
        "SAVE10", PercentageDiscount(Decimal("10")), limits=UsageLimits(total=5)
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), now=START)

    first = capture(promo, store, cart, now=START, idempotency_key="evt_1")
    again = capture(promo, store, cart, now=START, idempotency_key="evt_1")

    assert first.replayed is False
    assert again.replayed is True
    assert again.usage == first.usage
    assert store.usage_for("SAVE10") == UsageCounts(1, 0)


def test_a_redelivered_confirmation_for_another_quotes_customer_is_refused():
    promo = PromoCode("SAVE10", TEN, limits=UsageLimits(total=5))
    store = InMemoryRedemptionStore()
    for_alice = quote(promo, eur("80.00"), customer="alice", now=START)
    for_bob = quote(promo, eur("80.00"), customer="bob", now=START)

    capture(promo, store, for_alice, now=START, idempotency_key="evt_1")

    with pytest.raises(ValueError, match="evt_1.*another customer") as refused:
        capture(promo, store, for_bob, now=START, idempotency_key="evt_1")

    assert not isinstance(refused.value, CaptureRejected)
    assert store.usage_for("SAVE10", customer="alice") == UsageCounts(1, 1)
    assert store.usage_for("SAVE10", customer="bob") == UsageCounts(1, 0)


def test_a_receipt_carries_the_key_the_payment_was_confirmed_with():
    promo = PromoCode("SAVE10", TEN, limits=UsageLimits(total=5))
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), customer="alice", now=START)

    receipt = capture(promo, store, cart, now=START, idempotency_key="  evt_7 ")

    assert receipt.code == "SAVE10"
    assert receipt.customer == "alice"
    assert receipt.idempotency_key == "evt_7"
    assert receipt.replayed is False

    again = capture(promo, store, cart, now=START, idempotency_key="evt_7")

    assert again.replayed is True
    assert store.usage_for("SAVE10", customer="alice") == UsageCounts(1, 1)


def test_a_replayed_confirmation_outlives_the_window_closing():
    ends_at = START + HOUR
    promo = PromoCode(
        "FLASH",
        PercentageDiscount(Decimal("20")),
        window=ValidityWindow(START, ends_at),
        limits=UsageLimits(total=1, per_customer=1),
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("50.00"), customer="alice", now=START)

    first = capture(promo, store, cart, now=START, idempotency_key="evt_1")
    again = capture(
        promo, store, cart, now=ends_at + timedelta(days=1), idempotency_key="evt_1"
    )

    assert again.replayed is True
    assert again.usage == first.usage == UsageCounts(1, 1)
    assert store.usage_for("FLASH", customer="alice") == UsageCounts(1, 1)


def test_a_replayed_confirmation_is_still_checked_against_the_quoted_terms():
    quoted_at_ten = PromoCode(
        "SAVE10", PercentageDiscount(Decimal("10")), limits=UsageLimits(total=5)
    )
    store = InMemoryRedemptionStore()
    cart = quote(quoted_at_ten, eur("80.00"), now=START)

    capture(quoted_at_ten, store, cart, now=START, idempotency_key="evt_1")
    edited = PromoCode("SAVE10", PercentageDiscount(Decimal("5")))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START, idempotency_key="evt_1")

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("SAVE10") == UsageCounts(1, 0)


def test_a_replayed_confirmation_is_priced_on_the_total_it_is_given():
    promo = PromoCode(
        "SAVE10", PercentageDiscount(Decimal("10")), limits=UsageLimits(total=5)
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), now=START)

    first = capture(promo, store, cart, now=START, idempotency_key="evt_1")
    again = capture(
        promo, store, cart, total=eur("40.00"), now=START, idempotency_key="evt_1"
    )

    assert again.replayed is True
    assert again.discount == eur("4.00")
    assert again.total == eur("36.00")
    assert again.usage == first.usage
    assert store.usage_for("SAVE10") == UsageCounts(1, 0)


class ContendedStore:
    """A store whose counters always move under the caller."""

    def __init__(self) -> None:
        self.writes = 0

    def usage_for(self, code: str, *, customer: Optional[str] = None) -> UsageCounts:
        return UsageCounts()

    def replay_for(
        self, code: str, *, idempotency_key: str
    ) -> Optional[Reservation]:
        return None

    def record(
        self,
        code: str,
        *,
        customer: Optional[str] = None,
        expected: UsageCounts,
        idempotency_key: Optional[str] = None,
    ) -> Optional[Reservation]:
        self.writes += 1
        return None


def test_capture_reports_contention_rather_than_a_refusal():
    promo = PromoCode("BUSY", TEN)
    store = ContendedStore()
    cart = quote(promo, eur("80.00"), now=START)

    with pytest.raises(RedemptionConflict) as conflict:
        capture(promo, store, cart, now=START, attempts=2)

    assert conflict.value.code == "BUSY"
    assert conflict.value.attempts == 2
    assert store.writes == 2


def test_capture_gives_contention_three_attempts_by_default():
    promo = PromoCode("BUSY", TEN)
    store = ContendedStore()
    cart = quote(promo, eur("80.00"), now=START)

    with pytest.raises(RedemptionConflict) as conflict:
        capture(promo, store, cart, now=START)

    assert conflict.value.attempts == 3
    assert store.writes == 3
    assert not isinstance(conflict.value, PromoCodeRejected)


def test_contention_is_not_reached_when_the_terms_changed():
    quoted_at_ten = PromoCode("BUSY", PercentageDiscount(Decimal("10")))
    store = ContendedStore()
    cart = quote(quoted_at_ten, eur("80.00"), now=START)

    edited = PromoCode("BUSY", PercentageDiscount(Decimal("5")))

    with pytest.raises(CaptureRejected) as refused:
        capture(edited, store, cart, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.writes == 0


def test_capture_rejects_a_quote_for_another_code():
    promo = PromoCode("SAVE10", PercentageDiscount(Decimal("10")))
    other = PromoCode("SAVE20", PercentageDiscount(Decimal("20")))
    store = InMemoryRedemptionStore()
    cart = quote(other, eur("80.00"), now=START)

    with pytest.raises(ValueError):
        capture(promo, store, cart, now=START)


def test_capture_rejects_something_that_is_not_a_quote():
    promo = PromoCode("SAVE10", PercentageDiscount(Decimal("10")))
    store = InMemoryRedemptionStore()

    with pytest.raises(TypeError):
        capture(promo, store, eur("80.00"), now=START)


@pytest.mark.parametrize(
    "call,error",
    [
        (
            lambda promo, store, cart: capture("SAVE10", store, cart, now=START),
            TypeError,
        ),
        (lambda promo, store, cart: capture(promo, store, None, now=START), TypeError),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, total=Decimal("80.00"), now=START
            ),
            TypeError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now=START, attempts=0
            ),
            ValueError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now=START, attempts=True
            ),
            TypeError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now=START, idempotency_key="  "
            ),
            ValueError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now=START, idempotency_key=7
            ),
            TypeError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now=datetime(2026, 1, 1)
            ),
            ValueError,
        ),
        (
            lambda promo, store, cart: capture(
                promo, store, cart, now="2026-01-01"
            ),
            TypeError,
        ),
    ],
    ids=[
        "a code that is not a PromoCode",
        "a quote that is missing",
        "a total that is not Money",
        "zero attempts",
        "a boolean number of attempts",
        "a blank idempotency key",
        "an idempotency key that is not a string",
        "a naive moment",
        "a moment that is not a datetime",
    ],
)
def test_capture_validates_its_arguments(call, error):
    promo = PromoCode("SAVE10", TEN)
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), now=START)

    with pytest.raises(error):
        call(promo, store, cart)

    assert store.usage_for("SAVE10") == UsageCounts(0, 0)


def test_a_quote_survives_a_round_trip_through_storage():
    promo = PromoCode(
        "SAVE10", PercentageDiscount(Decimal("10")), limits=UsageLimits(total=5)
    )
    store = InMemoryRedemptionStore()
    cart = quote(promo, eur("80.00"), customer="alice", now=START)

    restored = Quote(
        code=cart.code,
        customer=cart.customer,
        total=cart.total,
        discount=cart.discount,
        payable=cart.payable,
        quoted_at=cart.quoted_at,
        expires_at=cart.expires_at,
    )

    receipt = capture(promo, store, restored, now=START + timedelta(minutes=5))

    assert receipt.customer == "alice"
    assert receipt.total == cart.payable


def test_a_quoted_amount_restored_with_another_exponent_still_matches():
    promo = PromoCode("SAVE10", TEN)
    store = InMemoryRedemptionStore()

    restored = Quote(
        code="SAVE10",
        customer=None,
        total=Money(Decimal("80.0"), "EUR"),
        discount=Money(Decimal("8.0"), "EUR"),
        payable=Money(Decimal("72.0"), "EUR"),
        quoted_at=START,
    )

    receipt = capture(promo, store, restored, now=START)

    assert receipt.discount == eur("8.00")
    assert receipt.total == eur("72.00")


def test_a_quoted_amount_restored_in_another_currency_is_refused():
    promo = PromoCode("SAVE10", TEN)
    store = InMemoryRedemptionStore()

    restored = Quote(
        code="SAVE10",
        customer=None,
        total=Money(Decimal("80.00"), "USD"),
        discount=eur("8.00"),
        payable=Money(Decimal("72.00"), "USD"),
        quoted_at=START,
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, restored, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert store.usage_for("SAVE10") == UsageCounts(0, 0)


def test_a_quoted_discount_nobody_computed_is_refused():
    promo = PromoCode("SAVE10", TEN)
    store = InMemoryRedemptionStore()

    tampered = Quote(
        code="SAVE10",
        customer=None,
        total=eur("80.00"),
        discount=eur("40.00"),
        payable=eur("40.00"),
        quoted_at=START,
    )

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, tampered, now=START)

    assert refused.value.rejection is Rejection.TERMS_CHANGED
    assert refused.value.quote is tampered
    assert store.usage_for("SAVE10") == UsageCounts(0, 0)


def test_the_window_of_the_code_decides_capture_not_the_stored_expiry():
    promo = PromoCode(
        "FLASH",
        PercentageDiscount(Decimal("20")),
        window=ValidityWindow(START, START + HOUR),
    )
    store = InMemoryRedemptionStore()

    stale = Quote(
        code="FLASH",
        customer=None,
        total=eur("50.00"),
        discount=eur("10.00"),
        payable=eur("40.00"),
        quoted_at=START,
        expires_at=START + timedelta(days=30),
    )
    assert stale.is_expired(START + timedelta(hours=2)) is False

    with pytest.raises(CaptureRejected) as refused:
        capture(promo, store, stale, now=START + timedelta(hours=2))

    assert refused.value.rejection is Rejection.EXPIRED
    assert store.usage_for("FLASH") == UsageCounts(0, 0)


def test_a_hand_built_quote_must_carry_the_normalized_code():
    promo = PromoCode("SAVE10", TEN)
    store = InMemoryRedemptionStore()

    restored = Quote(
        code="save10",
        customer=None,
        total=eur("80.00"),
        discount=eur("8.00"),
        payable=eur("72.00"),
        quoted_at=START,
    )

    with pytest.raises(ValueError):
        capture(promo, store, restored, now=START)

    assert store.usage_for("SAVE10") == UsageCounts(0, 0)
