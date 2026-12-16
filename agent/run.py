"""Один запуск агента: собрать → обновить базу → найти дисбалансы → уведомить → выгрузить данные для панели.

    python -m agent.run --state data/state.json.gz --web-out web/data.json
"""
import argparse
import datetime as dt
import html
import json
import os
import sys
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


def process_alerts(ctx, imb, bootstrap):
    st = ctx.state
    alerted = st["alerted"]
    ads = st["ads"]
    flagged = {aid: i for aid, i in imb.items()
               if (C.ALERT_CHEAP and A.is_cheap(i)) or (C.ALERT_EXPENSIVE and A.is_expensive(i))}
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

    def remember(aid):
        alerted[aid] = ads[aid]["prices"][-1][1]
        sigs.add(tuple(sig(aid)))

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

    send = cheap[:C.MAX_ALERTS_PER_RUN]
    send += exp[:max(0, C.MAX_ALERTS_PER_RUN - len(send))]
    for aid in send:
        telegram.send_text(alert_text(ctx, aid, ads[aid], flagged[aid]))
    rest = len(todo) - len(send)
    if rest > 0:
        telegram.send_text(f"…и ещё {rest} новых дисбалансов. Полный список — в панели"
                           + (f': <a href="{C.DASHBOARD_URL}">открыть</a>' if C.DASHBOARD_URL else "."))
    for aid in todo:
        remember(aid)
    st["alerted_sig"] = [list(x) for x in sigs][-20000:]
    return len(todo)


# ---------------- ежедневная сводка ----------------

def daily_summary(ctx, imb):
    st, ads, today = ctx.state, ctx.state["ads"], ctx.today
    since = st["sent"].get("daily") or (today - dt.timedelta(days=1)).isoformat()
    start = today - dt.timedelta(days=95)
    vals = A.daily_values(ads, start, today)
    ser = A.series(vals)
    by_day = {p["day"]: p for p in ser}

    def med(days_ago):
        p = by_day.get((today - dt.timedelta(days=days_ago)).isoformat())
        return p["median"] if p else None

    m0 = med(0)
    active = [r for r in ads.values() if r.get("active")]
    unique = sum(1 for r in active if A.valid(r))
    new = sum(1 for r in ads.values() if r.get("seen", "") > since and r.get("seen") != st["tracking_since"])
    gone = sum(1 for r in ads.values() if r.get("gone", "") > since)
    drops = rises = 0
    for r in active:
        pts = r["prices"]
        for i in range(1, len(pts)):
            if pts[i][0][:10] > since:
                drops += pts[i][1] < pts[i - 1][1]
                rises += pts[i][1] > pts[i - 1][1]
    n_cheap = sum(1 for i in imb.values() if A.is_cheap(i))
    n_exp = sum(1 for i in imb.values() if A.is_expensive(i))

    d_iso = today.isoformat()
    d30 = (today - dt.timedelta(days=30)).isoformat()
    rooms_now = A.segment_medians(ads, d_iso, lambda r: r["c"].get("rooms"))
    rooms_30 = A.segment_medians(ads, d30, lambda r: r["c"].get("rooms"))

    lines = [f"📊 <b>Квартиры в Кишинёве — {today.strftime('%d.%m.%Y')}</b>",
             f"В продаже: <b>{fmt(unique)}</b> уникальных квартир ({fmt(len(active))} объявл. с повторами)"
             + (f" (новых {fmt(new)}, снято {fmt(gone)})" if since >= st["tracking_since"] else ""),
             f"Медиана: <b>{fmt(m0)} €/м²</b>",
             f"  за день {fpct(A.pct(m0, med(1)))} · за неделю {fpct(A.pct(m0, med(7)))} · за 30 дн. {fpct(A.pct(m0, med(30)))}",
             "", "<b>По комнатам</b> (€/м², изменение за 30 дн.):"]
    for code in ROOMS_ORDER:
        if code in rooms_now:
            v, n = rooms_now[code]
            old = rooms_30.get(code, (None, 0))[0]
            lines.append(f"  {ROOMS_SHORT[code]}: {fmt(v)} ({fpct(A.pct(v, old))}), {fmt(n)} шт.")
    lines += ["", f"Цены снижены: {drops}, повышены: {rises}",
              f"Дисбалансы сейчас: 🟢 {n_cheap} дешевле рынка · 🔴 {n_exp} дороже"]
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

def quick_check(ctx, args, now_s):
    """Свежие объявления → дисбалансы → Telegram. Без сводок и панели.
    Код выхода 10 — состояние стоит сохранить (были уведомления)."""
    state = ctx.state
    if not state["ads"]:
        print("Базы ещё нет — сначала нужен полный сбор")
        return 0
    known = {aid: (r["prices"][-1][1] if r.get("prices") else None) for aid, r in state["ads"].items()}
    ads, labels = scraper.fetch_recent(known)
    ch = store.update(state, ads, None, labels, now_s, partial=True)
    sent = 0
    if ch["new"] or ch["price_changes"]:
        imb = A.find_imbalances(state["ads"])
        sent = process_alerts(ctx, imb, False)
    state["quick"] = {"at": now_s, "checked": len(ads), "new": len(ch["new"]),
                      "price_changes": len(ch["price_changes"]), "sent": sent}
    print(f"{now_s} быстрая проверка: просмотрено {len(ads)}, новых {len(ch['new'])}, "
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
    args = ap.parse_args()

    now = dt.datetime.now(ZoneInfo(C.TIMEZONE)).replace(tzinfo=None)
    now_s = now.strftime("%Y-%m-%dT%H:%M")
    state = store.load(args.state, now.date().isoformat())
    bootstrap = not state["ads"]
    ctx = Ctx(state, now)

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

    if args.force_daily or bootstrap or (now.hour >= C.DAILY_SUMMARY_HOUR and state["sent"].get("daily") != now.date().isoformat()):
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
