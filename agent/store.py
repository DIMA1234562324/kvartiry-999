"""Состояние агента: все когда-либо виденные объявления, их цены и служебные отметки.

Хранится в одном файле state.json.gz. На GitHub он лежит в ветке `data`.
"""
import gzip
import json
import os

from . import config as C
from .analysis import signature


def empty_state(today):
    return {"version": 1, "tracking_since": today, "ads": {}, "labels": {},
            "alerted": {}, "sent": {}, "runs": []}


def load(path, today):
    if path and os.path.exists(path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return empty_state(today)


def save(state, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def _merge_prices(old, site_hist, now, price):
    pts = {tuple(p) for p in old} | {tuple(p) for p in site_hist}
    if price:
        pts.add((now, price))
    merged = []
    for dt, val in sorted(pts):
        if merged and merged[-1][1] == val:
            continue                      # цена не менялась — точку не дублируем
        if merged and merged[-1][0] == dt:
            merged[-1] = [dt, val]
            continue
        merged.append([dt, val])
    return merged


def mark_duplicates(ads):
    """Одна и та же квартира часто выложена несколько раз (агентства, застройщики).
    Дубли (та же цена, площадь, комнаты, район, этаж) помечаем dup_of и не считаем в статистике."""
    groups = {}
    for aid, r in ads.items():
        if not r.get("active") or not r.get("prices"):
            continue
        groups.setdefault(signature(r), []).append(aid)
    for ids in groups.values():
        ids.sort(key=int)
        ads[ids[0]].pop("dup_of", None)
        for other in ids[1:]:
            ads[other]["dup_of"] = ids[0]


def period(state, now=None):
    """Счётчики с последней ежедневной сводки: новые, снятые, изменения цен, уведомления."""
    p = state.get("period")
    if not p:
        p = state["period"] = {"since": now or (state.get("runs") or [{}])[-1].get("at"),
                               "new": [], "removed": [], "price": {}, "alerts": 0}
    return p


def reset_period(state, now):
    state["period"] = {"since": now, "new": [], "removed": [], "price": {}, "alerts": 0}


def _note(state, now, new_ids, removed, price_changes):
    p = period(state, now)
    have = set(p["new"])
    p["new"] += [a for a in new_ids if a not in have]
    had = set(p["removed"])
    p["removed"] += [a for a in removed if a not in had]   # вернувшиеся отсеиваются в сводке
    for aid, old, new in price_changes:
        first = p["price"].get(aid, [old, new])[0]
        if first == new:
            p["price"].pop(aid, None)          # цена вернулась к прежней — не изменение
        else:
            p["price"][aid] = [first, new]


def update(state, scraped, total, labels, now, partial=False):
    """Вливает результат сбора в состояние. Возвращает сводку изменений.
    partial=True — быстрая проверка свежих объявлений: снятые не отмечаем, журнал запусков не трогаем."""
    today = now[:10]
    ads = state["ads"]
    for fid, m in labels.items():
        state["labels"].setdefault(fid, {}).update(m)

    seen_ids, new_ids, price_changes = set(), [], []
    for a in scraped:
        aid = a["id"]
        seen_ids.add(aid)
        rec = ads.get(aid)
        codes = {k: a.get(k) for k in C.OPTION_FEATURES}
        first_guess = min([d for d in [a.get("posted"), (a["history"][0][0] if a["history"] else None), now] if d])[:10]
        if rec is None:
            rec = {"first": first_guess, "seen": today, "prices": []}
            ads[aid] = rec
            new_ids.append(aid)
        old_price = rec["prices"][-1][1] if rec["prices"] else None
        rec.update({
            "t": a["title"], "c": codes, "street": a.get("street"),
            "area": a.get("area"), "living": a.get("living"), "kitchen": a.get("kitchen"),
            "dp": a.get("down_payment") or 0,
            "lat": a.get("lat"), "lon": a.get("lon"),
            "last": today, "active": True, "miss": 0,
        })
        rec.pop("gone", None)
        rec["first"] = min(rec["first"], first_guess)
        rec["prices"] = _merge_prices(rec["prices"], a["history"], now, a.get("price"))
        new_price = rec["prices"][-1][1] if rec["prices"] else None
        if old_price and new_price and old_price != new_price:
            price_changes.append((aid, old_price, new_price))

    removed = []
    if partial:
        mark_duplicates(ads)
        _note(state, now, new_ids, removed, price_changes)
        return {"new": new_ids, "removed": removed, "price_changes": price_changes, "complete": False}
    complete = total and len(scraped) >= C.MIN_FETCH_SHARE * total
    if complete:
        for aid, rec in ads.items():
            if rec.get("active") and aid not in seen_ids:
                rec["miss"] = rec.get("miss", 0) + 1
                if rec["miss"] >= C.MISSES_TO_REMOVE:   # нет в полном сборе — считаем снятым
                    rec["active"] = False
                    rec["gone"] = today
                    removed.append(aid)

    mark_duplicates(ads)
    _note(state, now, new_ids, removed, price_changes)
    state["runs"] = (state.get("runs") or [])[-60:] + [
        {"at": now, "total": total, "fetched": len(scraped), "new": len(new_ids),
         "removed": len(removed), "price_changes": len(price_changes), "complete": bool(complete)}]
    return {"new": new_ids, "removed": removed, "price_changes": price_changes, "complete": bool(complete)}
