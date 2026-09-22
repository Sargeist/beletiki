"""Прогноз цены: когда она, вероятно, упадёт, и стоит ли ждать.

Модель честно склеена из двух частей:

1. НАБЛЮДЕНИЯ. По собственной истории цен считается устойчивый тренд
   (оценка Тейла–Сена: медиана попарных наклонов — не боится выбросов),
   и разброс остатков по MAD — из него строится доверительный коридор.

2. АПРИОРНОЕ ЗНАНИЕ. Известная форма кривой: билет дешевеет примерно до
   4–8 недель до вылета и резко дорожает в последние две недели.

Пока истории мало, вес у второй части; чем больше накоплено точек и чем
длиннее период наблюдения, тем сильнее говорят собственные данные.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

# Границы правдоподобия экстраполяции.
TREND_TAU = 7.0          # за сколько дней наблюдаемый тренд «выдыхается»
MAX_DAILY_DROP = 0.020   # не больше 2% падения в день
MAX_DAILY_RISE = 0.030   # не больше 3% роста в день
FLOOR_VS_CURRENT = 0.72  # прогноз не опускаем ниже 72% текущей цены
FLOOR_VS_MIN = 0.85      # и ниже 85% исторического минимума
CEIL_VS_CURRENT = 2.20

# Множитель "типичной" цены в зависимости от того, сколько дней до вылета.
# Нормирован на 1.0 в районе минимума (45 дней).
_LEAD_CURVE: list[tuple[int, float]] = [
    (0, 1.75),
    (3, 1.52),
    (7, 1.32),
    (14, 1.14),
    (21, 1.04),
    (30, 0.99),
    (45, 0.97),
    (60, 0.99),
    (90, 1.03),
    (150, 1.07),
    (365, 1.10),
]

VERDICT_BUY = "buy"
VERDICT_WAIT = "wait"
VERDICT_WATCH = "watch"


def lead_factor(days_to_departure: float) -> float:
    """Интерполяция кривой 'цена против дней до вылета'."""
    d = max(0.0, float(days_to_departure))
    prev_d, prev_v = _LEAD_CURVE[0]
    for cur_d, cur_v in _LEAD_CURVE:
        if d <= cur_d:
            if cur_d == prev_d:
                return cur_v
            share = (d - prev_d) / (cur_d - prev_d)
            return prev_v + share * (cur_v - prev_v)
        prev_d, prev_v = cur_d, cur_v
    return _LEAD_CURVE[-1][1]


def theil_sen_slope(xs: list[float], ys: list[float], max_pairs: int = 20000) -> float:
    """Медиана попарных наклонов — устойчивая оценка тренда."""
    n = len(xs)
    if n < 2:
        return 0.0
    slopes: list[float] = []
    step = 1
    if n * (n - 1) // 2 > max_pairs:
        step = max(1, int((n * n / (2 * max_pairs)) ** 0.5))
    for i in range(0, n - 1, step):
        for j in range(i + 1, n, step):
            dx = xs[j] - xs[i]
            if dx > 1e-9:
                slopes.append((ys[j] - ys[i]) / dx)
    return statistics.median(slopes) if slopes else 0.0


def _mad_sigma(values: list[float]) -> float:
    """Разброс через медианное абсолютное отклонение (устойчив к выбросам)."""
    if len(values) < 2:
        return 0.0
    med = statistics.median(values)
    mad = statistics.median([abs(v - med) for v in values])
    return 1.4826 * mad


@dataclass(slots=True)
class Forecast:
    dates: list[date] = field(default_factory=list)
    central: list[float] = field(default_factory=list)
    lower: list[float] = field(default_factory=list)
    upper: list[float] = field(default_factory=list)

    current: float = 0.0
    observed_min: float = 0.0
    observed_max: float = 0.0
    percentile: float = 50.0       # где текущая цена среди наблюдённых, %
    slope_per_day: float = 0.0     # тренд по собственным данным
    confidence: float = 0.0        # 0..1, насколько данных хватает
    points: int = 0
    span_hours: float = 0.0

    days_to_departure: int = 0
    verdict: str = VERDICT_WATCH
    headline: str = ""
    detail: str = ""
    best_window: tuple[date, date] | None = None
    expected_min: float | None = None

    @property
    def has_forecast(self) -> bool:
        return len(self.dates) >= 2


def _percentile_of(value: float, values: list[float]) -> float:
    if not values:
        return 50.0
    below = sum(1 for v in values if v < value)
    equal = sum(1 for v in values if abs(v - value) < 1e-9)
    return 100.0 * (below + 0.5 * equal) / len(values)


def build(
    history: list[tuple[datetime, float]],
    departure: date,
    horizon_days: int = 21,
    now: datetime | None = None,
) -> Forecast:
    """Строит прогноз по истории цен для конкретного трекера."""
    now = now or datetime.utcnow()
    today = now.date()
    days_left = max(0, (departure - today).days)

    fc = Forecast(days_to_departure=days_left)
    if not history:
        fc.headline = "Пока нет истории"
        fc.detail = (
            "Нужно хотя бы несколько проверок подряд. "
            "Прогноз появится в течение суток наблюдения."
        )
        return fc

    prices = [p for _, p in history]
    fc.points = len(history)
    fc.current = prices[-1]
    fc.observed_min = min(prices)
    fc.observed_max = max(prices)
    fc.percentile = _percentile_of(fc.current, prices)

    t0 = history[0][0]
    xs = [(ts - t0).total_seconds() / 86400.0 for ts, _ in history]
    fc.span_hours = xs[-1] * 24.0

    # --- тренд по наблюдениям
    slope = theil_sen_slope(xs, prices)
    fc.slope_per_day = slope

    intercept = statistics.median([p - slope * x for x, p in zip(xs, prices)])
    residuals = [p - (intercept + slope * x) for x, p in zip(xs, prices)]
    sigma = _mad_sigma(residuals)
    if sigma <= 0:
        sigma = max(1.0, 0.04 * fc.current)

    # --- насколько доверяем собственным данным
    by_points = min(1.0, fc.points / 40.0)
    by_span = min(1.0, fc.span_hours / 72.0)
    w_obs = by_points * by_span
    fc.confidence = round(w_obs, 3)

    # --- построение коридора
    horizon = min(horizon_days, max(1, days_left))
    base_lead = lead_factor(days_left)

    # Тренд нельзя продлевать линейно: наблюдаемый наклон ограничиваем
    # правдоподобным (билеты редко двигаются быстрее ~2% в день) и гасим
    # экспоненциально — через TREND_TAU дней он почти исчерпан.
    slope_eff = max(-MAX_DAILY_DROP * fc.current,
                    min(MAX_DAILY_RISE * fc.current, slope))

    floor = max(FLOOR_VS_CURRENT * fc.current, FLOOR_VS_MIN * fc.observed_min)
    ceiling = CEIL_VS_CURRENT * fc.current

    for step in range(0, horizon + 1):
        day = today + timedelta(days=step)
        left_then = max(0, days_left - step)

        damped = slope_eff * TREND_TAU * (1.0 - math.exp(-step / TREND_TAU))
        observed_path = fc.current + damped
        prior_path = fc.current * (lead_factor(left_then) / base_lead if base_lead else 1.0)
        central = w_obs * observed_path + (1.0 - w_obs) * prior_path
        central = min(max(central, floor), ceiling)

        band = sigma * (1.0 + (step / 7.0) ** 0.5)
        band = max(band, 0.02 * fc.current * (1 + step / 10.0))
        band = min(band, 0.45 * fc.current)

        fc.dates.append(day)
        fc.central.append(round(central, 2))
        fc.lower.append(round(max(0.0, central - band), 2))
        fc.upper.append(round(central + band, 2))

    # --- где ожидается дно
    if fc.central:
        idx = min(range(len(fc.central)), key=lambda i: fc.central[i])
        fc.expected_min = fc.central[idx]
        lo = max(0, idx - 2)
        hi = min(len(fc.dates) - 1, idx + 2)
        fc.best_window = (fc.dates[lo], fc.dates[hi])

    _make_verdict(fc)
    return fc


def _make_verdict(fc: Forecast) -> None:
    cur = fc.current
    exp = fc.expected_min if fc.expected_min is not None else cur
    gain = (cur - exp) / cur * 100.0 if cur else 0.0
    near_min = cur <= fc.observed_min * 1.03
    rising = fc.slope_per_day > 0.01 * cur

    if fc.days_to_departure <= 10:
        fc.verdict = VERDICT_BUY
        fc.headline = "Брать сейчас"
        fc.detail = (
            f"До вылета {fc.days_to_departure} дн. В последние полторы недели "
            "цена почти всегда идёт вверх — ждать уже невыгодно."
        )
        return

    if gain >= 6.0 and fc.days_to_departure > 14:
        fc.verdict = VERDICT_WAIT
        window = ""
        if fc.best_window:
            a, b = fc.best_window
            window = f" Ориентир — {a:%d.%m}–{b:%d.%m}."
        fc.headline = f"Можно подождать, ожидаемый минимум ≈ {exp:.0f}"
        fc.detail = (
            f"Модель ждёт снижения примерно на {gain:.0f}% от текущей цены.{window} "
            f"Надёжность оценки: {_confidence_word(fc.confidence)}."
        )
        return

    if near_min and not rising:
        fc.verdict = VERDICT_BUY
        fc.headline = "Хорошая цена — это минимум за всё наблюдение"
        fc.detail = (
            f"Текущая цена в нижних {fc.percentile:.0f}% из того, что видел бот, "
            "и снижения модель не ждёт."
        )
        return

    if rising:
        fc.verdict = VERDICT_BUY
        fc.headline = "Цена растёт — лучше не тянуть"
        fc.detail = (
            f"Тренд: +{fc.slope_per_day:.1f} в день. "
            f"Надёжность оценки: {_confidence_word(fc.confidence)}."
        )
        return

    fc.verdict = VERDICT_WATCH
    fc.headline = "Держим под наблюдением"
    fc.detail = (
        f"Заметного движения нет. Текущая цена — {fc.percentile:.0f}-й процентиль "
        f"наблюдений (мин. {fc.observed_min:.0f}, макс. {fc.observed_max:.0f})."
    )


def _confidence_word(conf: float) -> str:
    if conf >= 0.7:
        return "высокая"
    if conf >= 0.35:
        return "средняя"
    if conf > 0.05:
        return "низкая, данных пока мало"
    return "предварительная, работает по типовой кривой цен"


def weekday_insight(calendar: dict[date, float]) -> str:
    """Какие дни недели вылета дешевле по фактическому календарю цен."""
    if len(calendar) < 7:
        return ""
    names = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    buckets: dict[int, list[float]] = {}
    for day, price in calendar.items():
        buckets.setdefault(day.weekday(), []).append(price)

    medians = {wd: statistics.median(v) for wd, v in buckets.items() if v}
    if len(medians) < 3:
        return ""

    best = sorted(medians.items(), key=lambda kv: kv[1])[:2]
    worst = max(medians.items(), key=lambda kv: kv[1])
    cheap = ", ".join(names[wd] for wd, _ in best)
    spread = (worst[1] - best[0][1]) / worst[1] * 100 if worst[1] else 0
    if spread < 5:
        return ""
    return (
        f"Дешевле вылетать в {cheap} — разница с {names[worst[0]]} "
        f"около {spread:.0f}%."
    )
