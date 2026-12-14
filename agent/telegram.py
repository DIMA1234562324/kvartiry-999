"""Отправка сообщений и картинок в Telegram через Bot API."""
import json
import time
import urllib.error
import urllib.request
import uuid

from . import config as C

API = "https://api.telegram.org/bot{token}/{method}"


def enabled():
    return bool(C.TELEGRAM_BOT_TOKEN and C.TELEGRAM_CHAT_ID)


def _call(method, data=None, files=None):
    url = API.format(token=C.TELEGRAM_BOT_TOKEN, method=method)
    if files:
        boundary = uuid.uuid4().hex
        body = b""
        for k, v in (data or {}).items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
        for k, (fname, content) in files.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fname}\"\r\n"
                     f"Content-Type: image/png\r\n\r\n").encode() + content + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    else:
        req = urllib.request.Request(url, data=json.dumps(data or {}).encode(), headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = e.read().decode(errors="replace")
            if e.code == 429:                       # слишком часто — ждём, сколько просит Telegram
                time.sleep(json.loads(err).get("parameters", {}).get("retry_after", 5) + 1)
                continue
            raise RuntimeError(f"Telegram {method}: {e.code} {err}") from None
    raise RuntimeError(f"Telegram {method}: не удалось отправить")


ERRORS = []   # ошибки отправки за запуск; сам запуск из-за них не прерываем


def _safe(method, data, files=None):
    try:
        _call(method, data, files)
    except Exception as e:  # noqa: BLE001
        ERRORS.append(str(e))
        print(f"!! Telegram {method}: {e}", flush=True)
    time.sleep(1.1)


def send_text(text, preview=False):
    if not enabled():
        print("[telegram выключен]\n" + text + "\n")
        return
    _safe("sendMessage", {"chat_id": C.TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML",
                          "link_preview_options": {"is_disabled": not preview}})


def send_photo(png, caption=""):
    if not enabled():
        print(f"[telegram выключен] картинка {len(png)} байт: {caption[:80]}")
        return
    data = {"chat_id": C.TELEGRAM_CHAT_ID}
    if caption:
        data.update(caption=caption[:1024], parse_mode="HTML")
    _safe("sendPhoto", data, files={"photo": ("chart.png", png)})
