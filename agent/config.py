"""Настройки агента. Всё, что стоит подкрутить, — здесь."""
import os

# ---------- Что собираем ----------
GRAPHQL_URL = "https://999.md/graphql"
SUBCATEGORY_ID = 1404            # «Квартиры и комнаты»
CATEGORY_URL = "real-estate/apartments-and-rooms"
OFFER_SALE = 776                 # «Продам»
REGION_CHISINAU = 12900          # «Кишинёв мун.»
CITY_CHISINAU = 13859            # сам город Кишинёв (остальное — пригороды)
PAGE_SIZE = 200
REQUEST_PAUSE_SEC = 0.6          # пауза между запросами, чтобы не нагружать сайт
MIN_FETCH_SHARE = 0.85           # если собрали меньше 85 % объявлений — не считаем остальные снятыми

# id характеристик на 999.md
FEATURES = {
    "price": 2,
    "region": 7,
    "city": 8,
    "sector": 9,
    "street": 10,
    "rooms": 241,
    "fund": 852,         # жилой фонд: новострой / вторичка
    "area": 244,         # общая площадь
    "living": 239,       # жилая площадь
    "kitchen": 242,      # площадь кухни
    "author": 795,       # частное лицо / агентство / застройщик
    "condition": 253,    # состояние
    "floor": 248,
    "floors": 249,
    "building": 247,     # тип здания
    "layout": 246,       # планировка
    "balcony": 250,
    "bathroom": 252,
    "parking": 251,
    "living_room": 2199, # с ливингом / без
    "developer": 1658,   # застройщик
    "map": 3,            # точка на карте {lat, lon}
}
# характеристики-справочники (option id -> название), которые сохраняем кодом
OPTION_FEATURES = ["city", "sector", "rooms", "fund", "author", "condition", "floor", "floors",
                   "building", "layout", "balcony", "bathroom", "parking", "living_room", "developer"]

# ---------- Поиск дисбалансов ----------
# Состояние квартиры сводим в 4 класса, иначе похожих объявлений слишком мало
CONDITION_CLASS = {
    949: "shell", 925: "shell", 981: "shell",               # серый, белый, незавершённое
    916: "renovated", 937: "renovated", 931: "renovated",  # евро, дизайн, косметический
    952: "needs", 928: "needs", 976: "needs",               # нужен ремонт, без ремонта, под снос
    23788: "commissioned",                                  # сдан в эксплуатацию
}
CONDITION_CLASS_LABEL = {"shell": "без отделки", "renovated": "с ремонтом",
                         "needs": "нужен ремонт", "commissioned": "сдан в эксплуатацию", "?": "состояние не указано"}

# Уровни сравнения: от самого точного к самому широкому. Берём первый, где хватает похожих.
COMPARABLE_LEVELS = [
    ("rooms", "loc", "fund", "cond"),
    ("rooms", "loc", "fund"),
    ("loc", "fund", "cond"),
    ("zone", "rooms", "fund", "cond"),   # zone: город или пригород — их между собой не сравниваем
]
MIN_COMPARABLES = int(os.getenv("MIN_COMPARABLES", 10))
CHEAP_THRESHOLD = float(os.getenv("CHEAP_THRESHOLD", 0.30))       # на 30 % дешевле медианы похожих
SUSPICIOUS_CHEAP = 0.55          # дешевле на 55 %+ — скорее ошибка в объявлении, помечаем ⚠️
EXPENSIVE_THRESHOLD = float(os.getenv("EXPENSIVE_THRESHOLD", 0.40))  # на 40 % дороже
ALERT_CHEAP = os.getenv("ALERT_CHEAP", "1") == "1"
ALERT_EXPENSIVE = os.getenv("ALERT_EXPENSIVE", "1") == "1"
MAX_ALERTS_PER_RUN = int(os.getenv("MAX_ALERTS_PER_RUN", 12))
REALERT_PRICE_CHANGE = 0.02      # повторно сообщить, если цена изменилась больше чем на 2 %
PRICE_STABLE_MIN = 4             # слать уведомление, только если цена не менялась столько минут:
                                 # продавцы часто сразу исправляют опечатку в цене
RECHECK_ALERTED_MIN = 90         # столько минут после уведомления перепроверять цену и слать поправку

# Фильтр мусора: такие объявления не участвуют в статистике
PPM_MIN, PPM_MAX = 200, 8000     # €/м²
AREA_MIN, AREA_MAX = 8, 400      # м²
PRICE_MIN = 5000                 # €

# ---------- Сводки ----------
TIMEZONE = "Europe/Chisinau"
DAILY_SUMMARY_HOUR = int(os.getenv("DAILY_SUMMARY_HOUR", 10))  # сводка в 10:00 по Кишинёву
FULL_SCRAPE_AT = (9, 52)          # полный сбор раз в сутки: начать в 9:52, чтобы к 10:00 закончить
MISSES_TO_REMOVE = 1              # полный сбор раз в сутки: нет объявления — значит снято
HISTORY_DAYS_EXPORT = 730        # сколько дней истории отдавать в веб-панель
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "")

# ---------- Telegram ----------
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
