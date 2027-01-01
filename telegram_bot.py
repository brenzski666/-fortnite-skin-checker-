"""
Brenzski CheckBot (@brenzski_checkbot) - Fortnite locker checker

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
BOT_NAME = "Brenzski CheckBot"
BOT_HANDLE = "@brenzski_checkbot"
HELP = (
    "🔎 Check account — see every skin on your Epic account\n"
    "🎒 My locker — your last locker picture\n"
    "👤 My accounts — accounts you've checked\n"
    "🛍️ Item shop — today's shop\n"
    "👀 Watch a skin — alert when it's in the shop\n\n"
    "Or send a skin name, like: Renegade Raider"
)
SETTINGS = (
    "⚙️ Settings\n\n"
    "🔒 Only check accounts that are yours\n"
    "🔑 Login uses a one-time Epic code — never your password\n"
    "🗑️ Your Epic login isn't saved, and the session ends after each check\n"
    "🎒 Locker pictures show skins rarest first\n\n"
    f"{BOT_HANDLE}"
)

BUTTON_CONNECT = "🔎 Check account"
BUTTON_LOCKER = "🎒 My locker"
BUTTON_ACCOUNTS = "👤 My accounts"
BUTTON_SHOP = "🛍️ Item shop"
BUTTON_WATCH = "👀 Watch a skin"
BUTTON_HELP = "⚙️ Settings"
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
_last_locker = {}  # chat_id -> reply tuples from the last check
_locker_result = {}  # chat_id -> replies from the check just run, or None
_pending = {}  # chat_id -> "code" or "watch", what the next message is
_settings = {}  # chat_id -> {hide_date, zip, categories}
_check_counts = {}  # display name -> times checked here


def user_settings(chat_id):
    return _settings.setdefault(
        str(chat_id),
        {"hide_date": False, "zip": True, "categories": True},
    )


def main_menu():
    return {
        "inline_keyboard": [
            [{"text": "🔎 Check account", "callback_data": "check"}],
            [
                {"text": "🎒 My locker", "callback_data": "locker"},
                {"text": "👤 Profile", "callback_data": "profile"},
            ],
            [
                {"text": "🛍️ Item shop", "callback_data": "shop"},
                {"text": "👀 Watch a skin", "callback_data": "watch"},
            ],
            [{"text": "⚙️ Settings", "callback_data": "settings"}],
        ]
    }


def settings_menu(chat_id):
    s = user_settings(chat_id)
    def mark(value):
        return "✅" if value else "❌"
    return {
        "inline_keyboard": [
            [{"text": f"{mark(not s['hide_date'])} Show date on picture", "callback_data": "set:hide_date"}],
            [{"text": f"{mark(s['categories'])} Pictures for every item type", "callback_data": "set:categories"}],
            [{"text": f"{mark(s['zip'])} All pictures in a ZIP", "callback_data": "set:zip"}],
            [{"text": "⬅️ Back", "callback_data": "menu"}],
        ]
    }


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


# Fortnite Switch client: the one Epic allows device-code sign-in for.
EPIC_SWITCH_CLIENT_ID = "98f7e42c2e3a4f86a74eb43fbb41ed39"
EPIC_SWITCH_CLIENT_SECRET = "0a2449a2-001a-451e-afec-3e812901c4d7"
EPIC_DEVICE_AUTH_URL = (
    "https://account-public-service-prod.ol.epicgames.com"
    "/account/api/oauth/deviceAuthorization"
)


def _epic_form(url, fields, authorization):
    req = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(fields).encode(),
        headers={
            "Authorization": authorization,
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "fortnite-skin-checker/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def epic_device_login_start():
    """Start Epic device sign-in. Returns (device_code, user_code, link)."""
    basic = base64.b64encode(
        f"{EPIC_SWITCH_CLIENT_ID}:{EPIC_SWITCH_CLIENT_SECRET}".encode()
    ).decode()
    client = _epic_form(
        EPIC_TOKEN_URL, {"grant_type": "client_credentials"}, f"Basic {basic}"
    )
    device = _epic_form(
        EPIC_DEVICE_AUTH_URL,
        {"prompt": "login"},
        f"bearer {client['access_token']}",
    )
    user_code = device["user_code"]
    link = f"https://www.epicgames.com/id/activate?userCode={user_code}"
    return device["device_code"], user_code, link


def epic_device_login_poll(device_code, timeout=600):
    """Wait for the user to approve on Epic's site. Returns a session."""
    basic = base64.b64encode(
        f"{EPIC_SWITCH_CLIENT_ID}:{EPIC_SWITCH_CLIENT_SECRET}".encode()
    ).decode()
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(5)
        try:
            return _epic_form(
                EPIC_TOKEN_URL,
                {"grant_type": "device_code", "device_code": device_code},
                f"Basic {basic}",
            )
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            if "authorization_pending" in body or "slow_down" in body:
                continue
            raise
    raise TimeoutError("device login timed out")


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


def summarise_locker(display_name, athena, common_core, campaign=None):
    """Return (summary, [skin names], counts, [skin cosmetic dicts])."""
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
        by_type.setdefault(kind, []).append(
            (RARITY_ORDER.get(rarity, 9), name, cosmetic or {"name": name})
        )

    vbucks = 0
    for item in profile_items(common_core).values():
        if item.get("templateId", "").startswith("Currency:Mtx"):
            vbucks += item.get("quantity", 0) or 0

    outfit_items = sorted(by_type.get("outfit", []), key=lambda x: (x[0], x[1]))
    skins = [name for _, name, _ in outfit_items]
    skin_details = [cosmetic for _, _, cosmetic in outfit_items]
    counts = {kind: len(items) for kind, items in by_type.items()}

    attrs = {}
    try:
        attrs = athena["profileChanges"][0]["profile"]["stats"]["attributes"]
    except Exception:
        pass
    lines = [f"👤 Account: {display_name}"]
    level = attrs.get("accountLevel") or attrs.get("level")
    if level:
        lines.append(f"⭐ Account level: {level}")
    if attrs.get("season_num"):
        lines.append(f"🏆 Season: {attrs['season_num']}")
    lines.append(f"🎒 Skins: {counts.get('outfit', 0)}")
    if vbucks:
        lines.append(f"💰 V-Bucks: {vbucks:,}")
    for kind, label in TYPE_LABELS:
        if kind != "outfit" and counts.get(kind):
            lines.append(f"• {label}: {counts[kind]}")
    other = sum(
        n for kind, n in counts.items()
        if kind not in dict(TYPE_LABELS)
    )
    if other:
        lines.append(f"• Other cosmetics: {other}")
    # Save the World, if the account has it.
    if campaign:
        try:
            c_attrs = campaign["profileChanges"][0]["profile"]["stats"]["attributes"]
            c_items = profile_items(campaign)
            founder = any("founder" in (i.get("templateId", "").lower()) for i in c_items.values())
            stw = []
            if c_attrs.get("level"):
                stw.append(f"level {c_attrs['level']}")
            if founder:
                stw.append("Founder's Pack ✅")
            if stw:
                lines.append("🧟 Save the World: " + ", ".join(stw))
        except Exception:
            pass
    lines.append(f"📅 Checked: {time.strftime('%d %B %Y', time.gmtime())}")
    lines.append(BOT_HANDLE)
    by_type_details = {
        kind: [c for _, _, c in sorted(items, key=lambda x: (x[0], x[1]))]
        for kind, items in by_type.items()
    }
    return "\n".join(lines), skins, counts, skin_details, by_type_details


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


RARITY_COLORS = {
    "mythic": (255, 190, 40), "exotic": (0, 200, 220),
    "legendary": (222, 130, 30), "icon": (0, 170, 190),
    "marvel": (190, 30, 40), "dc": (40, 70, 160),
    "starwars": (30, 60, 120), "gaminglegends": (90, 60, 180),
    "epic": (150, 60, 210), "rare": (40, 130, 220),
    "uncommon": (70, 170, 70), "common": (140, 140, 140),
    "slurp": (0, 200, 200), "frozen": (140, 210, 255),
    "lava": (230, 90, 20), "dark": (90, 40, 130),
    "shadow": (70, 70, 90),
}
_icon_cache = {}


def _download_icon(url):
    if url in _icon_cache:
        return _icon_cache[url]
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "fortnite-skin-checker/1.0"}
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            data = r.read()
    except Exception:
        data = None
    _icon_cache[url] = data
    return data


def _hex_rgb(value):
    value = (value or "").lstrip("#")
    if len(value) >= 6:
        try:
            return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return None


def make_locker_image(display_name, skin_details, label="Skins", show_date=True):
    """Raika-style locker poster: gradient rarity tiles, count header,
    submitted-by footer."""
    import io
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image, ImageDraw, ImageFont

    count = len(skin_details)
    cols = 31 if count > 300 else 20 if count > 100 else 12
    tile, header_h, footer_h = 96, 104, 112
    rows = (count + cols - 1) // cols
    width = cols * tile
    img = Image.new(
        "RGB", (width, header_h + rows * tile + footer_h), (5, 5, 8)
    )
    draw = ImageDraw.Draw(img)

    font_path = "/tmp/locker_font.ttf"
    if not os.path.exists(font_path):
        try:
            req = urllib.request.Request(
                "https://github.com/google/fonts/raw/main/ofl/oswald/"
                "Oswald%5Bwght%5D.ttf",
                headers={"User-Agent": "fortnite-skin-checker/1.0"},
            )
            with urllib.request.urlopen(req, timeout=20) as r:
                with open(font_path, "wb") as f:
                    f.write(r.read())
        except Exception:
            pass

    def font(size):
        # Bold condensed, like the writing on Raika's posters.
        try:
            loaded = ImageFont.truetype(font_path, size)
            try:
                loaded.set_variation_by_axes([700])
            except Exception:
                pass
            return loaded
        except Exception:
            try:
                return ImageFont.load_default(size=size)
            except Exception:
                return ImageFont.load_default()

    # Header: big count, label underneath, like Raika's poster.
    draw.text((70, 8), f"{count}", fill=(255, 255, 255), font=font(52))
    draw.text((72, 64), label, fill=(235, 235, 235), font=font(28))
    draw.line([(58, 10), (58, 94)], fill=(120, 120, 130), width=3)
    # Simple shirt glyph left of the count.
    draw.polygon(
        [(14, 34), (30, 20), (42, 20), (54, 34), (46, 44),
         (46, 78), (22, 78), (22, 44)],
        fill=(240, 240, 240),
    )

    urls = []
    for cosmetic in skin_details:
        images = cosmetic.get("images") or {}
        urls.append(images.get("smallIcon") or images.get("icon"))
    with ThreadPoolExecutor(max_workers=32) as pool:
        icons = list(pool.map(lambda u: _download_icon(u) if u else None, urls))

    # One gradient strip per colour pair, reused across tiles.
    gradients = {}

    def gradient(top, bottom):
        key = (top, bottom)
        if key not in gradients:
            strip = Image.new("RGB", (1, tile))
            for y in range(tile):
                f = y / max(tile - 1, 1)
                strip.putpixel((0, y), tuple(
                    int(top[i] + (bottom[i] - top[i]) * f) for i in range(3)
                ))
            gradients[key] = strip.resize((tile, tile))
        return gradients[key]

    for index, cosmetic in enumerate(skin_details):
        x = (index % cols) * tile
        y = header_h + (index // cols) * tile
        series = cosmetic.get("series") or {}
        colours = [_hex_rgb(c) for c in (series.get("colors") or [])]
        colours = [c for c in colours if c]
        if len(colours) >= 2:
            top, bottom = colours[0], colours[-1]
        else:
            rarity = ((cosmetic.get("rarity") or {}).get("value") or "").lower()
            base = RARITY_COLORS.get(rarity, (90, 90, 100))
            top = tuple(min(255, int(c * 1.35) + 25) for c in base)
            bottom = tuple(int(c * 0.45) for c in base)
        img.paste(gradient(top, bottom), (x, y))

        if icons[index]:
            try:
                icon = Image.open(io.BytesIO(icons[index])).convert("RGBA")
                icon.thumbnail((tile, tile))
                img.paste(
                    icon,
                    (x + (tile - icon.width) // 2, y + tile - icon.height),
                    icon,
                )
            except Exception:
                pass

        # Name bottom-left, white with shadow, shrinking to fit.
        name = (cosmetic.get("name") or "?").upper()
        size = 16
        while size > 8 and draw.textlength(name, font=font(size)) > tile - 6:
            size -= 1
        draw.text(
            (x + 4, y + tile - size - 5), name,
            fill=(255, 255, 255), font=font(size),
            stroke_width=2, stroke_fill=(0, 0, 0),
        )

    # Footer: date, submitted by, handle.
    footer_y = header_h + rows * tile
    lines = []
    if show_date:
        lines.append(time.strftime("%d %B %Y", time.gmtime()))
    lines.append(f"Submitted By: {display_name}")
    lines.append(BOT_HANDLE)
    draw.multiline_text(
        (16, footer_y + 10), "\n".join(lines),
        fill=(255, 255, 255), font=font(24), spacing=4,
    )

    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def locker_messages(chat_id, code, user_id=None):
    """Check one Epic account. Returns a list of message texts."""
    _locker_result[str(chat_id)] = None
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
    return locker_from_session(chat_id, session)


def epic_exchange_session(session):
    """Swap a device-login (Switch) session for a Fortnite PC session,
    which is the one allowed to read the locker profile."""
    try:
        req = urllib.request.Request(
            "https://account-public-service-prod.ol.epicgames.com"
            "/account/api/oauth/exchange",
            headers={
                "Authorization": f"bearer {session['access_token']}",
                "User-Agent": "fortnite-skin-checker/1.0",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            code = json.loads(r.read().decode("utf-8"))["code"]
        basic = base64.b64encode(
            f"{EPIC_CLIENT_ID}:{EPIC_CLIENT_SECRET}".encode()
        ).decode()
        return _epic_form(
            EPIC_TOKEN_URL,
            {"grant_type": "exchange_code", "exchange_code": code},
            f"Basic {basic}",
        )
    except Exception as error:
        print("Session exchange failed, using original:", error, flush=True)
        return session


def locker_from_session(chat_id, session, progress=None, on_picture=None):
    session = epic_exchange_session(session)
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
        try:
            campaign = epic_query_profile(access_token, account_id, "campaign")
        except Exception:
            campaign = None
    except Exception:
        return ["Epic wouldn't let me read that locker. Try a fresh code."]
    finally:
        if access_token:
            epic_kill_session(access_token)

    summary, skins, counts, skin_details, by_type = summarise_locker(
        display_name, athena, common_core, campaign
    )
    _check_counts[display_name] = _check_counts.get(display_name, 0) + 1
    summary += f"\n🔁 Checked here: {_check_counts[display_name]} time(s)"
    _checked_accounts.setdefault(str(chat_id), []).append(
        f"{display_name} — {counts.get('outfit', 0)} skins"
    )
    if not skins:
        if progress:
            progress(summary + "\n\nNo skins found on this account.")
        messages = [summary + "\n\nNo skins found on this account."]
        _last_locker[str(chat_id)] = [(messages[0], None)]
        return messages

    messages = chunk_lines(summary + f"\n\nAll {len(skins)} skins:", skins)
    if progress:
        progress(summary + "\n\n🎨 Making your locker pictures…")
    replies = [(summary, None)]
    settings = user_settings(chat_id)
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", display_name)
    try:
        categories = [("outfit", "Skins")]
        if settings["categories"]:
            categories += [
                ("backpack", "Back blings"), ("pickaxe", "Pickaxes"),
                ("emote", "Emotes"), ("glider", "Gliders"),
                ("wrap", "Wraps"),
            ]
        pictures = []
        for kind, label in categories:
            details = by_type.get(kind) or []
            if not details:
                continue
            image = make_locker_image(
                display_name, details, label,
                show_date=not settings["hide_date"],
            )
            filename = f"{safe_name}_{label.replace(' ', '_').lower()}.jpg"
            pictures.append((filename, image))
            reply = (
                f"🎒 {display_name} — {len(details)} {label.lower()}\n{BOT_HANDLE}",
                None, None, image, filename,
            )
            replies.append(reply)
            if on_picture:
                on_picture(reply)
        if settings["zip"] and len(pictures) > 1:
            import io
            import zipfile

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                for filename, image in pictures:
                    zf.writestr(filename, image)
            reply = (
                f"📦 All locker pictures — {display_name}",
                None, None, buffer.getvalue(), f"{safe_name}_locker.zip",
            )
            replies.append(reply)
            if on_picture:
                on_picture(reply)
        top = ", ".join(skins[:10])
        replies.append(
            (
                "📝 Description\n"
                f"{display_name} | {len(skins)} skins | "
                f"{counts.get('backpack', 0)} back blings | "
                f"{counts.get('pickaxe', 0)} pickaxes | "
                f"{counts.get('emote', 0)} emotes\n"
                f"Top skins: {top}\n{BOT_HANDLE}",
                None,
            )
        )
    except Exception as error:
        print("Locker image failed:", error, flush=True)
        replies = [(msg, None) for msg in messages]
    _last_locker[str(chat_id)] = replies
    _locker_result[str(chat_id)] = replies
    return messages


def locker_replies(chat_id, code, user_id=None):
    """Reply tuples for a locker check, including the grid image."""
    messages = locker_messages(chat_id, code, user_id)
    result = _locker_result.get(str(chat_id))
    if result:
        return result
    return [(msg, None) for msg in messages]


def _device_login_thread(chat_id, device_code, user_id):
    try:
        session = epic_device_login_poll(device_code)
    except Exception:
        send_reply(
            chat_id,
            "That login link expired or was cancelled.\n"
            "Tap 🔎 Check account to get a new one.",
            None,
        )
        return
    send_reply(chat_id, "✅ Logged in — checking your locker…", None)
    try:
        replies = locker_from_session(
            chat_id, session,
            progress=lambda text: send_reply(chat_id, text, None),
            on_picture=lambda reply: send_reply(
                chat_id, reply[0], None, None, reply[3], reply[4]
            ),
        )
    except Exception as error:
        import traceback

        traceback.print_exc()
        send_reply(
            chat_id,
            "Something went wrong reading your locker. "
            "Tap 🔎 Check account and try again.",
            None,
        )
        return
    # Summary and pictures already sent as they were made.
    for reply in [r for r in replies[1:] if len(r) <= 2]:
        send_reply(
            chat_id, reply[0], reply[1],
            reply[2] if len(reply) > 2 else None,
            reply[3] if len(reply) > 3 else None,
            reply[4] if len(reply) > 4 else None,
        )


def start_device_login(chat_id, user_id=None):
    if ALLOWED_USER_ID and str(user_id or chat_id) != ALLOWED_USER_ID:
        return [("This bot is private — only its owner can check lockers.", None)]
    try:
        device_code, user_code, link = epic_device_login_start()
    except Exception as error:
        print("Device login start failed:", error, flush=True)
        _pending[str(chat_id)] = "code"
        return [(locker_help(), None, CONNECT_INLINE)]
    threading.Thread(
        target=_device_login_thread,
        args=(chat_id, device_code, user_id),
        daemon=True,
    ).start()
    text = (
        "🔗 Open the link to log in to your profile\n"
        f"{link}\n\n"
        "Sign in on Epic and approve — I'll check your locker "
        "automatically. The link works for 10 minutes."
    )
    inline = {"inline_keyboard": [[{"text": "🔗 Log in to Epic", "url": link}]]}
    return [(text, None, inline)]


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
        return start_device_login(chat_id, user_id)
    if text == BUTTON_LOCKER:
        last = _last_locker.get(str(chat_id))
        if last:
            return list(last)
        return [("No locker checked yet.", None)] + start_device_login(
            chat_id, user_id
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
        return SETTINGS, None, settings_menu(chat_id)

    # A message we asked for: an Epic code or a skin to watch.
    pending = _pending.pop(str(chat_id), None)
    if pending == "code" and not text.startswith("/"):
        return locker_replies(chat_id, text, user_id)
    if pending == "watch" and not text.startswith("/"):
        text = "/watch " + text

    parts = text.split(maxsplit=1)
    command = parts[0].lower().split("@")[0]
    argument = parts[1].strip() if len(parts) > 1 else ""

    if command in ("/start", "/help", "/menu"):
        return (
            "🔥 Brenzski CheckBot\n"
            "Fortnite locker checker — @brenzski_checkbot\n\n" + HELP,
            None,
            main_menu(),
        )

    if command == "/myid":
        return f"Your Telegram user ID is {user_id or chat_id}", None

    if command == "/locker":
        if not argument:
            _pending[str(chat_id)] = "code"
            return start_device_login(chat_id, user_id)
        return locker_replies(chat_id, argument, user_id)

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


def send_document(chat_id, filename, data, caption):
    boundary = "----fortnite-locker-boundary"
    parts = []
    for name, value in [
        ("chat_id", str(chat_id)),
        ("caption", caption[:1024]),
        ("reply_markup", json.dumps(KEYBOARD)),
    ]:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; "
        f'name="document"; filename="{filename}"\r\n'
        f"Content-Type: {'application/zip' if filename.endswith('.zip') else 'image/jpeg'}\r\n\r\n".encode()
        + data
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendDocument",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def send_reply(chat_id, text, photo=None, markup=None, document=None, filename=None):
    if document:
        send_document(chat_id, filename or "locker.jpg", document, text)
        return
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


def handle_callback(callback):
    chat_id = ((callback.get("message") or {}).get("chat") or {}).get("id")
    user_id = (callback.get("from") or {}).get("id")
    data = callback.get("data") or ""
    try:
        telegram("answerCallbackQuery", {"callback_query_id": callback.get("id")})
    except Exception:
        pass
    if chat_id is None:
        return
    if data.startswith("set:"):
        key = data.split(":", 1)[1]
        settings = user_settings(chat_id)
        if key in settings:
            settings[key] = not settings[key]
        replies = [(SETTINGS, None, settings_menu(chat_id))]
    elif data == "menu":
        replies = [("🔥 Brenzski CheckBot\n\n" + HELP, None, main_menu())]
    elif data == "settings":
        replies = [(SETTINGS, None, settings_menu(chat_id))]
    elif data == "profile":
        checked = _checked_accounts.get(str(chat_id), [])
        text = (
            f"👤 Profile\nTelegram ID: {user_id}\n"
            f"Accounts checked: {len(checked)}"
        )
        if checked:
            text += "\n" + "\n".join(checked)
        replies = [(text, None, main_menu())]
    else:
        button = {
            "check": BUTTON_CONNECT, "locker": BUTTON_LOCKER,
            "shop": BUTTON_SHOP, "watch": BUTTON_WATCH,
        }.get(data)
        if not button:
            return
        result = handle_text(chat_id, button, user_id)
        replies = [result] if isinstance(result, tuple) else result
    for reply in replies:
        send_reply(
            chat_id, reply[0], reply[1],
            reply[2] if len(reply) > 2 else None,
            reply[3] if len(reply) > 3 else None,
            reply[4] if len(reply) > 4 else None,
        )


def handle_update(update):
    if update.get("callback_query"):
        handle_callback(update["callback_query"])
        return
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
        document = reply[3] if len(reply) > 3 else None
        filename = reply[4] if len(reply) > 4 else None
        send_reply(chat_id, text, photo, markup, document, filename)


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
            try:
                telegram("setMyCommands", {"commands": [
                    {"command": "start", "description": "Open the main menu"},
                    {"command": "locker", "description": "Check your Epic account locker"},
                    {"command": "shop", "description": "Today's Item Shop"},
                    {"command": "check", "description": "Look up a skin"},
                    {"command": "watch", "description": "Watch a skin for the shop"},
                    {"command": "mywatch", "description": "Skins you are watching"},
                    {"command": "accounts", "description": "Accounts you have checked"},
                    {"command": "menu", "description": "Open the main menu"},
                    {"command": "help", "description": "Help and buttons"},
                ]})
                telegram("setChatMenuButton", {
                    "menu_button": {"type": "commands"}
                })
                print("Telegram commands set.", flush=True)
            except Exception as error:
                print("setMyCommands failed:", error, flush=True)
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
                self.wfile.write(b"Brenzski CheckBot is running.")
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
