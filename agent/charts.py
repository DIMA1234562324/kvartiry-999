"""PNG-графики для Telegram (matplotlib)."""
import datetime as dt
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
SERIES = "#257de0"
BAND = "#257de0"


MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]


def _header(fig, title, subtitle, height_in):
    """Заголовок и подзаголовок слева сверху, без наложения на график."""
    top = 1 - 0.75 / height_in
    fig.text(0.012, 1 - 0.22 / height_in, title, ha="left", va="center", fontsize=13, fontweight="bold", color=TEXT)
    fig.text(0.012, 1 - 0.47 / height_in, subtitle, ha="left", va="center", fontsize=10, color=TEXT_2)
    return top


def _date_fmt(x, _pos=None):
    d = mdates.num2date(x)
    return f"{d.day} {MONTHS[d.month - 1]}"


def _style(ax, fig):
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.tick_params(colors=TEXT_2, labelsize=10, length=0)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}".replace(",", " ")))


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor=SURFACE)
    plt.close(fig)
    return buf.getvalue()


def line_chart(points, title, subtitle, tracking_since=None):
    """points: [{'day' или 'month', 'median', 'p25', 'p75'}]"""
    xs = [dt.date.fromisoformat(p["day"]) if "day" in p else dt.date.fromisoformat(p["month"] + "-01") for p in points]
    med = [p["median"] for p in points]
    fig, ax = plt.subplots(figsize=(8, 4.6))
    _style(ax, fig)
    ax.fill_between(xs, [p["p25"] for p in points], [p["p75"] for p in points], color=BAND, alpha=0.10, linewidth=0)
    ax.plot(xs, med, color=SERIES, linewidth=2, solid_capstyle="round", solid_joinstyle="round")
    ax.plot([xs[-1]], [med[-1]], "o", color=SERIES, markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
    ax.annotate(f"{med[-1]:,.0f} €/м²".replace(",", " "), (xs[-1], med[-1]), xytext=(8, 0),
                textcoords="offset points", va="center", color=TEXT, fontsize=10, fontweight="bold")
    if tracking_since:
        ts = dt.date.fromisoformat(tracking_since)
        if xs[0] < ts <= xs[-1]:
            ax.axvline(ts, color=TEXT_2, linewidth=1.5, linestyle=(0, (6, 4)))
            ax.annotate("начало наблюдений", (ts, ax.get_ylim()[1]), xytext=(-6, -10), textcoords="offset points",
                        color=TEXT_2, fontsize=9, ha="right")
    monthly = "month" in points[0]
    if monthly:
        ax.xaxis.set_major_locator(mdates.MonthLocator(interval=max(1, -(-len(xs) // 6))))
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
            lambda x, _: (lambda d: f"{MONTHS[d.month - 1]} {d.year % 100:02d}")(mdates.num2date(x))))
    else:
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(_date_fmt))
    fig.subplots_adjust(top=_header(fig, title, subtitle, 4.6), left=0.08, right=0.97, bottom=0.1)
    ax.margins(x=0.02)
    xl = ax.get_xlim()
    ax.set_xlim(xl[0], xl[1] + (xl[1] - xl[0]) * 0.12)   # место для подписи последнего значения
    ax.set_xticks([t for t in ax.get_xticks() if t <= mdates.date2num(xs[-1])])
    return _png(fig)


def bar_chart(rows, title, subtitle):
    """rows: [(название, значение, изменение %)] — горизонтальные столбцы."""
    rows = list(reversed(rows))
    h = 0.42 * len(rows) + 1.4
    fig, ax = plt.subplots(figsize=(8, h))
    _style(ax, fig)
    ax.grid(axis="x", color=GRID, linewidth=1)
    ax.grid(axis="y", visible=False)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}".replace(",", " ")))
    names = [r[0] for r in rows]
    vals = [r[1] for r in rows]
    ax.barh(range(len(rows)), vals, height=0.55, color=SERIES)
    ax.set_yticks(range(len(rows)), names)
    vmax = max(vals)
    for i, (n, v, ch) in enumerate(rows):
        lab = f"{v:,.0f}".replace(",", " ")
        if ch is not None:
            lab += f"  ({ch:+.1f}%)".replace(".", ",")
        ax.text(v + vmax * 0.01, i, lab, va="center", color=TEXT, fontsize=9)
    ax.set_xlim(0, vmax * 1.25)
    ax.tick_params(axis="y", colors=TEXT, labelsize=10)
    fig.subplots_adjust(top=_header(fig, title, subtitle, h), left=0.2, right=0.97, bottom=0.12)
    return _png(fig)
