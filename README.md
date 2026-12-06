# beletiki

**A multi-source flight price scraper and monitor. It searches a whole country at once, tracks fares around the clock, forecasts where prices are heading, and alerts you in Telegram when a fare drops.**

You tell it *where* (a city or an entire country) and *when* (a day, a date window, a month, or "next 60 days"). beletiki then polls several fare sources in parallel on a schedule, merges and de-duplicates the results, keeps a full price history, and sends a message the moment the price falls.

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![Telegram](https://img.shields.io/badge/interface-Telegram-26A5E4?logo=telegram&logoColor=white)
![Deploy](https://img.shields.io/badge/deploy-Fly.io-8B5CF6)
![Tests](https://img.shields.io/badge/self--tests-95%20passing-2EA44F)

<p align="center">
  <img src="docs/table.png" width="820" alt="Price table: Bratislava to every city in Spain">
</p>

> The bot's interface and charts are in Russian. City and country names are understood in Russian (any grammatical case), English and as IATA codes.

---

## Contents

- [Why beletiki](#why-beletiki)
- [Features](#features)
- [What you get](#what-you-get)
- [How the forecast works](#how-the-forecast-works)
- [Architecture](#architecture)
- [Data sources](#data-sources)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Testing](#testing)
- [Adding a new source](#adding-a-new-source)
- [Resource usage](#resource-usage)

---

## Why beletiki

Fare sites answer *"what does this flight cost right now?"*. They don't answer the questions that actually save money:

- *Where in Spain can I fly cheapest in October?* Sites ask for a single destination; beletiki searches **every city of a country** in one go.
- *Is today's price good, or will it drop?* Sites show a snapshot; beletiki keeps **its own price history** and builds a forecast with an honest confidence level.
- *Tell me when it gets cheaper.* Instead of refreshing tabs, you get a **Telegram alert** when a tracked fare falls by 5 % or more.

## Features

| | |
|---|---|
| 🌍 **Country-wide search** | "Spain" expands to every city in the country that has flights from your airport (up to a configurable limit), not one route. |
| 🔀 **Multiple sources at once** | Ryanair Fare Finder (no key needed) and Aviasales, an aggregator of 100+ agencies and airlines. Sources are queried in parallel. |
| 🧹 **De-duplication** | The same flight found by several sources collapses into one offer with the lowest price. |
| ⏱ **24/7 monitoring** | Every tracker is re-checked on a schedule, every 30 minutes by default (minimum 10). |
| 🔔 **Price-drop alerts** | A message as soon as the price falls by a set percentage (5 % by default). |
| 📊 **Price table** | All found options as an image: route, departure, flight, stops and price bars. Cheapest ones are starred. |
| 🗓 **Price calendar** | Price for every day of the month; lighter is cheaper, the minimum is outlined. |
| 📈 **Forecast** | Price history, a forecast corridor and a verdict: *buy now* or *wait*. |
| ↔️ **One-way and return** | Separate windows for departure and return dates. |
| 🗣 **Natural input** | Countries and cities in any grammatical case (`Испания`, `в Испанию`, `Барселона`, `BCN`), dates as `15.10`, `10.10-25.10`, `октябрь` / `october` or `+60`. |
| 👤 **Per-user settings** | Home airport and currency per user; up to 20 active trackers each; optional allow-list of Telegram users. |
| 🧪 **Tested offline** | 95 self-checks, including the whole network layer against a fake transport. |

## What you get

Each tracker is a card in Telegram with buttons: **🔄 Check**, **📊 Table**, **🗓 Calendar**, **📈 Forecast**, **⏸ Pause**, **🗑 Delete**.

**Table** — every destination and date found, sorted by price (real run: Bratislava → all of Spain):

<img src="docs/table.png" width="820" alt="Price table">

**Calendar** — the cheapest fare for each day, across months (example data):

<img src="docs/calendar.png" width="820" alt="Price calendar">

**Forecast** — observed prices, the expected path and its confidence corridor, with a verdict (example data):

<img src="docs/forecast.png" width="820" alt="Price history and forecast">

### Bot commands

| Command | What it does |
|---|---|
| `/new` | Create a tracker: departure airport → destination → dates |
| `/list` | All trackers as cards with buttons |
| `/check` | Re-check every tracker right now |
| `/settings` | Home airport and currency |
| `/help` | Input formats and tips |
| `/cancel` | Leave the creation dialog |

## How the forecast works

The forecast blends two models by weight:

1. **Observations.** From the tracker's own price history, a robust trend is estimated with the **Theil–Sen estimator** (median of pairwise slopes, resistant to outliers) and the spread of residuals with **MAD**. The trend is not extended linearly: the slope is capped at a plausible rate (no more than 2 % drop per day) and decays exponentially, fading out over about a week.
2. **Prior curve.** The well-known shape of airfare pricing: fares usually fall until roughly 4–8 weeks before departure and climb sharply in the last two weeks.

With few data points the prior dominates; the longer the history, the more weight the observations get. The bot prints the reliability of the estimate under every chart and never claims more certainty than the data supports. It also points out the cheapest weekdays from the calendar.

## Architecture

```
            ┌──────────────┐   schedule (every N min)   ┌──────────────┐
 Telegram ◄─┤    bot.py    ├───────────────────────────►│  search.py   │
   user     │ dialogs, UI, │                            │ parallel     │
            │ job queue    │◄───────── offers ──────────┤ fetch, dedupe│
            └──────┬───────┘                            └──────┬───────┘
                   │                                           │
        ┌──────────┼───────────┐                 ┌─────────────┼─────────────┐
        ▼          ▼           ▼                 ▼                           ▼
   storage.py  forecast.py  charts.py    source_ryanair.py          source_aviasales.py
   SQLite:     Theil–Sen +  table,       Fare Finder API            Travelpayouts Data API
   trackers,   prior curve  calendar,    (country search,           (100+ agencies,
   history,                 forecast     price per day)              48 h cache)
   snapshots                PNGs
```

| File | Responsibility |
|---|---|
| `bot.py` | Telegram commands, creation dialog, inline buttons, scheduled checks |
| `sources.py` | Common `Provider` interface, `Offer` / `SearchQuery` models, provider registry, HTTP client |
| `source_ryanair.py` | Ryanair Fare Finder: country-wide search and cheapest price per day |
| `source_aviasales.py` | Aviasales / Travelpayouts Data API |
| `search.py` | Parallel polling of sources, de-duplication, cheapest-per-destination |
| `storage.py` | SQLite: trackers, price history, result snapshots, user settings |
| `forecast.py` | Forecast model and buy/wait verdict |
| `charts.py` | Table, calendar and history/forecast images (matplotlib) |
| `geo.py` | Countries and cities in any grammatical case, IATA lookup |
| `dates.py` | Date parsing from free text |
| `probe.py` | CLI to hit the live sources and render charts without Telegram |
| `selftest.py`, `selftest_net.py` | Offline test suites |

## Data sources

| Source | Key | Strengths |
|---|---|---|
| **Ryanair Fare Finder** | none | Searches a whole country (`arrivalCountryCode`) and returns the cheapest price for every day of a month |
| **Aviasales / Travelpayouts** | free token | Cache of prices that real users found in the last 48 h at 100+ agencies and airlines (Kiwi, Trip.com, Lufthansa, Wizz Air, Turkish and others) |

A source that fails or times out returns an empty list instead of breaking the run. Without an Aviasales token the bot simply works with Ryanair alone.

## Quick start

Requirements: Python 3.11+ and a bot token from [@BotFather](https://t.me/BotFather).

```bash
git clone https://github.com/Sargeist/beletiki.git
cd beletiki
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env        # put BOT_TOKEN (and AVIASALES_TOKEN) here
```

Check the code, then the live sources, then start the bot:

```bash
python selftest.py && python selftest_net.py   # offline, ~seconds
python probe.py BTS Spain +30                  # live search, renders charts to probe_out/
python bot.py
```

More `probe.py` examples:

```bash
python probe.py BTS Barcelona 10.10-25.10      # with a per-day calendar
python probe.py VIE Italy october --back +7   # return trip
python probe.py BTS BCN +30 --json             # raw offers for debugging
```

A step-by-step Windows guide is in [`LOCAL.md`](LOCAL.md) (Russian).

## Configuration

All settings come from environment variables or a local `.env` (see [`.env.example`](.env.example)). Only `BOT_TOKEN` is required.

| Variable | Default | Meaning |
|---|---|---|
| `BOT_TOKEN` | — | Telegram bot token (**required**) |
| `AVIASALES_TOKEN` | — | Free Travelpayouts token; enables the Aviasales source |
| `DATA_DIR` | `./data` | Where the SQLite database lives; use a persistent volume in the cloud |
| `DEFAULT_ORIGIN` | `BTS` | Default departure airport |
| `DEFAULT_CURRENCY` | `EUR` | Default currency |
| `CHECK_INTERVAL_MIN` | `30` | How often trackers are re-checked, minutes (min 10) |
| `ALERT_DROP_PCT` | `5` | Price drop that triggers an alert, % |
| `MAX_COUNTRY_CITIES` | `12` | Cities polled for a country-wide search |
| `MAX_TRACKERS_PER_USER` | `20` | Active trackers per user |
| `ALLOWED_USERS` | — | Comma-separated Telegram user IDs; empty = open to everyone |
| `TZ` | — | Time zone for messages |
| `AVIASALES_MARKER` | — | Travelpayouts affiliate marker for booking links |

Never commit real tokens: `.env` is already in `.gitignore`.

## Deployment

The bot runs on [Fly.io](https://fly.io) with a persistent volume for the price history. Full guide, doable from a phone: [`DEPLOY.md`](DEPLOY.md) (Russian). Short version with `flyctl` installed:

```bash
sed -i 's/^app = .*/app = "your-unique-name"/' fly.toml
fly apps create your-unique-name --org personal
fly volumes create beletiki_data -a your-unique-name -r fra -s 1 -y
fly secrets set -a your-unique-name BOT_TOKEN='...' AVIASALES_TOKEN='...'
fly deploy --remote-only --ha=false -a your-unique-name
```

- `--ha=false` is required: there is one volume, and a second instance would steal Telegram long polling from the first.
- Keep `DATA_DIR=/data` on the volume (already set in `fly.toml`), otherwise the price history, and with it the forecast, resets on every deploy.
- `github-workflow-fly.yml` is a ready GitHub Action for auto-deploy: copy it to `.github/workflows/fly.yml`.
- The `Dockerfile` bakes the matplotlib font cache at build time, so the first chart renders fast.

## Testing

```bash
python selftest.py       # 65 checks: dates, geo, de-duplication, forecast, storage, charts
python selftest_net.py   # 30 checks: both sources against a fake HTTP transport
```

No network is needed: every source is exercised against recorded-shape responses.

## Adding a new source

```python
# source_wizzair.py
from sources import Offer, Provider, SearchQuery

class WizzairProvider(Provider):
    name = "Wizz Air"

    def __init__(self, client):
        self.client = client

    async def search(self, query: SearchQuery) -> list[Offer]:
        ...   # on any error return [], never raise
```

Register it in `build_providers()` in `sources.py`. De-duplication, history, charts and alerts pick it up automatically.

## Resource usage

Measured on this code: ~123 MB at rest, ~169 MB peak while rendering charts, no leaks over 10 render cycles. On Fly.io that fits `shared-cpu-1x` / 512 MB, about **$3.35/month** including the volume.
