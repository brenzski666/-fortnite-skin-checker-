# Fortnite Skin Checker

A Telegram bot that checks Fortnite skins and today's Item Shop.

Message the bot a skin name, or use:

- `/shop` — outfits in today's Item Shop
- `/watch <skin>` — get a message when it's in the shop
- `/unwatch <skin>` — stop watching
- `/mywatch` — your watch list

## Run it

Set the `TELEGRAM_BOT_TOKEN` environment variable to the token from
@BotFather (keep it secret, never commit it), then:

```bash
python telegram_bot.py
```

No extra packages are needed. `render.yaml` deploys it as a free
Render web service using a Telegram webhook.
