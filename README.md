# Brenzski CheckBot (@brenzski_checkbot)

A Telegram bot that checks your own Fortnite accounts and shows
all the skins in the locker, plus V-Bucks and cosmetic counts.

## Commands

- `/locker` — how to check an account
- `/locker <code>` — show all skins on that Epic account
- `/accounts` — accounts checked this session
- `/shop` — outfits in today's Item Shop
- `/watch <skin>` — message when a skin is in the shop
- Send any skin name to look it up

## Locker login

Never send your Epic password. Sign in on epicgames.com yourself,
open the link `/locker` gives you, copy the one-time
`authorizationCode`, and send it to the bot quickly — it expires
in a few minutes and works once. Only check accounts that are
yours. The bot reads the locker once, does not save the Epic
token, and ends the Epic session. Repeat for each account.

Optional: set `ALLOWED_TELEGRAM_USER_ID` (send the bot `/myid`)
so only you can use `/locker`.

## Run it

Set `TELEGRAM_BOT_TOKEN` to the token from @BotFather (keep it
secret, never commit it), then:

```bash
python telegram_bot.py
```

No extra packages are needed. `render.yaml` deploys it as a free
Render web service using a Telegram webhook.
