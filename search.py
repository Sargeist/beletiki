"""Опрос всех источников сразу, склейка и дедупликация результатов."""
from __future__ import annotations

import asyncio
import logging
from datetime import date

from sources import Offer, Provider, SearchQuery

log = logging.getLogger(__name__)


async def gather_offers(providers: list[Provider], query: SearchQuery) -> list[Offer]:
    """Спрашивает все источники параллельно; упавший источник не мешает остальным."""
    tasks = [p.search(query) for p in providers if p.enabled]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    offers: list[Offer] = []
    for provider, item in zip([p for p in providers if p.enabled], results):
        if isinstance(item, Exception):
            log.warning("%s упал: %s", provider.name, item)
            continue
        offers.extend(item)
    return dedupe(offers)


async def gather_calendar(providers: list[Provider], query: SearchQuery) -> dict[date, float]:
    """Минимальная цена по дням — объединяя все источники."""
    tasks = [p.calendar(query) for p in providers if p.enabled]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    merged: dict[date, float] = {}
    for item in results:
        if isinstance(item, Exception) or not item:
            continue
        for day, price in item.items():
            current = merged.get(day)
            if current is None or price < current:
                merged[day] = price
    return merged


def dedupe(offers: list[Offer]) -> list[Offer]:
    """Один и тот же рейс из разных источников — оставляем самый дешёвый."""
    best: dict[str, Offer] = {}
    for offer in offers:
        current = best.get(offer.key)
        if current is None or offer.price < current.price:
            best[offer.key] = offer
    return sorted(best.values(), key=lambda o: o.price)


def cheapest(offers: list[Offer]) -> Offer | None:
    return min(offers, key=lambda o: o.price) if offers else None


def cheapest_per_destination(offers: list[Offer], limit: int = 12) -> list[Offer]:
    """По одному лучшему предложению на город — для таблицы по стране."""
    best: dict[str, Offer] = {}
    for offer in offers:
        current = best.get(offer.destination)
        if current is None or offer.price < current.price:
            best[offer.destination] = offer
    return sorted(best.values(), key=lambda o: o.price)[:limit]
