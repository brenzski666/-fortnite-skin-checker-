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
  /locker                  how to check your own account's locker
  /locker <code>           show all skins on that Epic account
  Renegade Raider          check a skin
  /shop                    outfits in today's Item Shop
  /watch Renegade Raider   get a message when it is in the shop

Locker login never asks for your Epic password. You sign in on
epicgames.com yourself and paste a one-time authorization code.
Only ever check accounts that are yours. The bot reads the locker
once, does not save the Epic token, and ends the Epic session.
Optional: set ALLOWED_TELEGRAM_USER_ID to your Telegram user ID
(send the bot /myid) so only you can use /locker.
"""

import base64
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FORTNITE_API = "https://fortnite-api.com/v2"
# Remove any spaces/newlines that sneaked in while pasting the token.
TOKEN = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
WATCH_FILE = os.environ.get("WATCH_FILE", "watchlist.json")
ALLOWED_USER_ID = os.environ.get("ALLOWED_TELEGRAM_USER_ID", "").strip()

# Epic's public Fortnite PC game client (embedded in the game, not a
# user secret). Used only to exchange the one-time code the account
# owner pastes after signing in on epicgames.com.
EPIC_CLIENT_ID = "ec684b8c687f479fadea3cb2ad83f5c6"
EPIC_CLIENT_SECRET = "e1f31c211f28413186262d37a13fc84d"
EPIC_AUTH_CODE_URL = (
    "https://www.epicgames.com/id/api/redirect"
    f"?clientId={EPIC_CLIENT_ID}&responseType=code"
)
EPIC_TOKEN_URL = (
    "https://account-public-service-prod.ol.epicgames.com"
    "/account/api/oauth/token"
)
EPIC_PROFILE_URL = (
    "https://fortnite-public-service-prod11.ol.epicgames.com"
    "/fortnite/api/game/v2/profile/{account_id}/client/QueryProfile"
)
HELP = (
    "Tap a button below, or send a skin name like: Renegade Raider\n\n"
    "/locker - check all the skins on your own Epic account\n"
    "/shop - outfits in today's Item Shop\n"
    "/watch <skin> - I message you when it's in the shop"
)

BUTTON_CONNECT = "🔗 Connect account"
BUTTON_LOCKER = "🎒 My locker"
BUTTON_ACCOUNTS = "👥 Accounts checked"
BUTTON_SHOP = "🛍️ Today's shop"
BUTTON_WATCH = "👀 Watch a skin"
BUTTON_HELP = "❓ Help"
KEYBOARD = {
    "keyboard": [
        [{"text": BUTTON_CONNECT}, {"text": BUTTON_LOCKER}],
        [{"text": BUTTON_ACCOUNTS}, {"text": BUTTON_SHOP}],
        [{"text": BUTTON_WATCH}, {"text": BUTTON_HELP}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}
# Inline URL button: one tap opens Epic's sign-in/code page.
CONNECT_INLINE = {
    "inline_keyboard": [
        [{"text": "1️⃣ Sign in to Epic", "url": "https://accounts.epicgames.com/login"}],
        [{"text": "2️⃣ Get my code", "url": EPIC_AUTH_CODE_URL}],
    ]
}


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


_cosmetics_cache = None
_checked_accounts = {}  # chat_id -> [summary lines], no tokens kept
_last_locker = {}  # chat_id -> [message texts] from the last check
_pending = {}  # chat_id -> "code" or "watch", what the next message is


def cosmetics_by_id():
    """{lowercase cosmetic id: cosmetic} for naming locker items."""
    global _cosmetics_cache
    if _cosmetics_cache is None:
        data = get_json(f"{FORTNITE_API}/cosmetics/br", timeout=60).get("data", [])
        _cosmetics_cache = {c["id"].lower(): c for c in data if c.get("id")}
    return _cosmetics_cache


def extract_auth_code(text):
    """Accept a bare code, the JSON Epic shows, or a pasted URL."""
    text = (text or "").strip()
    match = re.search(r'"authorizationCode"\s*:\s*"([A-Za-z0-9]+)"', text)
    if match:
        return match.group(1)
    match = re.search(r"[?&]code=([A-Za-z0-9]+)", text)
    if match:
        return match.group(1)
    return text.split()[0] if text.split() else ""


def epic_exchange_code(code):
    basic = base64.b64encode(
        f"{EPIC_CLIENT_ID}:{EPIC_CLIENT_SECRET}".encode()
    ).decode()
    body = urllib.parse.urlencode(
        {"grant_type": "authorization_code", "code": code}
    ).encode()
    req = urllib.request.Request(
        EPIC_TOKEN_URL,
        data=body,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "fortnite-skin-checker/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def epic_query_profile(access_token, account_id, profile_id):
    url = (
        EPIC_PROFILE_URL.format(account_id=account_id)
        + f"?profileId={profile_id}&rvn=-1"
    )
    req = urllib.request.Request(
        url,
        data=b"{}",
        headers={
            "Authorization": f"bearer {access_token}",
            "Content-Type": "application/json",
            "User-Agent": "fortnite-skin-checker/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def epic_kill_session(access_token):
    try:
        req = urllib.request.Request(
            "https://account-public-service-prod.ol.epicgames.com"
            f"/account/api/oauth/sessions/kill/{access_token}",
            method="DELETE",
            headers={"Authorization": f"bearer {access_token}"},
        )
        urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


def profile_items(profile_response):
    try:
        return profile_response["profileChanges"][0]["profile"]["items"]
    except Exception:
        return {}


RARITY_ORDER = {
    "mythic": 0, "exotic": 1, "legendary": 2, "icon": 3,
    "marvel": 3, "dc": 3, "starwars": 3, "gaminglegends": 3,
    "epic": 4, "rare": 5, "uncommon": 6, "common": 7,
}
TYPE_LABELS = [
    ("outfit", "Skins"), ("backpack", "Back blings"),
    ("pickaxe", "Pickaxes"), ("emote", "Emotes"),
    ("glider", "Gliders"), ("wrap", "Wraps"),
    ("loadingscreen", "Loading screens"), ("music", "Music"),
    ("contrail", "Contrails"), ("spray", "Sprays"),
    ("emoji", "Emojis"), ("toy", "Toys"), ("pet", "Pets"),
    ("petcarrier", "Pet carriers"), ("sidekick", "Sidekicks"),
    ("shoe", "Kicks"), ("aura", "Auras"), ("banner", "Banners"),
]


def summarise_locker(display_name, athena, common_core):
    """Return (summary_text, [skin names rarest first], counts dict)."""
    catalog = {}
    try:
        catalog = cosmetics_by_id()
    except Exception:
        pass

    by_type = {}
    for item in profile_items(athena).values():
        template = item.get("templateId", "")
        if ":" not in template:
            continue
        cosmetic_id = template.split(":", 1)[1]
        cosmetic = catalog.get(cosmetic_id.lower())
        if cosmetic:
            kind = (cosmetic.get("type") or {}).get("value", "other")
            name = cosmetic.get("name") or cosmetic_id
            rarity = (cosmetic.get("rarity") or {}).get("value", "")
        elif template.startswith("AthenaCharacter:"):
            kind, name, rarity = "outfit", cosmetic_id, ""
        else:
            continue
        by_type.setdefault(kind, []).append((RARITY_ORDER.get(rarity, 9), name))

    vbucks = 0
    for item in profile_items(common_core).values():
        if item.get("templateId", "").startswith("Currency:Mtx"):
            vbucks += item.get("quantity", 0) or 0

    skins = [name for _, name in sorted(by_type.get("outfit", []))]
    counts = {kind: len(items) for kind, items in by_type.items()}

    lines = [f"🎮 {display_name}"]
    if vbucks:
        lines.append(f"V-Bucks: {vbucks:,}")
    for kind, label in TYPE_LABELS:
        if counts.get(kind):
            lines.append(f"{label}: {counts[kind]}")
    other = sum(
        n for kind, n in counts.items()
        if kind not in dict(TYPE_LABELS)
    )
    if other:
        lines.append(f"Other cosmetics: {other}")
    return "\n".join(lines), skins, counts


def chunk_lines(header, lines, limit=3500):
    messages, current = [], header
    for line in lines:
        if len(current) + len(line) + 1 > limit:
            messages.append(current)
            current = line
        else:
            current += "\n" + line
    if current:
        messages.append(current)
    return messages


def locker_messages(chat_id, code, user_id=None):
    """Check one Epic account. Returns a list of message texts."""
    if ALLOWED_USER_ID and str(user_id or chat_id) != ALLOWED_USER_ID:
        return ["This bot is private — only its owner can check lockers."]
    code = extract_auth_code(code)
    if not code:
        return [locker_help()]
    try:
        session = epic_exchange_code(code)
    except Exception:
        return [
            "That code didn't work — they expire fast and only work once.\n"
            "Get a fresh one and send it straight away:\n" + EPIC_AUTH_CODE_URL
        ]
    access_token = session.get("access_token", "")
    account_id = session.get("account_id", "")
    display_name = session.get("displayName") or "Epic account"
    try:
        athena = epic_query_profile(access_token, account_id, "athena")
        try:
            common_core = epic_query_profile(
                access_token, account_id, "common_core"
            )
        except Exception:
            common_core = {}
    except Exception:
        return ["Epic wouldn't let me read that locker. Try a fresh code."]
    finally:
        if access_token:
            epic_kill_session(access_token)

    summary, skins, counts = summarise_locker(display_name, athena, common_core)
    _checked_accounts.setdefault(str(chat_id), []).append(
        f"{display_name} — {counts.get('outfit', 0)} skins"
    )
    if not skins:
        messages = [summary + "\n\nNo skins found on this account."]
    else:
        messages = chunk_lines(summary + f"\n\nAll {len(skins)} skins:", skins)
    _last_locker[str(chat_id)] = messages
    return messages


def locker_help():
    return (
        "Check your own account's locker — never send your password.\n\n"
        "1. Tap 1️⃣ Sign in to Epic below and sign in\n"
        "2. Come back here and tap 2️⃣ Get my code\n"
        "3. Copy the long authorizationCode it shows "
        "(if it says null, you're not signed in yet — do step 1)\n"
        "4. Paste the code here fast — just the code on its own\n\n"
        "The code expires in a few minutes and works once. "
        "I read the locker once, don't save your login, and end the "
        "Epic session. Tap Connect account again for each account."
    )


def handle_text(chat_id, text, user_id=None):
    """Return (text, photo) or a list of (text, photo) replies."""
    text = (text or "").strip()
    if not text:
        return HELP, None

    # Buttons send their label as a message.
    if text == BUTTON_CONNECT:
        _pending[str(chat_id)] = "code"
        return locker_help(), None, CONNECT_INLINE
    if text == BUTTON_LOCKER:
        last = _last_locker.get(str(chat_id))
        if last:
            return [(msg, None) for msg in last]
        _pending[str(chat_id)] = "code"
        return (
            "No locker checked yet.\n\n" + locker_help(),
            None,
            CONNECT_INLINE,
        )
    if text == BUTTON_ACCOUNTS:
        checked = _checked_accounts.get(str(chat_id), [])
        if not checked:
            return "No accounts checked yet. Tap 🔗 Connect account.", None
        return "Accounts checked:\n" + "\n".join(checked), None
    if text == BUTTON_SHOP:
        text = "/shop"
    elif text == BUTTON_WATCH:
        _pending[str(chat_id)] = "watch"
        return "Send me the skin name to watch, like: Renegade Raider", None
    elif text == BUTTON_HELP:
        return HELP, None

    # A message we asked for: an Epic code or a skin to watch.
    pending = _pending.pop(str(chat_id), None)
    if pending == "code" and not text.startswith("/"):
        return [(msg, None) for msg in locker_messages(chat_id, text, user_id)]
    if pending == "watch" and not text.startswith("/"):
        text = "/watch " + text

    parts = text.split(maxsplit=1)
    command = parts[0].lower().split("@")[0]
    argument = parts[1].strip() if len(parts) > 1 else ""

    if command in ("/start", "/help"):
        return "Fortnite Skin Checker\n\n" + HELP, None

    if command == "/myid":
        return f"Your Telegram user ID is {user_id or chat_id}", None

    if command == "/locker":
        if not argument:
            _pending[str(chat_id)] = "code"
            return locker_help(), None, CONNECT_INLINE
        return [(msg, None) for msg in locker_messages(chat_id, argument, user_id)]

    if command == "/accounts":
        checked = _checked_accounts.get(str(chat_id), [])
        if not checked:
            return "No accounts checked yet. Send /locker to start.", None
        return "Accounts checked:\n" + "\n".join(checked), None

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


def send_reply(chat_id, text, photo=None, markup=None):
    markup = markup or KEYBOARD
    if photo:
        try:
            telegram(
                "sendPhoto",
                {
                    "chat_id": chat_id,
                    "photo": photo,
                    "caption": text[:1024],
                    "reply_markup": markup,
                },
            )
            return
        except Exception:
            pass  # fall back to plain text below
    telegram(
        "sendMessage",
        {"chat_id": chat_id, "text": text[:4096], "reply_markup": markup},
    )


def handle_update(update):
    message = update.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    if chat_id is None or "text" not in message:
        return
    user_id = (message.get("from") or {}).get("id")
    was_code = _pending.get(str(chat_id)) == "code" and not message[
        "text"
    ].strip().startswith("/")
    replies = handle_text(chat_id, message["text"], user_id)
    if isinstance(replies, tuple):
        replies = [replies]
    # Best effort: remove the message containing a one-time Epic code.
    if (
        was_code or message["text"].strip().lower().startswith("/locker ")
    ) and message.get("message_id"):
        try:
            telegram(
                "deleteMessage",
                {"chat_id": chat_id, "message_id": message["message_id"]},
            )
        except Exception:
            pass
    for reply in replies:
        text, photo = reply[0], reply[1]
        markup = reply[2] if len(reply) > 2 else None
        send_reply(chat_id, text, photo, markup)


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


def set_webhook_with_retries(url):
    for attempt in range(5):
        try:
            telegram("setWebhook", {"url": url + "/webhook"})
            print("Telegram webhook set.", flush=True)
            return
        except Exception as error:
            safe = str(error).replace(TOKEN, "***") if TOKEN else str(error)
            print(f"setWebhook failed (try {attempt + 1}): {safe}", flush=True)
            time.sleep(5)
    print(
        "Could not set the Telegram webhook. Check TELEGRAM_BOT_TOKEN "
        "is the full token from @BotFather, with no spaces.",
        flush=True,
    )


def run_webhook(port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            if TOKEN:
                self.wfile.write(b"Fortnite Skin Checker bot is running.")
            else:
                self.wfile.write(
                    b"Missing TELEGRAM_BOT_TOKEN. Add it in Render "
                    b"Environment settings, then redeploy."
                )

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length)
            self.send_response(200)
            self.end_headers()
            try:
                handle_update(json.loads(body.decode("utf-8")))
            except Exception as error:
                print("Webhook error:", error, flush=True)

        def log_message(self, *args):
            pass

    print(f"Bot webhook listening on port {port}.", flush=True)
    if not TOKEN:
        print(
            "WARNING: TELEGRAM_BOT_TOKEN is not set. "
            "Add it in Render Environment settings, then redeploy.",
            flush=True,
        )
    elif public_url():
        threading.Thread(
            target=set_webhook_with_retries,
            args=(public_url(),),
            daemon=True,
        ).start()
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main():
    port = os.environ.get("PORT")
    if port:
        threading.Thread(target=watch_loop, daemon=True).start()
        run_webhook(int(port))
        return
    if not TOKEN:
        raise SystemExit(
            "Set TELEGRAM_BOT_TOKEN first (the token @BotFather gave you). "
            "Never paste it into this file."
        )
    threading.Thread(target=watch_loop, daemon=True).start()
    run_polling()


if __name__ == "__main__":
    main()
