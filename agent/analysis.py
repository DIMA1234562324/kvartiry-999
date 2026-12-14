"""Аналитика: цена за м² по дням, сегменты, поиск квартир дешевле/дороже похожих."""
import bisect
import datetime as dt
from collections import defaultdict
from statistics import median

from . import config as C


def d(s):
    return dt.date.fromisoformat(s[:10])


def quantile(sorted_vals, q):
    if not sorted_vals:
        return None
    i = (len(sorted_vals) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


# ---------- признаки объявления ----------

def loc(rec):
    """Район: сектор для самого Кишинёва, населённый пункт для пригородов
    (у пригородов свои «сектора» с такими же названиями, как в городе)."""
    c = rec["c"]
    if c.get("city") == C.CITY_CHISINAU:
        return c.get("sector") or c.get("city")
    return c.get("city") or c.get("sector")


def signature(rec):
    """Признаки, по которым одна и та же квартира узнаётся в повторных объявлениях."""
    c = rec["c"]
    return (rec["prices"][-1][1] if rec.get("prices") else None, rec.get("area"), c.get("rooms"),
            c.get("sector") or c.get("city"), c.get("floor"), c.get("fund"))


def cond_class(rec):
    return C.CONDITION_CLASS.get(rec["c"].get("condition"), "?")


def key_value(rec, k):
    if k == "loc":
        return loc(rec)
    if k == "cond":
        return cond_class(rec)
    if k == "zone":
        return "city" if rec["c"].get("city") == C.CITY_CHISINAU else "suburb"
    return rec["c"].get(k)


def valid(rec):
    a = rec.get("area")
    if not a or not (C.AREA_MIN <= a <= C.AREA_MAX) or not rec.get("prices"):
        return False
    if rec.get("dp"):            # объявления «первый взнос от …» искажают цену
        return False
    if rec.get("dup_of"):        # повтор уже учтённого объявления
        return False
    return True


def ppm(rec, price):
    v = price / rec["area"]
    if price < C.PRICE_MIN or not (C.PPM_MIN <= v <= C.PPM_MAX):
        return None
    return v


def price_on(rec, day_iso):
    """Цена объявления на конец дня day_iso."""
    pts = rec["prices"]
    i = bisect.bisect_right(pts, [day_iso + "T99"]) - 1
    return pts[i][1] if i >= 0 else pts[0][1]


def current_ppm(rec):
    return ppm(rec, rec["prices"][-1][1]) if valid(rec) else None


# ---------- ряды по дням и месяцам ----------

def daily_values(ads, start, end, pred=None):
    """{день: [цены за м² активных в этот день объявлений]} за период [start, end]."""
    out = defaultdict(list)
    for rec in ads.values():
        if not valid(rec) or (pred and not pred(rec)):
            continue
        a, b = max(d(rec["first"]), start), min(d(rec["last"]), end)
        if a > b:
            continue
        pts = rec["prices"]
        j = 0
        day = a
        while day <= b:
            iso = day.isoformat()
            while j + 1 < len(pts) and pts[j + 1][0][:10] <= iso:
                j += 1
            v = ppm(rec, pts[j][1])   # до первой известной цены берём её же
            if v:
                out[iso].append(v)
            day += dt.timedelta(days=1)
    return out


def series(values_by_day):
    res = []
    for day in sorted(values_by_day):
        v = sorted(values_by_day[day])
        res.append({"day": day, "median": quantile(v, .5), "p25": quantile(v, .25),
                    "p75": quantile(v, .75), "n": len(v)})
    return res


def monthly_values(ads, start, end, pred=None):
    """{ 'YYYY-MM': [цена за м² каждого объявления, бывшего в продаже в этом месяце (цена на конец месяца)] }"""
    out = defaultdict(list)
    for rec in ads.values():
        if not valid(rec) or (pred and not pred(rec)):
            continue
        a, b = max(d(rec["first"]), start), min(d(rec["last"]), end)
        if a > b:
            continue
        m = dt.date(a.year, a.month, 1)
        while m <= b:
            nm = dt.date(m.year + (m.month == 12), m.month % 12 + 1, 1)
            last_day = min(b, nm - dt.timedelta(days=1))
            v = ppm(rec, price_on(rec, last_day.isoformat()))
            if v:
                out[m.strftime("%Y-%m")].append(v)
            m = nm
    return out


# ---------- поиск дисбалансов ----------

def find_imbalances(ads):
    """Сравнивает каждое активное объявление с медианой похожих.

    Возвращает {id: {...}} для всех активных объявлений, где удалось найти похожие.
    """
    active = {aid: r for aid, r in ads.items() if r.get("active") and current_ppm(r)}
    groups = []
    for level in C.COMPARABLE_LEVELS:
        g = defaultdict(list)
        for aid, r in active.items():
            key = tuple(key_value(r, k) for k in level)
            if None in key or "?" in key:
                continue
            g[key].append((current_ppm(r), aid))
        for key in g:
            g[key].sort()
        groups.append((level, g))

    result = {}
    for aid, r in active.items():
        v = current_ppm(r)
        for level, g in groups:
            key = tuple(key_value(r, k) for k in level)
            comps = g.get(key)
            if not comps or len(comps) - 1 < C.MIN_COMPARABLES:
                continue
            vals = [x for x, other in comps if other != aid]
            med = quantile(vals, .5)
            result[aid] = {
                "ppm": v, "median": med, "dev": v / med - 1, "n": len(vals),
                "p10": quantile(vals, .1), "p90": quantile(vals, .9),
                "level": list(level), "key": list(key),
            }
            break
    return result


def is_cheap(info):
    return info["dev"] <= -C.CHEAP_THRESHOLD and info["ppm"] < info["p10"]


def is_expensive(info):
    return info["dev"] >= C.EXPENSIVE_THRESHOLD and info["ppm"] > info["p90"]


# ---------- сводки ----------

def pct(a, b):
    return (a / b - 1) * 100 if a and b else None


def segment_medians(ads, day_iso, key_fn, min_n=5):
    """Медиана цены за м² по сегментам (на дату)."""
    g = defaultdict(list)
    for rec in ads.values():
        if not valid(rec) or not (rec["first"] <= day_iso <= rec["last"]):
            continue
        v = ppm(rec, price_on(rec, day_iso))
        k = key_fn(rec)
        if v and k is not None:
            g[k].append(v)
    return {k: (median(v), len(v)) for k, v in g.items() if len(v) >= min_n}
