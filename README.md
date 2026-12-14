# boot-poster

Turn a Shopee affiliate **Batch Product Links** CSV into ready-to-publish offer posts:

- **Telegram:** publishes each offer to a channel through the official Telegram Bot API, with a photo when one is available.
- **WhatsApp:** writes each offer as WhatsApp-formatted text and builds a small page with a **Copy** button per offer, for posting by hand (WhatsApp has no official API for posting to large groups or Channels).

It runs in **preview mode by default**: nothing is sent until you add `--send`.

- Python 3.9+ standard library only, no packages to install
- Post text comes from editable templates, so the code holds no brand text
- Commission columns from the CSV are never read or shown
- Offers already posted are remembered and skipped on the next run

---

## Contents

1. [Requirements](#requirements)
2. [Install](#install)
3. [Quick start](#quick-start)
4. [Create the Telegram bot](#create-the-telegram-bot)
5. [Environment variables](#environment-variables)
6. [Configuration](#configuration)
7. [Input CSV format](#input-csv-format)
8. [Templates](#templates)
9. [Per-item overrides](#per-item-overrides)
10. [Images](#images)
11. [Preview (dry run)](#preview-dry-run)
12. [Posting to Telegram](#posting-to-telegram)
13. [WhatsApp mode](#whatsapp-mode)
14. [Command-line options](#command-line-options)
15. [Running the tests](#running-the-tests)
16. [Troubleshooting](#troubleshooting)

---

## Requirements

- Python 3.9 or newer (`python --version`)
- A Telegram account, a channel you administer and a bot (only for posting to Telegram)
- A Shopee affiliate account to export the CSV from

## Install

```bash
git clone https://github.com/fabianomathilde/boot-poster.git
cd boot-poster
cp config.example.json config.json
cp templates/post.example.txt templates/post.txt
cp templates/whatsapp.example.txt templates/whatsapp.txt
```

Then point `config.json` at your own templates:

```json
"template_file": "templates/post.txt",
"whatsapp_template_file": "templates/whatsapp.txt",
```

`config.json`, `templates/*.txt` (except the examples), `overrides.json`, CSV files, `posted.json`, `preview/` and `images/` are git-ignored, so your own text, links and data stay local.

## Quick start

Try it with the sample data, no bot needed:

```bash
python poster.py examples/sample.csv --config config.example.json
```

Open `preview/posts.html` (Telegram look) and `preview/whatsapp.html` (WhatsApp copy page) in your browser.

## Create the Telegram bot

1. In Telegram, open **@BotFather** and send `/newbot`.
2. Choose a display name, then a username that ends in `bot`.
3. BotFather replies with a **token**. Treat it like a password: keep it out of chats, files you share and this repository.
4. Open your channel → **Administrators** → **Add administrator** → search for the bot → enable only **Post messages**.

The bot needs no phone number or SIM card.

## Environment variables

Only needed with `--send`.

| Variable | Example | Meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | `123456:ABC...` | Token from @BotFather |
| `TELEGRAM_CHANNEL_ID` | `@my_channel` or `-1001234567890` | Public channel username or numeric id |

macOS / Linux:

```bash
export TELEGRAM_BOT_TOKEN="paste-token-here"
export TELEGRAM_CHANNEL_ID="@my_channel"
```

Windows (PowerShell):

```powershell
$env:TELEGRAM_BOT_TOKEN = "paste-token-here"
$env:TELEGRAM_CHANNEL_ID = "@my_channel"
```

These last until the terminal is closed. Never put them in a committed file.

## Configuration

`config.json` (copy of `config.example.json`):

| Key | Meaning |
|---|---|
| `template_file` | Telegram post template (HTML) |
| `whatsapp_template_file` | WhatsApp post template (plain text). Remove it to skip WhatsApp output |
| `title_max_words` | How many words of the product name to keep as the title (default 7) |
| `title_stop_words` | Words that end the title early, such as `Kit` or `Com` |
| `sales_format` | How sales are written; `{sales}` becomes e.g. `+3 mil` |
| `show_disclosure` | `true` adds the affiliate disclosure line to every post |
| `disclosure` | Text of that line |
| `default_emoji` | Emoji used when no keyword matches |
| `emoji_by_keyword` | Keyword → emoji, checked in order against the product name |

The example values are in Brazilian Portuguese because the target is Shopee Brazil; change them freely.

## Input CSV format

In the Shopee affiliate portal, generate links in bulk and download the **Batch Product Links** file. The script expects these columns:

| Column | Used for |
|---|---|
| `Item Id` | Identifying the item (log, overrides, images) |
| `Item Name` | Title |
| `Price` | Price, Brazilian format such as `45,00` |
| `Sales` | Social proof, e.g. `3mil+` → `+3 mil vendidos` |
| `Shop Name` | Available as `{shop}` in templates |
| `Product Link` | Looking up the product photo |
| `Offer Link` | The affiliate link in the post |
| `Commission Rate`, `Commission` | **Ignored** |

Rows without an `Offer Link` are skipped. See `examples/sample.csv`.

## Templates

Templates are plain text files with placeholders:

| Placeholder | Value |
|---|---|
| `{emoji}` | Emoji from the keyword map or overrides |
| `{title}` | Short title |
| `{full_name}` | Full product name |
| `{price}` | `R$ 45,00` |
| `{price_line}` | `Por R$ 45,00`, or `De R$ 59,90 por R$ 45,00` (old price struck through) when an old price is set |
| `{sales_line}` | `+3 mil vendidos` |
| `{shop}` | Shop name |
| `{link}` | Affiliate link |
| `{extra}` | Extra line from overrides |
| `{disclosure}` | Disclosure line when enabled |

Lines that end up empty because a value is missing are removed automatically.

- **Telegram** templates use Telegram HTML: `<b>`, `<i>`, `<s>`, `<a href="{link}">…</a>`. Captions on photo posts are limited to 1024 characters; longer posts are sent as text.
- **WhatsApp** templates use WhatsApp formatting: `*bold*`, `_italic_`, `~strikethrough~`. Keep `{link}` alone on its line so WhatsApp shows the link preview.

## Per-item overrides

Create `overrides.json` (see `overrides.example.json`) keyed by `Item Id`:

```json
{
  "1000000001": {
    "title": "Wireless earbuds for running",
    "emoji": "🎧",
    "extra": "Long battery life",
    "old_price": "59,90",
    "image_url": "https://example.com/photo.jpg"
  }
}
```

All fields are optional. The CSV has no original price, so `old_price` only appears when you set it.

## Images

For each offer the script looks for a photo in this order:

1. `image_url` in `overrides.json`
2. A local file `images/<Item Id>.jpg` (or `.jpeg`, `.png`, `.webp`)
3. The `og:image` tag of the product page (best effort; the shop may not serve it to scripts)
4. None: the post is sent as text and Telegram builds its own link preview

Use `--no-web-image` to skip step 3.

## Preview (dry run)

```bash
python poster.py BatchProductLinks.csv
```

Writes, without sending anything:

- `preview/posts.html`: Telegram-style preview, with photos when found
- `preview/posts.txt`: the raw Telegram text of each post
- `preview/whatsapp.html` and `preview/whatsapp.txt`: see [WhatsApp mode](#whatsapp-mode)

## Posting to Telegram

```bash
python poster.py BatchProductLinks.csv --send --limit 1   # first test: one post
python poster.py BatchProductLinks.csv --send             # the rest
```

- Waits 8 seconds between posts (`--delay` to change). Telegram allows about 20 messages per minute per channel, and the script honours its `retry_after` when asked to slow down.
- Every post that succeeds is recorded in `posted.json` per channel, and those items are skipped on later runs. Use `--repost` to post them again.
- A failed post is reported and skipped; it is not recorded, so the next run tries it again.

## WhatsApp mode

WhatsApp has no official way to auto-post to a large group or to a Channel (the official Cloud API only supports small groups and charges per message, and unofficial bots risk a ban). This mode prepares the text so posting by hand takes seconds.

Every run writes the WhatsApp files. To produce only them, without Telegram and without a token:

```bash
python poster.py BatchProductLinks.csv --whatsapp-only
```

- `preview/whatsapp.html`: one card per offer with a **Copy** button. Open it on the computer and paste into WhatsApp Web, or open it on the phone.
- `preview/whatsapp.txt`: the same texts, separated by a line of `=`.

## Command-line options

| Option | Default | Meaning |
|---|---|---|
| `csv` | | Path to the Shopee CSV (required) |
| `--send` | off | Publish to Telegram (otherwise preview only) |
| `--whatsapp-only` | off | Only write the WhatsApp files |
| `--limit N` | all | Process at most N offers |
| `--delay S` | `8` | Seconds between Telegram posts |
| `--repost` | off | Ignore `posted.json` |
| `--no-web-image` | off | Don't fetch photos from product pages |
| `--config` | `config.json` | Config file |
| `--overrides` | `overrides.json` | Overrides file |
| `--images` | `images/` | Folder with local photos |
| `--log` | `posted.json` | Posted-items log |
| `--preview-dir` | `preview/` | Output folder |

## Running the tests

```bash
python -m unittest discover -s tests -v
```

## Troubleshooting

| Message or symptom | Fix |
|---|---|
| `Config not found` | Copy `config.example.json` to `config.json`, or pass `--config`. |
| `Missing 'whatsapp_template_file'` | Add that key to `config.json` (see the example). |
| `Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID` | Set both variables in the same terminal before `--send`. |
| `Unauthorized` | The token is wrong or was revoked; get a new one with `/token` in @BotFather. |
| `chat not found` | Check `TELEGRAM_CHANNEL_ID`; for a private channel use the numeric id (`-100…`). |
| `need administrator rights` / `not enough rights` | Add the bot as a channel admin with **Post messages** enabled. |
| `Too Many Requests: retry after N` | The script waits automatically; raise `--delay` if it keeps happening. |
| `0 to process` | Everything in the CSV is already in `posted.json`; use `--repost` or a new CSV. |
| Posts have no photo | Put the image in `images/<Item Id>.jpg` or set `image_url` in overrides. |
| Copy button does nothing | Some browsers block clipboard access for local files; select the text and copy it, or use `whatsapp.txt`. |
| Strange characters | Use the original Shopee export (UTF-8) and open the HTML files in a browser, not a text editor. |
