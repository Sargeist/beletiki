"""Aviasales / Travelpayouts Data API.

Это агрегатор: в его кэше лежат цены, которые реальные люди нашли за
последние 48 часов у 100+ агентств и авиакомпаний (Kiwi, Trip.com,
Kupibilet, Lufthansa, Wizz, Turkish и т.д.). Одним запросом закрывает
всё, что не летает Ryanair.

Токен бесплатный и выдаётся сразу после регистрации:
https://app.travelpayouts.com/profile/api-token
Без токена провайдер просто выключается, бот продолжает работать.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import httpx

import config
import geo
from sources import Offer, Provider, SearchQuery

log = logging.getLogger(__name__)

BASE = "https://api.travelpayouts.com"
SITE = "https://www.aviasales.com"


def _months_between(start: date, end: date, cap: int = 3) -> list[str]:
    months: list[str] = []
    cursor = start.replace(day=1)
    last = end.replace(day=1)
    while cursor <= last and len(months) < cap:
        months.append(cursor.strftime("%Y-%m"))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return months


class AviasalesProvider(Provider):
    name = "Aviasales"

    def __init__(self, client: httpx.AsyncClient, token: str = "") -> None:
        self.client = client
        self.token = token or config.AVIASALES_TOKEN
        self.enabled = bool(self.token)
        self._gate = asyncio.Semaphore(6)

    # ------------------------------------------------------------------
    async def _get(self, path: str, params: dict) -> dict | None:
        params = {**params, "token": self.token, "market": config.AVIASALES_MARKET}
        async with self._gate:
            try:
                resp = await self.client.get(f"{BASE}{path}", params=params)
                if resp.status_code == 429:
                    await asyncio.sleep(5)
                    resp = await self.client.get(f"{BASE}{path}", params=params)
                resp.raise_for_status()
                payload = resp.json()
            except Exception as exc:
                log.warning("Aviasales %s: %s", path, exc)
                return None
        if not payload.get("success", True):
            log.warning("Aviasales %s: %s", path, payload.get("error"))
            return None
        return payload

    def _link(self, raw: str) -> str:
        if not raw:
            return ""
        url = raw if raw.startswith("http") else f"{SITE}{raw}"
        if config.AVIASALES_MARKER:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}marker={config.AVIASALES_MARKER}"
        return url

    # ------------------------------------------------------------------
    async def _destinations(self, query: SearchQuery) -> list[str]:
        """Какие города опрашивать внутри страны назначения."""
        if query.dest_city:
            return [query.dest_city]
        if not query.dest_country:
            return []

        known = [p.code for p in geo.cities_in_country(query.dest_country, limit=40)]

        # Популярные направления из города вылета — что реально летает.
        popular = await self._get("/v1/city-directions", {"origin": query.origin,
                                                          "currency": query.currency})
        if popular:
            live = [
                code
                for code in (popular.get("data") or {})
                if geo.country_of(code) == query.dest_country.upper()
            ]
            # сначала то, что летает, потом остальные известные города
            ordered = live + [c for c in known if c not in live]
        else:
            ordered = known

        return ordered[: config.MAX_COUNTRY_CITIES]

    # ------------------------------------------------------------------
    async def search(self, query: SearchQuery) -> list[Offer]:
        if not self.enabled:
            return []

        destinations = await self._destinations(query)
        if not destinations:
            return []

        depart_months = _months_between(query.depart_from, query.depart_to)
        return_months = (
            _months_between(query.return_from, query.return_to)
            if not query.one_way and query.return_from and query.return_to
            else [None]
        )

        tasks = [
            self._search_one(query, dest, dep_m, ret_m)
            for dest in destinations
            for dep_m in depart_months
            for ret_m in return_months
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        offers: list[Offer] = []
        for item in results:
            if isinstance(item, list):
                offers.extend(item)
        return offers

    async def _search_one(
        self,
        query: SearchQuery,
        destination: str,
        depart_month: str,
        return_month: str | None,
    ) -> list[Offer]:
        params: dict[str, object] = {
            "origin": query.origin,
            "destination": destination,
            "departure_at": depart_month,
            "currency": query.currency.lower(),
            "sorting": "price",
            "direct": "true" if query.direct_only else "false",
            "limit": 1000,
            "page": 1,
            "one_way": "true" if query.one_way else "false",
        }
        if return_month:
            params["return_at"] = return_month

        data = await self._get("/aviasales/v3/prices_for_dates", params)
        if not data:
            return []

        offers: list[Offer] = []
        for item in data.get("data") or []:
            offer = self._parse(item, query)
            if offer:
                offers.append(offer)
        return offers

    # ------------------------------------------------------------------
    def _parse(self, item: dict, query: SearchQuery) -> Offer | None:
        try:
            price = item.get("price")
            depart_raw = item.get("departure_at")
            if price is None or not depart_raw:
                return None

            depart_at = datetime.fromisoformat(depart_raw).replace(tzinfo=None)
            if not (query.depart_from <= depart_at.date() <= query.depart_to):
                return None

            return_at = None
            if item.get("return_at"):
                return_at = datetime.fromisoformat(item["return_at"]).replace(tzinfo=None)
                if query.return_from and query.return_to:
                    if not (query.return_from <= return_at.date() <= query.return_to):
                        return None

            transfers = int(item.get("transfers") or 0)
            if query.max_stops is not None and transfers > query.max_stops:
                return None

            dest = item.get("destination") or query.dest_city or ""
            return Offer(
                source=self.name,
                origin=item.get("origin") or query.origin,
                destination=dest,
                destination_name=geo.city_name(dest),
                depart_at=depart_at,
                return_at=return_at,
                price=float(price),
                currency=(item.get("currency") or query.currency).upper(),
                airline=item.get("airline", ""),
                flight_number=str(item.get("flight_number") or ""),
                transfers=transfers,
                return_transfers=int(item.get("return_transfers") or 0),
                duration_min=item.get("duration"),
                link=self._link(item.get("link", "")),
            )
        except Exception as exc:
            log.debug("Aviasales: не разобрал предложение: %s", exc)
            return None

    # ------------------------------------------------------------------
    async def calendar(self, query: SearchQuery) -> dict[date, float]:
        if not self.enabled or not query.dest_city:
            return {}

        result: dict[date, float] = {}
        for month in _months_between(query.depart_from, query.depart_to):
            data = await self._get(
                "/aviasales/v3/grouped_prices",
                {
                    "origin": query.origin,
                    "destination": query.dest_city,
                    "group_by": "departure_at",
                    "departure_at": month,
                    "currency": query.currency.lower(),
                    "direct": "true" if query.direct_only else "false",
                },
            )
            if not data:
                continue
            for day_raw, item in (data.get("data") or {}).items():
                try:
                    day = date.fromisoformat(day_raw)
                except ValueError:
                    continue
                price = item.get("price")
                if price is None:
                    continue
                if query.depart_from <= day <= query.depart_to:
                    current = result.get(day)
                    if current is None or price < current:
                        result[day] = float(price)
        return result
