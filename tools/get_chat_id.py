"""Узнать chat_id для Telegram.

1. Напишите своему боту любое сообщение (например, /start).
2. Запустите:  python tools/get_chat_id.py <токен бота>
"""
import json
import sys
import urllib.request

if len(sys.argv) != 2:
    sys.exit(__doc__)
url = f"https://api.telegram.org/bot{sys.argv[1]}/getUpdates"
data = json.load(urllib.request.urlopen(url, timeout=30))
chats = {}
for u in data.get("result", []):
    msg = u.get("message") or u.get("channel_post") or {}
    ch = msg.get("chat")
    if ch:
        chats[ch["id"]] = ch.get("title") or ch.get("username") or ch.get("first_name")
if not chats:
    print("Сообщений не найдено. Напишите боту /start и запустите ещё раз.")
for cid, name in chats.items():
    print(f"chat_id = {cid}   ({name})")
