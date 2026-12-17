"""Сбор объявлений о продаже квартир в Кишинёве с 999.md через GraphQL сайта."""
import json
import time
import urllib.error
import urllib.request

from . import config as C

HEADERS = {
    "content-type": "application/json",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "accept-language": "ru",
    "lang": "ru",
}


def gql(query, variables=None, retries=4):
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(C.GRAPHQL_URL, data=body, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            if data.get("errors") and not data.get("data"):
                raise RuntimeError(f"GraphQL: {data['errors'][:2]}")
            return data["data"]
        except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"999.md не ответил после {retries} попыток: {last}")


_FEATURE_FIELDS = "\n".join(f"{k}: feature(id:{v}){{ value }}" for k, v in C.FEATURES.items())
_AD_FIELDS = """
      id title
      posted(input:{format:"2006-01-02T15:04", timezone:"Europe/Chisinau"})
      reseted(input:{format:"2006-01-02T15:04", timezone:"Europe/Chisinau"})
      priceHistory(input:{pagination:{skip:0, limit:30}}) {
        history { priceValue priceCurrency date(input:{format:"2006-01-02T15:04", timezone:"Europe/Chisinau"}) }
      }
      %s""" % _FEATURE_FIELDS
SEARCH_QUERY = """
query($input: Ads_SearchInput!) {
  searchAds(input: $input) {
    count
    ads { %s
    }
  }
}""" % _AD_FIELDS
ADVERT_QUERY = """
query($i: AdvertInput!) {
  advert(input: $i) { state isExpired %s
  }
}""" % _AD_FIELDS

FILTERS_QUERY = """
query($input: GetCategoryRequestInput!) {
  category(input: $input) {
    filters { features { id options { id title { translated } } } }
  }
}"""


def _search_input(skip, limit=None):
    return {
        "subCategoryId": C.SUBCATEGORY_ID,
        "source": "AD_SOURCE_DESKTOP",
        "currency": "CURRENCY_ADS_EUR",
        "sort": "SORT_ADS_DATE_DESC",
        "pagination": {"skip": skip, "limit": limit or C.PAGE_SIZE},
        "filters": [
            {"filterId": 16, "features": [{"featureId": 1, "optionIds": [C.OFFER_SALE]}]},
            {"filterId": 32, "features": [{"featureId": 7, "optionIds": [C.REGION_CHISINAU]}]},
        ],
    }


def fetch_option_labels():
    """Названия вариантов (комнаты, тип дома, состояние…) из фильтров категории."""
    data = gql(FILTERS_QUERY, {"input": {"url": C.CATEGORY_URL}})
    labels = {}
    for f in data["category"]["filters"]:
        for fe in f["features"]:
            for o in fe.get("options") or []:
                labels.setdefault(str(fe["id"]), {})[str(o["id"])] = o["title"]["translated"].strip()
    return labels


def _opt(v):
    """FEATURE_OPTIONS -> (code, label)."""
    if isinstance(v, dict) and "value" in v:
        return v["value"], (v.get("translated") or "").strip()
    return None, None


def _num(v):
    if isinstance(v, dict):
        v = v.get("value")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def parse_ad(raw):
    f = {k: (raw.get(k) or {}).get("value") for k in C.FEATURES}
    ad = {"id": str(raw["id"]), "title": raw.get("title") or "", "posted": raw.get("posted")}
    labels = {}
    for k in C.OPTION_FEATURES:
        code, label = _opt(f.get(k))
        ad[k] = code
        if code is not None and label:
            labels.setdefault(str(C.FEATURES[k]), {})[str(code)] = label
    ad["street"] = f.get("street") if isinstance(f.get("street"), str) else None
    mp = f.get("map")
    ad["lat"] = ad["lon"] = None
    if isinstance(mp, dict) and mp.get("lat") and mp.get("lon"):
        ad["lat"], ad["lon"] = round(float(mp["lat"]), 5), round(float(mp["lon"]), 5)
    for k in ("area", "living", "kitchen"):
        ad[k] = _num(f.get(k))

    p = f.get("price") or {}
    price = None
    if isinstance(p, dict) and p.get("unit") == "UNIT_EUR" and (p.get("value") or 0) > 0:
        price = int(p["value"])
    ad["price"] = price
    ad["price_mode"] = p.get("mode") if isinstance(p, dict) else None
    ad["down_payment"] = (p.get("down_payment") or 0) if isinstance(p, dict) else 0

    hist = []
    for h in ((raw.get("priceHistory") or {}).get("history") or []):
        if h.get("priceCurrency") == "UNIT_EUR" and h.get("priceValue"):
            hist.append([h["date"], int(h["priceValue"])])
    ad["history"] = sorted(hist)
    return ad, labels


def fetch_all(log=print):
    """Возвращает (список объявлений, сколько всего по данным сайта, справочник названий)."""
    ads, labels, seen = [], {}, set()
    skip, total = 0, None
    while True:
        data = gql(SEARCH_QUERY, {"input": _search_input(skip)})
        res = data["searchAds"]
        total = res["count"] if total is None else total
        batch = res["ads"] or []
        for raw in batch:
            if str(raw["id"]) in seen:
                continue
            seen.add(str(raw["id"]))
            ad, lb = parse_ad(raw)
            ads.append(ad)
            for fid, m in lb.items():
                labels.setdefault(fid, {}).update(m)
        skip += C.PAGE_SIZE
        log(f"  собрано {len(ads)} из {total}")
        if not batch or skip >= total + C.PAGE_SIZE:
            break
        time.sleep(C.REQUEST_PAUSE_SEC)
    # пока шёл сбор, часть объявлений подняли наверх — они могли проскочить мимо страниц;
    # ещё раз берём первую страницу, чтобы не счесть их снятыми
    try:
        for raw in gql(SEARCH_QUERY, {"input": _search_input(0)})["searchAds"]["ads"] or []:
            if str(raw["id"]) not in seen:
                seen.add(str(raw["id"]))
                ad, lb = parse_ad(raw)
                ads.append(ad)
                for fid, m in lb.items():
                    labels.setdefault(fid, {}).update(m)
    except Exception as e:
        log(f"  повторная первая страница не получена: {e}")
    return ads, total, labels


def fetch_recent(since, page=100, max_pages=15, log=print):
    """Быстрая проверка. Выдача отсортирована по дате поднятия (reseted): сверху новые
    и только что поднятые объявления. Листаем, пока не дойдём до поднятых раньше since
    (строка "ГГГГ-ММ-ДДTЧЧ:ММ" по Кишинёву). Возвращает (объявления, справочник названий)."""
    ads, labels, seen = [], {}, set()
    for n in range(max_pages):
        batch = gql(SEARCH_QUERY, {"input": _search_input(n * page, page)})["searchAds"]["ads"] or []
        for raw in batch:
            if str(raw["id"]) in seen:
                continue
            seen.add(str(raw["id"]))
            ad, lb = parse_ad(raw)
            ads.append(ad)
            for fid, m in lb.items():
                labels.setdefault(fid, {}).update(m)
        if not batch or (batch[-1].get("reseted") or "") < since:
            break
        time.sleep(C.REQUEST_PAUSE_SEC)
    return ads, labels


def fetch_one(aid):
    """Свежие данные одного объявления. None — объявление снято, скрыто или истекло."""
    raw = gql(ADVERT_QUERY, {"i": {"id": str(aid)}}).get("advert")
    if not raw or raw.get("state") != "AD_STATE_PUBLIC" or raw.get("isExpired"):
        return None
    return parse_ad(raw)[0]
