"""Картинки для Telegram: таблица цен, календарь цен, история с прогнозом."""
from __future__ import annotations

import calendar as pycalendar
import io
from datetime import date, datetime

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.patches import BoxStyle, FancyBboxPatch  # noqa: E402

import forecast as fc_mod  # noqa: E402
from sources import Offer  # noqa: E402

# --- палитра ---------------------------------------------------------------
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
BASELINE = "#c3c2b7"

BLUE = "#2a78d6"
ORANGE = "#eb6834"
GOOD = "#0ca30c"
CRITICAL = "#d03b3b"

# одноцветная шкала "дёшево -> дорого"
SEQ = LinearSegmentedColormap.from_list(
    "price",
    ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"],
)

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE,
        "savefig.facecolor": SURFACE,
        "text.color": INK,
        "axes.labelcolor": INK_2,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.edgecolor": BASELINE,
        "axes.linewidth": 0.8,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
    }
)

WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_RU = [
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
]


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight", pad_inches=0.28)
    plt.close(fig)
    buf.seek(0)
    return buf.read()


def _rounded_barh(ax, y: float, x0: float, width: float, color: str,
                  thickness_pt: float = 9.0) -> None:
    """Столбик: плоское основание, скруглённый дальний конец.

    Толщина задаётся в пунктах, а не в единицах данных — тогда скругление
    не зависит от масштаба осей и всегда выглядит одинаково.
    """
    if width <= 0:
        return
    ax.plot([x0, x0 + width], [y, y], lw=thickness_pt, solid_capstyle="butt",
            color=color, zorder=2, clip_on=False)
    ax.plot([x0 + width], [y], marker="o", markersize=thickness_pt,
            color=color, markeredgewidth=0, zorder=2, clip_on=False)


def _fmt_money(value: float, currency: str) -> str:
    symbol = {"EUR": "€", "USD": "$", "RUB": "₽", "GBP": "£", "CZK": "Kč", "PLN": "zł"}
    sign = symbol.get(currency.upper(), "")
    text = f"{value:,.0f}".replace(",", " ")
    return f"{text} {sign}".strip() if sign else f"{text} {currency}"


def _stops_label(offer: Offer) -> str:
    total = offer.transfers + offer.return_transfers
    if total == 0:
        return "прямой"
    return f"{total} перес."


# ---------------------------------------------------------------------------
# 1. Таблица цен со столбиками
# ---------------------------------------------------------------------------
def price_table(offers: list[Offer], title: str, currency: str, limit: int = 12) -> bytes:
    rows = sorted(offers, key=lambda o: o.price)[:limit]
    if not rows:
        raise ValueError("нет предложений для таблицы")

    n = len(rows)
    fig_h = 1.15 + 0.42 * n
    fig_w = 11.0
    fig, ax = plt.subplots(figsize=(fig_w, fig_h))

    # колонки в долях ширины
    C_ROUTE, C_NAME, C_WHEN = 0.0, 0.105, 0.235
    C_META, BAR_L, BAR_R, C_PRICE = 0.425, 0.645, 0.885, 1.0

    ax.set_xlim(0, 1)
    ax.set_ylim(n + 0.05, -1.25)
    ax.axis("off")

    ax.text(C_ROUTE, -1.02, "направление", fontsize=9.5, color=MUTED, va="center")
    ax.text(C_WHEN, -1.02, "вылет", fontsize=9.5, color=MUTED, va="center")
    ax.text(C_META, -1.02, "рейс", fontsize=9.5, color=MUTED, va="center")
    ax.text(C_PRICE, -1.02, "цена", fontsize=9.5, color=MUTED, va="center", ha="right")
    ax.plot([0, 1], [-0.72, -0.72], color=BASELINE, lw=1, clip_on=False)

    max_price = max(o.price for o in rows)
    best = rows[0].price

    for i, offer in enumerate(rows):
        is_best = abs(offer.price - best) < 1e-6
        if i:
            ax.plot([0, 1], [i - 0.5, i - 0.5], color=GRID, lw=0.7, clip_on=False)

        route = f"{offer.origin}→{offer.destination}"
        ax.text(C_ROUTE, i, route, fontsize=11, color=INK, va="center", weight="bold")
        ax.text(C_NAME, i, offer.destination_name[:13],
                fontsize=10.5, color=INK_2, va="center")

        when = f"{offer.depart_at:%d.%m} {offer.depart_at:%H:%M}"
        if offer.return_at:
            when += f" → {offer.return_at:%d.%m}"
        ax.text(C_WHEN, i, when, fontsize=10.5, color=INK_2, va="center")

        meta = f"{offer.airline or offer.source} · {_stops_label(offer)}"
        ax.text(C_META, i, meta[:22], fontsize=10, color=MUTED, va="center")

        # столбик в собственной полосе
        width = (offer.price / max_price) * (BAR_R - BAR_L)
        ax.plot([BAR_L, BAR_R], [i, i], color="#f0efec", lw=1.2,
                solid_capstyle="round", zorder=1)
        _rounded_barh(ax, i, BAR_L, width, GOOD if is_best else BLUE)

        label = _fmt_money(offer.price, currency)
        if is_best:
            label = "★ " + label
        ax.text(
            C_PRICE, i, label,
            fontsize=12 if is_best else 11.5,
            color=GOOD if is_best else INK,
            va="center", ha="right",
            weight="bold" if is_best else "normal",
        )

    ax.set_title(title, fontsize=14, color=INK, loc="left", pad=22, weight="bold")
    sources = ", ".join(sorted({o.source for o in rows}))
    ax.text(
        0.5, n - 0.25,
        f"Источники: {sources} · обновлено {datetime.now():%d.%m %H:%M}",
        fontsize=8.5, color=MUTED, ha="center", va="center",
    )
    return _png(fig)


# ---------------------------------------------------------------------------
# 2. Календарь цен
# ---------------------------------------------------------------------------
def price_calendar(prices: dict[date, float], title: str, currency: str) -> bytes:
    if not prices:
        raise ValueError("нет данных для календаря")

    # месяцы, в которых есть хоть сколько-то данных
    per_month: dict[tuple[int, int], int] = {}
    for day in prices:
        per_month[(day.year, day.month)] = per_month.get((day.year, day.month), 0) + 1
    months = [m for m in sorted(per_month) if per_month[m] >= 3][:3]
    if not months:
        months = sorted(per_month)[:1]

    values = [p for d, p in prices.items() if (d.year, d.month) in months]
    lo, hi = min(values), max(values)
    span = max(hi - lo, 1e-6)
    best_day = min(
        (d for d in prices if (d.year, d.month) in months), key=lambda d: prices[d]
    )

    weeks_max = max(
        len(pycalendar.Calendar().monthdatescalendar(y, m)) for y, m in months
    )

    fig_w = 4.6 * len(months)
    fig, axes = plt.subplots(
        1, len(months), figsize=(fig_w, 0.62 * weeks_max + 1.1), squeeze=False
    )

    for ax, (year, month) in zip(axes[0], months):
        ax.set_xlim(-0.5, 6.5)
        ax.set_ylim(weeks_max - 0.5, -1.4)
        ax.axis("off")
        ax.set_title(
            f"{MONTHS_RU[month - 1]} {year}",
            fontsize=12, color=INK, pad=12, weight="bold",
        )

        for col, name in enumerate(WEEKDAYS_RU):
            ax.text(col, -0.75, name, fontsize=9, color=MUTED, ha="center", va="center")

        for week_idx, week in enumerate(pycalendar.Calendar().monthdatescalendar(year, month)):
            for col, day in enumerate(week):
                if day.month != month:
                    continue
                price = prices.get(day)
                if price is None:
                    ax.add_patch(
                        FancyBboxPatch(
                            (col - 0.42, week_idx - 0.38), 0.84, 0.76,
                            boxstyle=BoxStyle("Round", pad=0, rounding_size=0.1),
                            facecolor="#f4f3ef", edgecolor=SURFACE, linewidth=2,
                        )
                    )
                    ax.text(col, week_idx - 0.08, str(day.day), fontsize=9,
                            color="#bdbcb6", ha="center", va="center")
                    continue

                shade = (price - lo) / span
                face = SEQ(0.12 + 0.82 * shade)
                is_best = day == best_day
                ax.add_patch(
                    FancyBboxPatch(
                        (col - 0.42, week_idx - 0.38), 0.84, 0.76,
                        boxstyle=BoxStyle("Round", pad=0, rounding_size=0.1),
                        facecolor=face,
                        edgecolor=GOOD if is_best else SURFACE,
                        linewidth=2.6 if is_best else 2,
                        zorder=3 if is_best else 2,
                    )
                )
                text_color = "#ffffff" if shade > 0.50 else INK
                ax.text(col, week_idx - 0.16, str(day.day), fontsize=8.5,
                        color=text_color, ha="center", va="center", alpha=0.85, zorder=4)
                ax.text(col, week_idx + 0.12, f"{price:,.0f}".replace(",", " "),
                        fontsize=9.5, color=text_color, ha="center", va="center",
                        weight="bold", zorder=4)

    fig.suptitle(title, fontsize=14, color=INK, x=0.02, ha="left", y=1.04, weight="bold")
    fig.text(
        0.02, -0.04,
        f"Светлее — дешевле. Минимум: {best_day:%d.%m} — "
        f"{_fmt_money(prices[best_day], currency)} (обведён зелёным).",
        fontsize=9.5, color=INK_2, ha="left",
    )
    return _png(fig)


# ---------------------------------------------------------------------------
# 3. История цен и прогноз
# ---------------------------------------------------------------------------
def history_forecast(
    history: list[tuple[datetime, float]],
    fc: fc_mod.Forecast,
    title: str,
    currency: str,
) -> bytes:
    if not history:
        raise ValueError("нет истории цен")

    fig, ax = plt.subplots(figsize=(10.5, 5.2))

    hist_x = [ts for ts, _ in history]
    hist_y = [p for _, p in history]

    ax.plot(hist_x, hist_y, color=BLUE, lw=2.0, solid_capstyle="round",
            label="наблюдения", zorder=3)
    if len(hist_x) <= 60:
        ax.plot(hist_x, hist_y, "o", color=BLUE, markersize=4.5,
                markeredgecolor=SURFACE, markeredgewidth=1.2, zorder=4)

    if fc.has_forecast:
        fx = [datetime.combine(d, datetime.min.time()) for d in fc.dates]
        ax.fill_between(fx, fc.lower, fc.upper, color=ORANGE, alpha=0.14,
                        linewidth=0, zorder=1)
        ax.plot(fx, fc.central, color=ORANGE, lw=2.0, linestyle=(0, (5, 3)),
                solid_capstyle="round", label="прогноз", zorder=3)

        if fc.best_window:
            a, b = fc.best_window
            ax.axvspan(
                datetime.combine(a, datetime.min.time()),
                datetime.combine(b, datetime.min.time()),
                color=GOOD, alpha=0.10, linewidth=0, zorder=0,
            )

    now = hist_x[-1]
    ax.axvline(now, color=BASELINE, lw=1.2, linestyle=":", zorder=2)
    ax.annotate("сейчас", xy=(now, ax.get_ylim()[1]), xytext=(4, -10),
                textcoords="offset points", fontsize=9, color=MUTED, va="top")

    # текущая цена — единственная прямая подпись на графике
    ax.plot([now], [hist_y[-1]], "o", color=BLUE, markersize=9,
            markeredgecolor=SURFACE, markeredgewidth=2, zorder=5)
    ax.annotate(
        _fmt_money(hist_y[-1], currency),
        xy=(now, hist_y[-1]), xytext=(9, 10), textcoords="offset points",
        fontsize=11, color=INK, weight="bold", zorder=6,
    )

    # минимум за наблюдение (подпись уводим влево, чтобы не лезть в прогноз)
    min_idx = min(range(len(hist_y)), key=lambda i: hist_y[i])
    if min_idx != len(hist_y) - 1:
        ax.plot([hist_x[min_idx]], [hist_y[min_idx]], "o", color=GOOD, markersize=8,
                markeredgecolor=SURFACE, markeredgewidth=2, zorder=5)
        late = min_idx > len(hist_y) * 0.6
        ax.annotate(
            f"мин. {_fmt_money(hist_y[min_idx], currency)}",
            xy=(hist_x[min_idx], hist_y[min_idx]),
            xytext=(-10 if late else 0, -22),
            textcoords="offset points", fontsize=9.5, color=GOOD,
            ha="right" if late else "center", zorder=6,
        )

    ax.grid(axis="y", zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(BASELINE)

    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.set_ylabel(f"цена, {currency}", fontsize=10, color=INK_2)
    ax.tick_params(labelsize=9.5)

    # легенду выносим над полем, чтобы она не накрывала данные
    legend = ax.legend(
        loc="lower right", bbox_to_anchor=(1.0, 1.005), frameon=False,
        fontsize=10, ncols=2, borderaxespad=0,
    )
    for text in legend.get_texts():
        text.set_color(INK_2)

    ax.set_title(title, fontsize=14, color=INK, loc="left", pad=34, weight="bold")
    if fc.headline:
        ax.text(0, 1.015, fc.headline, transform=ax.transAxes, fontsize=11,
                color={"buy": GOOD, "wait": ORANGE}.get(fc.verdict, INK_2))

    footer = (
        f"Коридор — доверительный интервал модели. "
        f"Надёжность: {fc_mod._confidence_word(fc.confidence)} "
        f"({fc.points} замеров)."
    )
    fig.text(0.5, -0.02, footer, fontsize=8.5, color=MUTED, ha="center")
    return _png(fig)
