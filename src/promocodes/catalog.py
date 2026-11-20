"""Choosing between the codes a basket could use.

A buyer often qualifies for more than one live campaign -- a welcome code, a
win-back code, a flat shipping discount -- and exactly one of them ends up on
the order. :func:`rank_codes` prices a catalog against the same basket and
orders it by what the buyer saves, so a checkout can offer the best code
instead of whichever one happens to come first out of the database.

Refused codes are part of the answer rather than filtered out of it: an offer
keeps the :class:`~promocodes.Rejection` that stopped it, which is what a
checkout needs to say why the code the buyer typed is not the one applied.
Nothing is spent here -- the counters only move in
:func:`~promocodes.redeem` and :func:`~promocodes.capture`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from .codes import PromoCode, Rejection
from .money import Money
from .validity import UsageCounts, normalize_customer

__all__ = ["Offer", "best_code", "rank_codes"]

_NO_USAGE = UsageCounts()


@dataclass(frozen=True, slots=True)
class Offer:
    """What one code is worth on a basket, or the reason it is worth nothing.

    A refused offer carries a zero discount and the untouched total, so a
    whole catalog can be rendered without branching on ``rejection``.
    """

    code: str
    total: Money
    discount: Money
    payable: Money
    rejection: Optional[Rejection] = None

    @property
    def is_usable(self) -> bool:
        return self.rejection is None


def rank_codes(
    codes: Iterable[PromoCode],
    total: Money,
    *,
    customer: Optional[str] = None,
    usage: Optional[Mapping[str, UsageCounts]] = None,
    now: Optional[datetime] = None,
) -> tuple[Offer, ...]:
    """Price every code in ``codes`` against ``total``, best offer first.

    Usable offers come first, ordered by the discount the basket actually
    allows -- caps and the clamp to the total included -- and codes worth the
    same keep the order they were given in. Refused ones follow, each with the
    rule that stopped it. ``usage`` holds the counters per code and defaults to
    none recorded.
    """
    if isinstance(codes, PromoCode):
        raise TypeError("codes must be an iterable of PromoCode, not a single code")
    if not isinstance(total, Money):
        raise TypeError(f"total must be Money, got {type(total).__name__}")
    counts = _usage_by_code(usage)
    if customer is not None:
        customer = normalize_customer(customer)
    moment = datetime.now(timezone.utc) if now is None else now

    offers: list[Offer] = []
    seen: set[str] = set()
    for promo in codes:
        if not isinstance(promo, PromoCode):
            raise TypeError(f"codes must hold PromoCode, got {type(promo).__name__}")
        if promo.code in seen:
            raise ValueError(f"the same code appears twice: {promo.code}")
        seen.add(promo.code)
        rejection = promo.check(
            customer=customer,
            usage=counts.get(promo.code, _NO_USAGE),
            total=total,
            now=moment,
        )
        if rejection is not None:
            offers.append(
                Offer(promo.code, total, Money.zero(total.currency), total, rejection)
            )
            continue
        discount = promo.discount.compute(total)
        offers.append(Offer(promo.code, total, discount, total - discount))

    offers.sort(key=lambda offer: (offer.rejection is not None, -offer.discount.amount))
    return tuple(offers)


def best_code(
    codes: Iterable[PromoCode],
    total: Money,
    *,
    customer: Optional[str] = None,
    usage: Optional[Mapping[str, UsageCounts]] = None,
    now: Optional[datetime] = None,
) -> Optional[Offer]:
    """Return the most valuable offer no rule refuses, or ``None`` if there is none."""
    for offer in rank_codes(
        codes, total, customer=customer, usage=usage, now=now
    ):
        if offer.is_usable:
            return offer
    return None


def _usage_by_code(
    usage: Optional[Mapping[str, UsageCounts]],
) -> dict[str, UsageCounts]:
    if usage is None:
        return {}
    if not isinstance(usage, Mapping):
        raise TypeError(
            "usage must be a mapping of code to UsageCounts, got "
            f"{type(usage).__name__}"
        )
    counts: dict[str, UsageCounts] = {}
    for code, recorded in usage.items():
        if not isinstance(code, str):
            raise TypeError(
                f"usage keys must be code strings, got {type(code).__name__}"
            )
        if not isinstance(recorded, UsageCounts):
            raise TypeError(
                f"usage values must be UsageCounts, got {type(recorded).__name__}"
            )
        counts[code.strip().upper()] = recorded
    return counts
