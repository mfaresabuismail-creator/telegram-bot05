# Abu Nawaf Cattle Telegram Bot

Arabic Telegram bot for cattle export inquiries and order intake.

## Render settings
- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- Environment variables:
  - `BOT_TOKEN`: the newly generated BotFather token (keep private)
  - `ADMIN_ID`: `7490736362`

The bot creates its SQLite database automatically at `data/orders.db`. On Render, local files may be lost when an instance is replaced/redeployed unless a persistent disk is attached. For persistent orders, attach a disk and set `DB_PATH` to a path on that disk, such as `/var/data/orders.db`.

## Admin commands
- `/admin`
- `/orders`
- `/count`

## Customer flow
- `/start`
- View cattle specifications and price
- View payment terms
- Submit an order with customer name, destination country, destination port, phone, quantity, and notes

Do not commit `.env` or share the bot token.
