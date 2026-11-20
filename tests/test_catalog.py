from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from promocodes import (
    Audience,
    FixedDiscount,
    Money,
    Offer,
    PercentageDiscount,
    PromoCode,
    Rejection,
    UsageCounts,
    UsageLimits,
    ValidityWindow,
    best_code,
    rank_codes,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
ENDS = START + timedelta(hours=1)
DURING = START + timedelta(minutes=30)
AFTER = START + timedelta(hours=2)


def eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


TEN = PercentageDiscount(Decimal("10"))
TWENTY = PercentageDiscount(Decimal("20"))

WELCOME = PromoCode("WELCOME10", TEN)
BIGGER = PromoCode("SAVE20", TWENTY)
SHIPPING = PromoCode("SHIP5", FixedDiscount(eur("5.00")))


def test_codes_are_ranked_by_what_the_buyer_saves():
    ranked = rank_codes([WELCOME, SHIPPING, BIGGER], eur("80.00"), now=DURING)

    assert [offer.code for offer in ranked] == ["SAVE20", "WELCOME10", "SHIP5"]
    assert [offer.discount for offer in ranked] == [
        eur("16.00"),
        eur("8.00"),
        eur("5.00"),
    ]
    assert all(offer.total == eur("80.00") for offer in ranked)
    assert all(offer.payable + offer.discount == offer.total for offer in ranked)
    assert all(offer.is_usable for offer in ranked)


def test_a_tie_keeps_the_order_the_codes_were_given_in():
    first = PromoCode("TENA", TEN)
    second = PromoCode("TENB", PercentageDiscount(Decimal("10")))

    forwards = rank_codes([first, second], eur("80.00"), now=DURING)
    backwards = rank_codes([second, first], eur("80.00"), now=DURING)

    assert [offer.code for offer in forwards] == ["TENA", "TENB"]
    assert [offer.code for offer in backwards] == ["TENB", "TENA"]


def test_refused_codes_come_last_and_keep_their_reason():
    expired = PromoCode("FLASH", TWENTY, window=ValidityWindow(START, ENDS))

    ranked = rank_codes([expired, WELCOME], eur("80.00"), now=AFTER)

    assert [offer.code for offer in ranked] == ["WELCOME10", "FLASH"]
    refused = ranked[-1]
    assert refused.rejection is Rejection.EXPIRED
    assert refused.is_usable is False
    assert refused.discount == Money.zero("EUR")
    assert refused.payable == eur("80.00")


def test_the_ranking_sees_the_discount_the_basket_allows():
    ranked = rank_codes([SHIPPING, BIGGER], eur("5.00"), now=DURING)

    assert [offer.code for offer in ranked] == ["SHIP5", "SAVE20"]
    assert ranked[0].discount == eur("5.00")
    assert ranked[0].payable == Money.zero("EUR")
    assert ranked[1].discount == eur("1.00")


def test_a_capped_percentage_is_ranked_at_what_the_cap_allows():
    capped = PromoCode(
        "BIGPCT", PercentageDiscount(Decimal("50"), up_to=eur("6.00"))
    )

    ranked = rank_codes([capped, WELCOME], eur("80.00"), now=DURING)

    assert [offer.code for offer in ranked] == ["WELCOME10", "BIGPCT"]
    assert ranked[-1].discount == eur("6.00")


def test_best_code_is_the_most_valuable_usable_one():
    offer = best_code([WELCOME, SHIPPING, BIGGER], eur("80.00"), now=DURING)

    assert offer == Offer("SAVE20", eur("80.00"), eur("16.00"), eur("64.00"))
    assert offer.rejection is None


def test_best_code_skips_the_codes_a_rule_refuses():
    assigned = PromoCode("VIP", TWENTY, audience=Audience.assigned_to("alice"))

    offer = best_code([assigned, WELCOME], eur("80.00"), customer="bob", now=DURING)

    assert offer.code == "WELCOME10"
    assert offer.discount == eur("8.00")


def test_there_is_no_best_code_when_every_rule_refuses():
    assigned = PromoCode("VIP", TWENTY, audience=Audience.assigned_to("alice"))

    assert (
        best_code([assigned], eur("80.00"), customer="bob", now=DURING) is None
    )


def test_an_empty_catalog_has_no_offers():
    assert rank_codes([], eur("80.00"), now=DURING) == ()
    assert best_code([], eur("80.00"), now=DURING) is None


def test_a_code_worth_nothing_is_still_a_usable_offer():
    nothing = PromoCode("NULL", PercentageDiscount(Decimal("0")))
    expired = PromoCode("FLASH", TWENTY, window=ValidityWindow(START, ENDS))

    ranked = rank_codes([nothing, expired, SHIPPING], eur("80.00"), now=AFTER)

    assert [offer.code for offer in ranked] == ["SHIP5", "NULL", "FLASH"]
    assert ranked[1].is_usable is True
    assert ranked[1].discount == Money.zero("EUR")
    assert ranked[1].payable == eur("80.00")


def test_the_counters_are_looked_up_per_code():
    once = PromoCode("ONCE", TWENTY, limits=UsageLimits(per_customer=1))
    capped = PromoCode("CAP1", TEN, limits=UsageLimits(total=1))

    ranked = rank_codes(
        [once, capped],
        eur("80.00"),
        customer="alice",
        usage={"once": UsageCounts(4, 1), "CAP1": UsageCounts(0, 0)},
        now=DURING,
    )

    assert [(offer.code, offer.rejection) for offer in ranked] == [
        ("CAP1", None),
        ("ONCE", Rejection.CUSTOMER_LIMIT_REACHED),
    ]


def test_a_code_missing_from_the_counters_has_never_been_redeemed():
    capped = PromoCode("CAP1", TEN, limits=UsageLimits(total=1))

    offer = best_code([capped], eur("80.00"), usage={}, now=DURING)

    assert offer.code == "CAP1"


def test_a_minimum_is_checked_against_the_basket_being_priced():
    big = PromoCode("SPEND30", TWENTY, minimum_total=eur("30.00"))

    ranked = rank_codes([big, SHIPPING], eur("20.00"), now=DURING)

    assert [offer.code for offer in ranked] == ["SHIP5", "SPEND30"]
    assert ranked[-1].rejection is Rejection.BELOW_MINIMUM


def test_a_padded_customer_is_normalized_before_the_rules_run():
    assigned = PromoCode("VIP", TWENTY, audience=Audience.assigned_to("alice"))

    offer = best_code([assigned], eur("80.00"), customer="  alice ", now=DURING)

    assert offer.code == "VIP"


def test_the_same_code_cannot_be_offered_twice():
    with pytest.raises(ValueError):
        rank_codes(
            [WELCOME, PromoCode(" welcome10 ", TWENTY)], eur("80.00"), now=DURING
        )


@pytest.mark.parametrize(
    "call,error",
    [
        (lambda: rank_codes(WELCOME, eur("80.00"), now=DURING), TypeError),
        (lambda: best_code(WELCOME, eur("80.00"), now=DURING), TypeError),
        (lambda: rank_codes(["WELCOME10"], eur("80.00"), now=DURING), TypeError),
        (lambda: rank_codes([WELCOME], Decimal("80.00"), now=DURING), TypeError),
        (
            lambda: rank_codes(
                [WELCOME], eur("80.00"), usage=[UsageCounts()], now=DURING
            ),
            TypeError,
        ),
        (
            lambda: rank_codes(
                [WELCOME], eur("80.00"), usage={"WELCOME10": (0, 0)}, now=DURING
            ),
            TypeError,
        ),
        (
            lambda: rank_codes(
                [WELCOME], eur("80.00"), usage={7: UsageCounts()}, now=DURING
            ),
            TypeError,
        ),
        (
            lambda: rank_codes([WELCOME], eur("80.00"), customer="  ", now=DURING),
            ValueError,
        ),
    ],
    ids=[
        "a single code instead of a catalog",
        "a single code handed to best_code",
        "a catalog of strings",
        "a total that is not Money",
        "counters that are not a mapping",
        "counters that are not UsageCounts",
        "a counter key that is not a code",
        "a blank customer",
    ],
)
def test_ranking_validates_its_arguments(call, error):
    with pytest.raises(error):
        call()


def test_a_minimum_in_another_currency_is_a_programming_error():
    foreign = PromoCode(
        "USDMIN", TEN, minimum_total=Money(Decimal("30.00"), "USD")
    )

    with pytest.raises(ValueError):
        rank_codes([foreign], eur("80.00"), now=DURING)
