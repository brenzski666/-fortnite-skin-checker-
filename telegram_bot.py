"""
Fortnite Skin Checker - Telegram bot (no extra packages needed)

1. In Telegram, open @BotFather, send /newbot, pick a name and a
   username ending in "bot". BotFather gives you a token.
2. Keep that token secret - anyone with it controls your bot.
   Do NOT paste it into the code or send it to anyone.
3. Set it as an environment variable / secret named:
       TELEGRAM_BOT_TOKEN
4. Run:  python3 telegram_bot.py

Hosting modes (automatic):
  - No PORT set  -> long polling. Good for Termux on Android,
                    a computer, or a paid always-on host.
  - PORT set     -> webhook web server. Good for Render-style hosts.
                    Also set PUBLIC_URL to your public https address,
                    e.g. https://my-bot.onrender.com

In Telegram, message your bot:
  Renegade Raider          check a skin
  /check Renegade Raider   same thing
  /shop                    outfits in today's Item Shop
  /watch Renegade Raider   get a message when it is in the shop
  /unwatch Renegade Raider stop watching it
  /mywatch                 your watch list
"""

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FORTNITE_API = "https://fortnite-api.com/v2"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
WATCH_FILE = os.environ.get("WATCH_FILE", "watchlist.json")
HELP = (
    "Send me a skin name, like:\n"
    "Renegade Raider\n\n"
    "/shop - outfits in today's Item Shop\n"
    "/watch <skin> - I message you when it's in the shop\n"
    "/unwatch <skin> - stop watching\n"
    "/mywatch - your watch list"
)


def get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "fortnite-skin-checker/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def telegram(method, payload=None, timeout=35):
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=data,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def shop_items():
    """{lowercase name: (display name, final price)} for today's shop."""
    data = get_json(f"{FORTNITE_API}/shop").get("data", {})
    found = {}
    for entry in data.get("entries", []):
        for item in entry.get("brItems", []) or []:
            if item.get("name"):
                found[item["name"].lower()] = (item["name"], entry.get("finalPrice"))
    return found


def find_skin(name):
    q = urllib.parse.quote(name)
    return get_json(
        f"{FORTNITE_API}/cosmetics/br/search?name={q}&matchMethod=contains"
    ).get("data")


def check_skin(name):
    """Return (message_text, photo_url_or_None)."""
    try:
        skin = find_skin(name)
    except Exception:
        skin = None
    if not skin:
        return f"Couldn't find a skin matching '{name}'. Check the spelling.", None

    rarity = (skin.get("rarity") or {}).get("displayValue", "Unknown rarity")
    kind = (skin.get("type") or {}).get("displayValue", "Item")
    intro = (skin.get("introduction") or {}).get("text", "")
    images = skin.get("images") or {}
    photo = images.get("featured") or images.get("icon")

    lines = [f"{skin['name']} — {rarity} {kind}"]
    if intro:
        lines.append(intro)
    try:
        in_shop = shop_items().get(skin["name"].lower())
        if in_shop:
            price = f" for {in_shop[1]} V-Bucks" if in_shop[1] else ""
            lines.append(f"YES — it's in the Item Shop today{price}.")
        else:
            lines.append("Not in today's Item Shop.")
    except Exception:
        lines.append("Couldn't check today's shop right now.")
    return "\n".join(lines), photo


def load_watches():
    try:
        with open(WATCH_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_watches(watches):
    with open(WATCH_FILE, "w", encoding="utf-8") as f:
        json.dump(watches, f)


def handle_text(chat_id, text):
    """Return (message_text, photo_url_or_None) for one incoming message."""
    text = (text or "").strip()
    if not text:
        return HELP, None

    parts = text.split(maxsplit=1)
    command = parts[0].lower().split("@")[0]
    argument = parts[1].strip() if len(parts) > 1 else ""

    if command in ("/start", "/help"):
        return "Fortnite Skin Checker\n\n" + HELP, None

    if command == "/shop":
        try:
            names = sorted(v[0] for v in shop_items().values())
        except Exception:
            return "Couldn't load today's shop right now.", None
        if not names:
            return "No outfits found in today's shop.", None
        shown = names[:40]
        extra = f"\n…and {len(names) - 40} more." if len(names) > 40 else ""
        return "In today's Item Shop:\n" + "\n".join(shown) + extra, None

    if command in ("/watch", "/unwatch"):
        if not argument:
            return f"Use it like: {command} Renegade Raider", None
        try:
            skin = find_skin(argument)
        except Exception:
            skin = None
        if not skin:
            return f"Couldn't find a skin matching '{argument}'.", None
        watches = load_watches()
        mine = watches.setdefault(str(chat_id), [])
        if command == "/watch":
            if skin["name"] not in mine:
                mine.append(skin["name"])
                save_watches(watches)
            return f"Watching {skin['name']}. I'll message you when it's in the shop.", None
        if skin["name"] in mine:
            mine.remove(skin["name"])
            save_watches(watches)
        return f"Stopped watching {skin['name']}.", None

    if command == "/mywatch":
        mine = load_watches().get(str(chat_id), [])
        return ("You're watching:\n" + "\n".join(mine)) if mine else "You're not watching any skins yet. Try /watch Renegade Raider", None

    if command == "/check":
        if not argument:
            return "Use it like: /check Renegade Raider", None
        return check_skin(argument)

    # Anything else is treated as a skin name.
    return check_skin(text)


def send_reply(chat_id, text, photo=None):
    if photo:
        try:
            telegram("sendPhoto", {"chat_id": chat_id, "photo": photo, "caption": text[:1024]})
            return
        except Exception:
            pass  # fall back to plain text below
    telegram("sendMessage", {"chat_id": chat_id, "text": text[:4096]})


def handle_update(update):
    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if chat_id is None or "text" not in message:
        return
    text, photo = handle_text(chat_id, message["text"])
    send_reply(chat_id, text, photo)


def check_watches():
    watches = load_watches()
    if not watches:
        return
    try:
        in_shop = shop_items()
    except Exception:
        return
    # Only alert once per skin per day, not every check.
    today = time.strftime("%Y-%m-%d", time.gmtime())
    alerted_file = WATCH_FILE + ".alerted.json"
    try:
        with open(alerted_file, encoding="utf-8") as f:
            alerted = json.load(f)
    except Exception:
        alerted = {}
    changed = False
    for chat_id, names in watches.items():
        for name in names:
            hit = in_shop.get(name.lower())
            key = f"{chat_id}:{name.lower()}"
            if hit and alerted.get(key) != today:
                price = f" for {hit[1]} V-Bucks" if hit[1] else ""
                try:
                    send_reply(chat_id, f"{hit[0]} is in the Item Shop today{price}!")
                    alerted[key] = today
                    changed = True
                except Exception:
                    pass
    if changed:
        with open(alerted_file, "w", encoding="utf-8") as f:
            json.dump(alerted, f)


def watch_loop():
    while True:
        check_watches()
        time.sleep(6 * 60 * 60)  # every 6 hours


def run_polling():
    telegram("deleteWebhook", {"drop_pending_updates": False})
    offset = None
    print("Bot is running. Message it in Telegram. Ctrl+C to stop.")
    while True:
        try:
            payload = {"timeout": 30}
            if offset is not None:
                payload["offset"] = offset
            result = telegram("getUpdates", payload)
            for update in result.get("result", []):
                offset = update["update_id"] + 1
                handle_update(update)
        except KeyboardInterrupt:
            break
        except Exception as error:
            print("Retrying after error:", error)
            time.sleep(5)


def public_url():
    # Render provides RENDER_EXTERNAL_URL automatically.
    return (
        os.environ.get("PUBLIC_URL")
        or os.environ.get("RENDER_EXTERNAL_URL")
        or ""
    ).rstrip("/")


def run_webhook(port):
    url = public_url()
    if url:
        telegram("setWebhook", {"url": url + "/webhook"})

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Fortnite Skin Checker bot is running.")

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            self.send_response(200)
            self.end_headers()
            try:
                handle_update(json.loads(body.decode("utf-8")))
            except Exception as error:
                print("Webhook error:", error)

        def log_message(self, *args):
            pass

    print(f"Bot webhook listening on port {port}.")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main():
    if not TOKEN:
        raise SystemExit(
            "Set TELEGRAM_BOT_TOKEN first (the token @BotFather gave you). "
            "Never paste it into this file."
        )
    threading.Thread(target=watch_loop, daemon=True).start()
    port = os.environ.get("PORT")
    if port:
        run_webhook(int(port))
    else:
        run_polling()


if __name__ == "__main__":
    main()
