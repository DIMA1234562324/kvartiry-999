"""Один запуск агента: собрать → обновить базу → найти дисбалансы → уведомить → выгрузить данные для панели.

    python -m agent.run --state data/state.json.gz --web-out web/data.json
"""
import argparse
import datetime as dt
import html
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

from . import analysis as A
from . import charts
from . import config as C
from . import scraper, store, telegram

F = C.FEATURES
ROOMS_SHORT = {908: "Комната", 893: "1-комн.", 894: "2-комн.", 902: "3-комн.", 904: "4-комн.", 20442: "5+ комн."}
ROOMS_ORDER = [908, 893, 894, 902, 904, 20442]


def fmt(v, digits=0):
    return f"{v:,.{digits}f}".replace(",", " ") if v is not None else "—"


def fpct(v):
    return f"{v:+.1f}%".replace(".", ",") if v is not None else "—"


class Ctx:
    def __init__(self, state, now):
        self.state, self.now = state, now
        self.today = now.date()
        self.labels = state["labels"]

    def label(self, key, code):
        if code is None:
            return None
        if key == "rooms" and code in ROOMS_SHORT:
            return ROOMS_SHORT[code]
        if key == "loc":
            return self.labels.get(str(F["sector"]), {}).get(str(code)) or self.labels.get(str(F["city"]), {}).get(str(code))
        if key == "cond":
            return C.CONDITION_CLASS_LABEL.get(code, code)
        if key == "zone":
            return {"city": "весь город", "suburb": "все пригороды"}.get(code, code)
        return self.labels.get(str(F[key]), {}).get(str(code))


# ---------------- уведомления о дисбалансах ----------------

def describe(ctx, rec):
    c = rec["c"]
    parts = [ctx.label("rooms", c.get("rooms")), f"{fmt(rec['area'])} м²", ctx.label("loc", A.loc(rec)),
             (ctx.label("fund", c.get("fund")) or "").lower() or None,
             (ctx.label("condition", c.get("condition")) or "").lower() or None]
    fl, fls = ctx.label("floor", c.get("floor")), ctx.label("floors", c.get("floors"))
    if fl:
        parts.append(f"{fl.strip()}/{fls.strip()} эт." if fls else f"{fl.strip()} эт.")
    return ", ".join(html.escape(p) for p in parts if p)


def alert_text(ctx, aid, rec, info):
    cheap = info["dev"] < 0
    head = (f"🟢 <b>Дешевле рынка на {abs(info['dev']) * 100:.0f}%</b>" if cheap
            else f"🔴 <b>Дороже рынка на {info['dev'] * 100:.0f}%</b>")
    price = rec["prices"][-1][1]
    seg = " · ".join(html.escape(str(ctx.label(k, v) or v)) for k, v in zip(info["level"], info["key"]))
    lines = [head, describe(ctx, rec),
             f"Цена: <b>{fmt(price)} €</b> ({fmt(info['ppm'])} €/м²)",
             f"Похожие: медиана {fmt(info['median'])} €/м², {info['n']} объявл. ({seg})"]
    if len(rec["prices"]) > 1:
        first = rec["prices"][0][1]
        if first != price:
            lines.append(f"Цена менялась: {fmt(first)} → {fmt(price)} € ({fpct(A.pct(price, first))})")
    if info["dev"] <= -C.SUSPICIOUS_CHEAP:
        lines.append("⚠️ Слишком дёшево — проверьте, нет ли ошибки в цене или площади.")
    lines.append(f'<a href="https://999.md/ru/{aid}">Открыть на 999.md</a>')
    return "\n".join(lines)


def _minutes_since(ts, now):
    try:
        return (now - dt.datetime.fromisoformat(ts)).total_seconds() / 60
    except (TypeError, ValueError):
        return 1e9


def confirm_on_site(ctx, aid):
    """Перед уведомлением перепроверяем объявление на сайте.
    True — можно слать; False — отложить (цена только что изменилась или не та, что у нас)."""
    try:
        fresh = scraper.fetch_one(aid)
    except Exception as e:
        print(f"  не удалось перепроверить {aid}: {e}")
        return False
    rec = ctx.state["ads"][aid]
    now_s = ctx.now.strftime("%Y-%m-%dT%H:%M")
    if fresh is None:
        rec["active"], rec["gone"] = False, now_s[:10]
        return False
    if fresh.get("price") != rec["prices"][-1][1]:
        store.update(ctx.state, [fresh], None, {}, now_s, partial=True)
        print(f"  {aid}: цена на сайте уже {fresh.get('price')}, пересчитаю в следующий раз")
        return False
    changed = max([h[0] for h in fresh["history"]] + [fresh.get("posted") or ""])
    if _minutes_since(changed, ctx.now) < C.PRICE_STABLE_MIN:
        print(f"  {aid}: цену поставили {changed[11:]}, подожду — вдруг исправят")
        return False
    return True


def recheck_recent_alerts(ctx):
    """Перепроверяем недавно присланные объявления: если цену исправили, шлём поправку."""
    st, ads = ctx.state, ctx.state["ads"]
    at = st.setdefault("alerted_at", {})
    now_s = ctx.now.strftime("%Y-%m-%dT%H:%M")
    for aid in [a for a, t in at.items() if _minutes_since(t, ctx.now) <= C.RECHECK_ALERTED_MIN][:15]:
        try:
            fresh = scraper.fetch_one(aid)
        except Exception:
            continue
        if fresh is None or aid not in ads or fresh.get("price") == ads[aid]["prices"][-1][1]:
            continue
        store.update(st, [fresh], None, {}, now_s, partial=True)
    for aid in [a for a, t in at.items() if _minutes_since(t, ctx.now) > 2 * 24 * 60]:
        del at[aid]


def send_corrections(ctx, flagged):
    """Объявление, о котором сообщили, перестало быть дисбалансом из-за смены цены — сообщаем."""
    st, ads = ctx.state, ctx.state["ads"]
    at = st.setdefault("alerted_at", {})
    for aid, old in list(st["alerted"].items()):
        if aid in flagged or aid not in at or aid not in ads or not ads[aid].get("prices"):
            continue
        new = ads[aid]["prices"][-1][1]
        if abs(new / old - 1) < C.REALERT_PRICE_CHANGE:
            continue
        rec = ads[aid]
        telegram.send_text(
            f"✏️ <b>Поправка</b>: в объявлении изменили цену {fmt(old)} → <b>{fmt(new)} €</b> "
            f"({fmt(new / rec['area']) if rec.get('area') else '—'} €/м²). Теперь это не дисбаланс.\n"
            f"{describe(ctx, rec)}\n"
            f'<a href="https://999.md/ru/{aid}">Открыть на 999.md</a>')
        del at[aid]


def process_alerts(ctx, imb, bootstrap):
    st = ctx.state
    alerted = st["alerted"]
    ads = st["ads"]
    flagged = {aid: i for aid, i in imb.items()
               if (C.ALERT_CHEAP and A.is_cheap(i)) or (C.ALERT_EXPENSIVE and A.is_expensive(i))}
    if not bootstrap:
        send_corrections(ctx, flagged)
    # забываем объявления, которые больше не дисбаланс, — если вернутся, сообщим снова
    for aid in list(alerted):
        if aid not in flagged:
            del alerted[aid]

    sigs = {tuple(x) for x in st.setdefault("alerted_sig", [])}

    def sig(aid):
        return list(A.signature(ads[aid]))

    def fresh(aid):
        price = ads[aid]["prices"][-1][1]
        old = alerted.get(aid)
        if old is None:
            return tuple(sig(aid)) not in sigs   # эту же квартиру уже присылали под другим номером
        return abs(price / old - 1) >= C.REALERT_PRICE_CHANGE

    def remember(aid, sent=False):
        alerted[aid] = ads[aid]["prices"][-1][1]
        sigs.add(tuple(sig(aid)))
        if sent:
            st.setdefault("alerted_at", {})[aid] = ctx.now.strftime("%Y-%m-%dT%H:%M")

    todo = [aid for aid in flagged if fresh(aid)]
    # сначала правдоподобные выгодные варианты, подозрительно дешёвые — в конце
    cheap = sorted([a for a in todo if flagged[a]["dev"] < 0],
                   key=lambda a: (flagged[a]["dev"] <= -C.SUSPICIOUS_CHEAP, flagged[a]["dev"]))
    exp = sorted([a for a in todo if flagged[a]["dev"] > 0], key=lambda a: -flagged[a]["dev"])

    if bootstrap:
        n_cheap = sum(1 for i in flagged.values() if i["dev"] < 0)
        n_exp = len(flagged) - n_cheap
        telegram.send_text(
            "🤖 <b>Агент рынка квартир 999.md запущен</b>\n"
            f"Слежу за продажей квартир в Кишинёве: {fmt(sum(1 for r in ads.values() if r.get('active')))} объявлений, "
            f"из них уникальных квартир {fmt(sum(1 for r in ads.values() if r.get('active') and A.valid(r)))} (без повторов).\n"
            f"Сейчас квартир дешевле похожих на {C.CHEAP_THRESHOLD * 100:.0f}%+: <b>{n_cheap}</b>, "
            f"дороже на {C.EXPENSIVE_THRESHOLD * 100:.0f}%+: <b>{n_exp}</b>.\n"
            "Ниже — 5 самых дешёвых относительно рынка. Дальше буду писать только о новых случаях."
            + (f'\n\n<a href="{C.DASHBOARD_URL}">Панель с графиками</a>' if C.DASHBOARD_URL else ""))
        for aid in cheap[:5]:
            telegram.send_text(alert_text(ctx, aid, ads[aid], flagged[aid]))
        for aid in flagged:
            remember(aid)
        st["alerted_sig"] = [list(x) for x in sigs][-20000:]
        return len(flagged)

    # перед отправкой перепроверяем на сайте; отложенные попадут в следующую проверку
    send, deferred = [], set()
    for aid in cheap + exp:
        if len(send) >= C.MAX_ALERTS_PER_RUN or len(send) + len(deferred) >= 2 * C.MAX_ALERTS_PER_RUN:
            break
        if confirm_on_site(ctx, aid):
            send.append(aid)
        else:
            deferred.add(aid)
    for aid in send:
        telegram.send_text(alert_text(ctx, aid, ads[aid], flagged[aid]))
        remember(aid, sent=True)
    todo = [a for a in todo if a not in deferred]
    rest = len(todo) - len(send)
    if rest > 0:
        telegram.send_text(f"…и ещё {rest} новых дисбалансов. Полный список — в панели"
                           + (f': <a href="{C.DASHBOARD_URL}">открыть</a>' if C.DASHBOARD_URL else "."))
    for aid in todo:
        remember(aid)
    if deferred:
        print(f"Отложено до следующей проверки: {len(deferred)}")
    todo = send + [a for a in todo if a not in send]
    st["alerted_sig"] = [list(x) for x in sigs][-20000:]
    store.period(st)["alerts"] += len(todo)
    return len(todo)


# ---------------- ежедневная сводка ----------------

def daily_summary(ctx, imb):
    st, ads, today = ctx.state, ctx.state["ads"], ctx.today
    per = store.period(st)
    since = (per.get("since") or "")[:16]
    start = today - dt.timedelta(days=95)
    vals = A.daily_values(ads, start, today)
    ser = A.series(vals)
    by_day = {p["day"]: p for p in ser}

    def med(days_ago):
        p = by_day.get((today - dt.timedelta(days=days_ago)).isoformat())
        return p["median"] if p else None

    def median(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None

    def cur_ppm(r):
        return A.ppm(r, r["prices"][-1][1]) if r.get("prices") and r.get("area") else None

    m0 = med(0)
    active = [r for r in ads.values() if r.get("active")]
    unique = [r for r in active if A.valid(r)]

    # за сутки: добавлено / снято / изменения цен
    new_ids = [a for a in per["new"] if a in ads]
    new_unique = [a for a in new_ids if ads[a].get("active") and A.valid(ads[a])]
    removed = [a for a in per["removed"] if a in ads and not ads[a].get("active")]
    removed_unique = [a for a in removed if not ads[a].get("dup_of")]
    ch = [(a, o, n) for a, (o, n) in per["price"].items() if a in ads and o and n and o != n]
    downs = [(a, n / o - 1) for a, o, n in ch if n < o]
    ups = [(a, n / o - 1) for a, o, n in ch if n > o]
    new_ppm = median([v for v in (cur_ppm(ads[a]) for a in new_unique) if v])
    rm_ppm = median([v for v in (cur_ppm(ads[a]) for a in removed_unique) if v])
    n_cheap = sum(1 for i in imb.values() if A.is_cheap(i))
    n_exp = sum(1 for i in imb.values() if A.is_expensive(i))
    price_all = median([r["prices"][-1][1] for r in unique if r.get("prices")])

    d_iso = today.isoformat()
    d30 = (today - dt.timedelta(days=30)).isoformat()
    rooms_now = A.segment_medians(ads, d_iso, lambda r: r["c"].get("rooms"))
    rooms_30 = A.segment_medians(ads, d30, lambda r: r["c"].get("rooms"))
    loc_now = A.segment_medians(ads, d_iso, A.loc)
    loc_30 = A.segment_medians(ads, d30, A.loc)

    period_txt = (f"с {since[11:16]} {since[8:10]}.{since[5:7]}" if len(since) >= 16 else "за сутки")
    lines = [f"📊 <b>Квартиры в Кишинёве — {today.strftime('%d.%m.%Y')}</b>",
             f"<i>Изменения {period_txt} по сейчас</i>", "",
             f"➕ Добавлено: <b>{fmt(len(new_ids))}</b> объявл. (новых квартир без повторов: {fmt(len(new_unique))})"
             + (f", медиана {fmt(new_ppm)} €/м²" if new_ppm else ""),
             f"➖ Снято: <b>{fmt(len(removed))}</b> объявл. (квартир: {fmt(len(removed_unique))})"
             + (f", медиана {fmt(rm_ppm)} €/м²" if rm_ppm else ""),
             f"✏️ Цена изменилась: <b>{fmt(len(ch))}</b>"
             + (f" — снижена у {len(downs)} (в среднем {fpct(median([d for _, d in downs]) * 100)})" if downs else "")
             + (f", повышена у {len(ups)} ({fpct(median([d for _, d in ups]) * 100)})" if ups else ""),
             f"🔔 Уведомлений о дисбалансах: {fmt(per.get('alerts', 0))}",
             "",
             f"В продаже: <b>{fmt(len(unique))}</b> квартир ({fmt(len(active))} объявл. с повторами)",
             f"Медиана: <b>{fmt(m0)} €/м²</b>, квартира — {fmt(price_all)} €",
             f"  за день {fpct(A.pct(m0, med(1)))} · за неделю {fpct(A.pct(m0, med(7)))} · за 30 дн. {fpct(A.pct(m0, med(30)))}",
             "", "<b>По комнатам</b> (€/м², изменение за 30 дн.):"]
    for code in ROOMS_ORDER:
        if code in rooms_now:
            v, n = rooms_now[code]
            old = rooms_30.get(code, (None, 0))[0]
            lines.append(f"  {ROOMS_SHORT[code]}: {fmt(v)} ({fpct(A.pct(v, old))}), {fmt(n)} шт.")
    lines += ["", "<b>Крупные районы</b> (€/м², за 30 дн.):"]
    for k, (v, n) in sorted(loc_now.items(), key=lambda kv: -kv[1][1])[:6]:
        old = loc_30.get(k, (None, 0))[0]
        lines.append(f"  {html.escape(str(ctx.label('loc', k) or k))}: {fmt(v)} ({fpct(A.pct(v, old))}), {fmt(n)} шт.")
    if downs:
        lines += ["", "<b>Сильнее всего подешевели:</b>"]
        for aid, d in sorted(downs, key=lambda x: x[1])[:3]:
            o, n = per["price"][aid]
            lines.append(f'  {fpct(d * 100)}: {fmt(o)} → {fmt(n)} € — {describe(ctx, ads[aid])} '
                         f'<a href="https://999.md/ru/{aid}">открыть</a>')
    lines += ["", f"Дисбалансы сейчас: 🟢 {n_cheap} дешевле рынка · 🔴 {n_exp} дороже"]
    if st["tracking_since"] > (today - dt.timedelta(days=30)).isoformat():
        lines.append(f"\n<i>Наблюдения идут с {st['tracking_since']}; более ранние значения восстановлены "
                     "по истории цен объявлений, которые ещё в продаже.</i>")
    if C.DASHBOARD_URL:
        lines.append(f'\n<a href="{C.DASHBOARD_URL}">Панель с графиками</a>')

    pts = [p for p in ser if p["day"] >= (today - dt.timedelta(days=60)).isoformat()]
    if len(pts) >= 2:
        png = charts.line_chart(pts, "Медианная цена за м², Кишинёв",
                                "Продажа квартир, € за м², последние 60 дней; полоса — средние 50 % объявлений",
                                st["tracking_since"])
        telegram.send_photo(png)
    telegram.send_text("\n".join(lines))
    st["sent"]["daily"] = today.isoformat()
    store.reset_period(st, ctx.now.strftime("%Y-%m-%dT%H:%M"))


# ---------------- ежемесячная сводка ----------------

def monthly_summary(ctx, month):
    """month: 'YYYY-MM' — завершившийся месяц."""
    st, ads = ctx.state, ctx.state["ads"]
    y, m = map(int, month.split("-"))
    end = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    start = dt.date(y - 1, m, 1)
    allm = A.monthly_values(ads, start, end)
    pts = []
    for k in sorted(allm):
        v = sorted(allm[k])
        pts.append({"month": k, "median": A.quantile(v, .5), "p25": A.quantile(v, .25), "p75": A.quantile(v, .75), "n": len(v)})
    by_m = {p["month"]: p for p in pts}
    prev = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    year_ago = f"{y - 1}-{m:02d}"
    cur = by_m.get(month)
    if not cur:
        return
    names = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]
    lines = [f"🗓 <b>Итоги месяца: {names[m - 1]} {y}</b>",
             f"Медиана: <b>{fmt(cur['median'])} €/м²</b> ({fmt(cur['n'])} объявл.)",
             f"  к прошлому месяцу {fpct(A.pct(cur['median'], (by_m.get(prev) or {}).get('median')))}"
             f" · к году назад {fpct(A.pct(cur['median'], (by_m.get(year_ago) or {}).get('median')))}",
             "", "<b>По комнатам</b> (к прошлому месяцу):"]
    py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
    pstart = dt.date(py, pm, 1)
    for code in ROOMS_ORDER:
        a = A.monthly_values(ads, dt.date(y, m, 1), end, lambda r, c=code: r["c"].get("rooms") == c).get(month, [])
        b = A.monthly_values(ads, pstart, dt.date(y, m, 1) - dt.timedelta(days=1),
                             lambda r, c=code: r["c"].get("rooms") == c).get(prev, [])
        if len(a) >= 5:
            va = A.quantile(sorted(a), .5)
            vb = A.quantile(sorted(b), .5) if len(b) >= 5 else None
            lines.append(f"  {ROOMS_SHORT[code]}: {fmt(va)} €/м² ({fpct(A.pct(va, vb))})")

    # сектора
    def by_loc(s, e, key):
        g = {}
        for lc, vals in _group_month(ads, s, e, key).items():
            if len(vals) >= 15:
                g[lc] = (A.quantile(sorted(vals), .5), len(vals))
        return g
    cur_loc = by_loc(dt.date(y, m, 1), end, month)
    prev_loc = by_loc(pstart, dt.date(y, m, 1) - dt.timedelta(days=1), prev)
    rows = sorted(cur_loc.items(), key=lambda kv: -kv[1][1])[:12]
    bar_rows = [(ctx.label("loc", lc) or str(lc), v, A.pct(v, (prev_loc.get(lc) or (None,))[0])) for lc, (v, n) in rows]
    changes = [(r[0], r[2]) for r in bar_rows if r[2] is not None]
    if changes:
        changes.sort(key=lambda x: x[1])
        lines += ["", "Сильнее всего подешевело: " + ", ".join(f"{html.escape(n)} {fpct(c)}" for n, c in changes[:3]),
                  "Сильнее всего подорожало: " + ", ".join(f"{html.escape(n)} {fpct(c)}" for n, c in changes[::-1][:3])]
    if st["tracking_since"] > dt.date(y, m, 1).isoformat():
        lines.append(f"\n<i>Наблюдения идут с {st['tracking_since']}; значения до этой даты восстановлены по объявлениям, "
                     "которые ещё в продаже, поэтому они приблизительные.</i>")
    if C.DASHBOARD_URL:
        lines.append(f'\n<a href="{C.DASHBOARD_URL}">Панель с графиками</a>')

    if len(pts) >= 2:
        telegram.send_photo(charts.line_chart(pts, "Медианная цена за м² по месяцам",
                                              "Продажа квартир в Кишинёве, € за м²; полоса — средние 50 % объявлений",
                                              st["tracking_since"]))
    if bar_rows:
        telegram.send_photo(charts.bar_chart(bar_rows, f"Цена за м² по районам — {names[m - 1]} {y}",
                                             "Медиана, €/м²; в скобках — изменение к прошлому месяцу"))
    telegram.send_text("\n".join(lines))
    st["sent"]["monthly"] = month


def _group_month(ads, s, e, month):
    out = {}
    for rec in ads.values():
        if not A.valid(rec) or rec["first"] > e.isoformat() or rec["last"] < s.isoformat():
            continue
        v = A.ppm(rec, A.price_on(rec, min(e.isoformat(), rec["last"])))
        if v:
            out.setdefault(A.loc(rec), []).append(v)
    return out


# ---------------- данные для веб-панели ----------------

def export_web(ctx, imb, path):
    st, ads, today = ctx.state, ctx.state["ads"], ctx.today
    base = today - dt.timedelta(days=C.HISTORY_DAYS_EXPORT)
    b_iso = base.isoformat()
    off = lambda iso: (dt.date.fromisoformat(iso[:10]) - base).days  # noqa: E731
    keys = ["rooms", "fund", "condition", "building", "author", "layout", "floor", "floors", "balcony",
            "bathroom", "parking", "living_room", "developer"]
    rows = []
    for aid, r in ads.items():
        if not A.valid(r) or r["last"] < b_iso:
            continue
        prices = []
        for dtm, p in r["prices"]:
            o = max(0, off(dtm))
            if prices and prices[-1][0] == o:
                prices[-1][1] = p
            else:
                prices.append([o, p])
        i = imb.get(aid)
        rows.append([int(aid), A.loc(r), *[r["c"].get(k) for k in keys], r["area"], r.get("kitchen"),
                     max(0, off(r["first"])), off(r["last"]), 1 if r.get("active") else 0, prices,
                     round(i["dev"], 4) if i else None, round(i["median"]) if i else None, i["n"] if i else None,
                     (-1 if A.is_cheap(i) else 1 if A.is_expensive(i) else 0) if i else 0,
                     r.get("t", "")[:80], r.get("street"), r.get("lat"), r.get("lon")])
    lab = {k: {} for k in keys + ["loc"]}
    for k in keys:
        lab[k] = st["labels"].get(str(F[k]), {})
    lab["loc"] = {**st["labels"].get(str(F["city"]), {}), **st["labels"].get(str(F["sector"]), {})}
    lab["rooms"] = {**lab["rooms"], **{str(k): v for k, v in ROOMS_SHORT.items()}}
    out = {
        "generated": ctx.now.isoformat(timespec="minutes"), "base": b_iso, "today": off(today.isoformat()),
        "tracking_since": max(0, off(st["tracking_since"])),
        "thresholds": {"cheap": C.CHEAP_THRESHOLD, "expensive": C.EXPENSIVE_THRESHOLD},
        "cols": ["id", "loc", *keys, "area", "kitchen", "first", "last", "active", "prices", "dev", "med", "n", "flag", "title", "street", "lat", "lon"],
        "labels": lab, "ads": rows,
        "runs": st["runs"][-30:],
    }
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return len(rows)


# ---------------- main ----------------

def last_full(state):
    full = [r["at"] for r in state.get("runs") or [] if r.get("complete")]
    return dt.datetime.fromisoformat(full[-1]) if full else None


def decide(state, now):
    """Полный сбор раз в сутки: в окне перед сводкой (с 9:45) или если его не было больше 26 часов."""
    lf = last_full(state)
    if lf is None or now - lf > dt.timedelta(hours=26):
        return "full"
    h, m = C.FULL_SCRAPE_AT
    window = now.replace(hour=h, minute=m, second=0, microsecond=0) - dt.timedelta(minutes=7)
    return "full" if now >= window and lf < window else "quick"


def summary_due(state, now):
    """Сводку шлёт полный сбор: если сегодня её ещё не было и уже около 10:00 или позже."""
    if state["sent"].get("daily") == now.date().isoformat():
        return False
    return now >= now.replace(hour=C.DAILY_SUMMARY_HOUR, minute=0, second=0, microsecond=0) - dt.timedelta(minutes=20)


def wait_until_summary_time():
    """Полный сбор заканчивается чуть раньше 10:00 — ждём ровно до 10:00."""
    now = dt.datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
    at = now.replace(hour=C.DAILY_SUMMARY_HOUR, minute=0, second=0, microsecond=0)
    if now < at:
        secs = (at - now).total_seconds()
        print(f"Жду до {at:%H:%M} для сводки ({secs / 60:.0f} мин)")
        time.sleep(secs)


def quick_check(ctx, args, now_s):
    """Свежие объявления → дисбалансы → Telegram. Без сводок и панели.
    Код выхода 10 — состояние стоит сохранить (были уведомления)."""
    state = ctx.state
    if not state["ads"]:
        print("Базы ещё нет — сначала нужен полный сбор")
        return 0
    lf = last_full(state)
    mark = state.get("quick_mark") or (lf.strftime("%Y-%m-%dT%H:%M") if lf else now_s)
    if lf and mark < lf.strftime("%Y-%m-%dT%H:%M"):
        mark = lf.strftime("%Y-%m-%dT%H:%M")
    # запас 5 минут: объявление могли поднять в ту же минуту, что и прошлая проверка
    since = (dt.datetime.fromisoformat(mark) - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    ads, labels = scraper.fetch_recent(since)
    state["quick_mark"] = now_s
    ch = store.update(state, ads, None, labels, now_s, partial=True)
    recheck_recent_alerts(ctx)
    imb = A.find_imbalances(state["ads"])
    sent = process_alerts(ctx, imb, False)
    state["quick"] = {"at": now_s, "checked": len(ads), "new": len(ch["new"]),
                      "price_changes": len(ch["price_changes"]), "sent": sent}
    print(f"{now_s} быстрая проверка (поднятые с {since[11:]}): просмотрено {len(ads)}, новых {len(ch['new'])}, "
          f"изменений цен {len(ch['price_changes'])}, уведомлений {sent}")
    if telegram.ERRORS:
        print(f"Ошибок Telegram: {len(telegram.ERRORS)}; первая: {telegram.ERRORS[0]}")
    store.save(state, args.state)
    return 10 if sent else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="data/state.json.gz")
    ap.add_argument("--web-out", default="web/data.json")
    ap.add_argument("--no-scrape", action="store_true", help="не ходить на сайт, только пересчитать")
    ap.add_argument("--force-daily", action="store_true")
    ap.add_argument("--force-monthly", action="store_true")
    ap.add_argument("--quick", action="store_true",
                    help="быстрая проверка только свежих объявлений: сразу прислать новые дисбалансы")
    ap.add_argument("--decide", action="store_true",
                    help="напечатать full или quick: нужен ли сейчас полный сбор (раз в сутки перед 10:00)")
    args = ap.parse_args()

    now = dt.datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
    now_s = now.strftime("%Y-%m-%dT%H:%M")
    state = store.load(args.state, now.date().isoformat())
    bootstrap = not state["ads"]
    ctx = Ctx(state, now)

    if args.decide:
        print(decide(state, now))
        return 0
    if args.quick:
        return quick_check(ctx, args, now_s)

    if not args.no_scrape:
        print("Собираю объявления с 999.md…")
        try:
            for fid, m in scraper.fetch_option_labels().items():
                state["labels"].setdefault(fid, {}).update(m)
        except Exception as e:  # справочник не критичен
            print("  не удалось получить справочник:", e)
        ads, total, labels = scraper.fetch_all()
        ch = store.update(state, ads, total, labels, now_s)
        print(f"Готово: {len(ads)} из {total}; новых {len(ch['new'])}, снято {len(ch['removed'])}, "
              f"изменений цен {len(ch['price_changes'])}")
        if not ch["complete"]:
            telegram.send_text(f"⚠️ Сбор неполный: получено {len(ads)} из {total}. Снятые объявления в этот раз не отмечаю.")

    imb = A.find_imbalances(state["ads"])
    print(f"Сравнено с похожими: {len(imb)}; дешевле: {sum(A.is_cheap(i) for i in imb.values())}, "
          f"дороже: {sum(A.is_expensive(i) for i in imb.values())}")

    if not args.no_scrape:
        sent = process_alerts(ctx, imb, bootstrap)
        print("Уведомлений о дисбалансах:", sent)

    if telegram.ERRORS:
        print(f"Ошибок Telegram: {len(telegram.ERRORS)}; первая: {telegram.ERRORS[0]}")

    if args.force_daily or bootstrap or summary_due(state, now):
        wait_until_summary_time()
        ctx.now = dt.datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
        daily_summary(ctx, imb)
    first_of_month = now.date().replace(day=1)
    last_month = (first_of_month - dt.timedelta(days=1)).strftime("%Y-%m")
    if args.force_monthly or bootstrap or state["sent"].get("monthly") != last_month:
        monthly_summary(ctx, last_month)

    n = export_web(ctx, imb, args.web_out)
    print(f"Данные для панели: {n} объявлений → {args.web_out}")
    store.save(state, args.state)


if __name__ == "__main__":
    sys.exit(main())
