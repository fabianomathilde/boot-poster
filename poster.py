#!/usr/bin/env python3
"""Turn a Shopee affiliate "Batch Product Links" CSV into Telegram channel posts.

Default mode is PREVIEW: nothing is sent, posts are written to ./preview/.
Use --send to publish through the Telegram Bot API.

Only the Python standard library is used.

Environment variables (needed only with --send):
  TELEGRAM_BOT_TOKEN   token given by @BotFather
  TELEGRAM_CHANNEL_ID  channel username (e.g. @mychannel) or numeric id
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import mimetypes
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
CAPTION_LIMIT = 1024  # Telegram limit for photo captions
MESSAGE_LIMIT = 4096  # Telegram limit for text messages


# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------
@dataclass
class Offer:
    item_id: str
    name: str
    price: str
    sales: str
    shop: str
    product_link: str
    offer_link: str


def read_offers(csv_path: Path) -> list[Offer]:
    # utf-8-sig strips the BOM that Shopee puts at the start of the file
    with csv_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    offers = []
    for row in rows:
        offer_link = (row.get("Offer Link") or "").strip()
        if not offer_link:
            continue
        offers.append(
            Offer(
                item_id=(row.get("Item Id") or "").strip(),
                name=(row.get("Item Name") or "").strip(),
                price=(row.get("Price") or "").strip(),
                sales=(row.get("Sales") or "").strip(),
                shop=(row.get("Shop Name") or "").strip(),
                product_link=(row.get("Product Link") or "").strip(),
                offer_link=offer_link,
            )
        )
    # Commission columns are deliberately never read.
    return offers


def load_config(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------
def format_price(raw: str) -> str:
    raw = raw.replace("R$", "").strip()
    return f"R$ {raw}" if raw else ""


def format_sales(raw: str, cfg: dict) -> str:
    """'3mil+' -> '+3 mil vendidos', '523' -> '523 vendidos'."""
    raw = raw.strip().lower().replace(" ", "")
    if not raw:
        return ""
    m = re.fullmatch(r"([\d.,]+)(mil|k)?\+?", raw)
    if not m:
        return ""
    number, thousand = m.group(1), m.group(2)
    plus = "+" if raw.endswith("+") or thousand else ""
    if thousand:
        text = f"{plus}{number} mil"
    else:
        text = f"{plus}{number}"
    return cfg.get("sales_format", "{sales} vendidos").format(sales=text)


def short_title(name: str, cfg: dict, max_words: int) -> str:
    """Cut the keyword-stuffed Shopee name down to a readable title."""
    words = name.split()
    stop_words = {w.lower() for w in cfg.get("title_stop_words", [])}
    title_words: list[str] = []
    for word in words:
        if title_words and word.lower() in stop_words:
            break
        title_words.append(word)
        if len(title_words) >= max_words:
            break
    title = " ".join(title_words).strip(" -,/|")
    # Drop dangling connectors such as "de", "com", "e" at the end
    while title.split() and title.split()[-1].lower() in {"de", "com", "sem", "e", "para", "a", "o", "da", "do", "/"}:
        title = " ".join(title.split()[:-1])
    return title


def pick_emoji(name: str, cfg: dict) -> str:
    lower = name.lower()
    for keyword, emoji in cfg.get("emoji_by_keyword", {}).items():
        if keyword.lower() in lower:
            return emoji
    return cfg.get("default_emoji", "")


def _escape_telegram(text: str) -> str:
    return html.escape(text)


def _escape_whatsapp(text: str) -> str:
    # WhatsApp has no escaping; drop the characters it uses for formatting
    return re.sub(r"[*_~`]", "", text)


FORMATS = {
    # name: (escape function, bold, strikethrough, template config key)
    "telegram": (_escape_telegram, "<b>{}</b>", "<s>{}</s>", "template_file"),
    "whatsapp": (_escape_whatsapp, "*{}*", "~{}~", "whatsapp_template_file"),
}


def build_post(offer: Offer, cfg: dict, overrides: dict, fmt: str = "telegram") -> str:
    """Build the post as Telegram HTML or as WhatsApp-formatted plain text."""
    escape, bold, strike, template_key = FORMATS[fmt]
    ov = overrides.get(offer.item_id, {})
    title = ov.get("title") or short_title(offer.name, cfg, cfg.get("title_max_words", 7))
    emoji = ov.get("emoji") or pick_emoji(offer.name, cfg)
    sales = format_sales(offer.sales, cfg)
    disclosure = cfg.get("disclosure", "") if cfg.get("show_disclosure") else ""
    price = format_price(offer.price)
    old_price = format_price(ov.get("old_price", ""))
    if price and old_price:
        price_line = f"De {strike.format(escape(old_price))} por {bold.format(escape(price))}"
    elif price:
        price_line = f"Por {bold.format(escape(price))}"
    else:
        price_line = ""

    link = html.escape(offer.offer_link, quote=True) if fmt == "telegram" else offer.offer_link
    values = {
        "emoji": emoji,
        "title": escape(title),
        "full_name": escape(offer.name),
        "price": escape(price),
        "price_line": price_line,
        "sales_line": escape(sales),
        "shop": escape(offer.shop),
        "link": link,
        "extra": escape(ov.get("extra", "")),
        "disclosure": escape(disclosure),
    }
    template_name = cfg.get(template_key)
    if not template_name:
        raise SystemExit(f"Missing '{template_key}' in config.json (see config.example.json).")
    template = (BASE_DIR / template_name).read_text(encoding="utf-8")
    text = template.format(**values)
    # Remove lines that ended up empty because a value was missing,
    # but keep single blank lines used as spacing.
    lines = [ln.rstrip() for ln in text.splitlines()]
    cleaned: list[str] = []
    for ln in lines:
        if not ln.strip() and (not cleaned or not cleaned[-1].strip()):
            continue
        if ln.strip() and re.fullmatch(r"[^\w<]*", ln.strip()):
            # a line left with only an emoji/markup and no value
            continue
        cleaned.append(ln)
    return "\n".join(cleaned).strip()


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------
def local_image(item_id: str, images_dir: Path) -> Path | None:
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        candidate = images_dir / f"{item_id}{ext}"
        if candidate.exists():
            return candidate
    return None


def fetch_og_image(url: str, timeout: int = 15) -> str | None:
    """Try to read og:image from a product page. Returns None on any failure."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-BR"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(600_000).decode("utf-8", errors="ignore")
    except Exception:
        return None
    patterns = [
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image',
    ]
    for pat in patterns:
        m = re.search(pat, body, re.IGNORECASE)
        if m and m.group(1).startswith("http"):
            return html.unescape(m.group(1))
    return None


def resolve_image(offer: Offer, images_dir: Path, overrides: dict, try_web: bool) -> tuple[str, str | Path | None]:
    """Return (source_label, image). image is a local Path, a URL or None."""
    ov_url = overrides.get(offer.item_id, {}).get("image_url")
    if ov_url:
        return "overrides.json", ov_url
    local = local_image(offer.item_id, images_dir)
    if local:
        return "images folder", local
    if try_web:
        found = fetch_og_image(offer.product_link)
        if found:
            return "product page", found
    return "none", None


# --------------------------------------------------------------------------
# Telegram
# --------------------------------------------------------------------------
class TelegramError(RuntimeError):
    pass


def _multipart(fields: dict, file_field: str, file_path: Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for key, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        )
    mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
            f'filename="{file_path.name}"\r\nContent-Type: {mime}\r\n\r\n'
        ).encode()
        + file_path.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def telegram_call(token: str, method: str, fields: dict, file_path: Path | None = None, retries: int = 3) -> dict:
    url = f"https://api.telegram.org/bot{token}/{method}"
    for attempt in range(retries):
        if file_path:
            data, ctype = _multipart(fields, "photo", file_path)
        else:
            data = json.dumps(fields).encode()
            ctype = "application/json"
        req = urllib.request.Request(url, data=data, headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                result = json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            result = json.loads(err.read().decode() or "{}")
        if result.get("ok"):
            return result
        retry_after = (result.get("parameters") or {}).get("retry_after")
        if retry_after and attempt < retries - 1:
            print(f"  Telegram asked to wait {retry_after}s...")
            time.sleep(int(retry_after) + 1)
            continue
        raise TelegramError(result.get("description", "unknown Telegram error"))
    raise TelegramError("too many retries")


def send_offer(token: str, chat_id: str, text: str, image) -> None:
    if image is not None and len(text) <= CAPTION_LIMIT:
        fields = {"chat_id": chat_id, "caption": text, "parse_mode": "HTML"}
        try:
            if isinstance(image, Path):
                telegram_call(token, "sendPhoto", fields, file_path=image)
            else:
                telegram_call(token, "sendPhoto", {**fields, "photo": image})
            return
        except TelegramError as err:
            print(f"  photo failed ({err}); sending as text instead")
    telegram_call(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text[:MESSAGE_LIMIT],
            "parse_mode": "HTML",
            # Telegram builds its own preview card from the link when there is no photo
            "link_preview_options": {"is_disabled": False, "prefer_large_media": True},
        },
    )


# --------------------------------------------------------------------------
# Posted log
# --------------------------------------------------------------------------
def load_log(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_log(path: Path, log: dict) -> None:
    path.write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------
# Preview
# --------------------------------------------------------------------------
PREVIEW_CSS = """
body{font-family:system-ui,sans-serif;background:#0e1621;color:#e9edef;max-width:520px;margin:24px auto;padding:0 12px}
.post{background:#182533;border-radius:12px;margin:18px 0;overflow:hidden}
.post img{width:100%;display:block}
.noimg{padding:10px 14px;font-size:12px;color:#8a9aa9;border-bottom:1px solid #22313f}
.body{padding:12px 14px;white-space:pre-wrap;line-height:1.4}
a{color:#6ab3f3}
h1{font-size:16px;color:#8a9aa9;font-weight:500}
"""


def write_preview(previews: list[dict], out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks = []
    txt_parts = []
    for p in previews:
        image = p["image"]
        if isinstance(image, Path):
            img_html = f'<img src="{html.escape(image.resolve().as_uri())}">'
        elif image:
            img_html = f'<img src="{html.escape(image)}">'
        else:
            img_html = '<div class="noimg">No photo: Telegram will show the link preview, if the shop provides one.</div>'
        blocks.append(f'<div class="post">{img_html}<div class="body">{p["text"]}</div></div>')
        txt_parts.append(
            f"### Item {p['item_id']} (image: {p['image_source']})\n{p['text']}\n"
        )
    page = (
        f"<!DOCTYPE html><html lang='en'><meta charset='utf-8'><title>Preview</title>"
        f"<style>{PREVIEW_CSS}</style><h1>{len(previews)} post(s) - preview, nothing was sent</h1>"
        + "".join(blocks)
        + "</html>"
    )
    (out_dir / "posts.html").write_text(page, encoding="utf-8")
    (out_dir / "posts.txt").write_text("\n".join(txt_parts), encoding="utf-8")
    return out_dir / "posts.html"


# --------------------------------------------------------------------------
# WhatsApp copy-and-paste output
# --------------------------------------------------------------------------
WHATSAPP_PAGE = """<!DOCTYPE html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>WhatsApp</title>
<style>
body{font-family:system-ui,sans-serif;background:#efeae2;color:#111b21;max-width:560px;margin:20px auto;padding:0 12px}
h1{font-size:15px;color:#54656f;font-weight:500}
.post{background:#fff;border-radius:10px;margin:16px 0;padding:12px 14px;box-shadow:0 1px 1px rgba(0,0,0,.1)}
pre{white-space:pre-wrap;font-family:inherit;margin:0 0 10px;line-height:1.4}
button{background:#00a884;color:#fff;border:0;border-radius:18px;padding:8px 16px;font-size:14px;cursor:pointer}
button.done{background:#54656f}
</style>
<h1>__COUNT__ offer(s). Tap Copy and paste into the group.</h1>
__POSTS__
<script>
function copyPost(i, btn) {
  var text = document.getElementById('p' + i).textContent;
  function ok() { btn.textContent = 'Copied'; btn.className = 'done'; }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(ok, function () { fallback(text); ok(); });
  } else { fallback(text); ok(); }
}
function fallback(text) {
  var ta = document.createElement('textarea');
  ta.value = text; document.body.appendChild(ta); ta.select();
  document.execCommand('copy'); document.body.removeChild(ta);
}
</script>
</html>
"""


def write_whatsapp(posts: list[tuple[str, str]], out_dir: Path) -> tuple[Path, Path]:
    """posts: list of (item_id, text). Writes whatsapp.txt and whatsapp.html."""
    out_dir.mkdir(parents=True, exist_ok=True)
    separator = "\n\n" + "=" * 30 + "\n\n"
    txt_path = out_dir / "whatsapp.txt"
    txt_path.write_text(separator.join(text for _, text in posts) + "\n", encoding="utf-8")
    blocks = []
    for i, (item_id, text) in enumerate(posts):
        blocks.append(
            f'<div class="post"><pre id="p{i}">{html.escape(text)}</pre>'
            f'<button onclick="copyPost({i}, this)">Copy</button></div>'
        )
    page = WHATSAPP_PAGE.replace("__COUNT__", str(len(posts))).replace("__POSTS__", "\n".join(blocks))
    html_path = out_dir / "whatsapp.html"
    html_path.write_text(page, encoding="utf-8")
    return txt_path, html_path


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", type=Path, help="Shopee Batch Product Links CSV")
    ap.add_argument("--send", action="store_true", help="really publish (default: preview only)")
    ap.add_argument("--config", type=Path, default=BASE_DIR / "config.json")
    ap.add_argument("--overrides", type=Path, default=BASE_DIR / "overrides.json")
    ap.add_argument("--images", type=Path, default=BASE_DIR / "images")
    ap.add_argument("--log", type=Path, default=BASE_DIR / "posted.json")
    ap.add_argument("--preview-dir", type=Path, default=BASE_DIR / "preview")
    ap.add_argument("--delay", type=float, default=8.0, help="seconds between posts (default 8)")
    ap.add_argument("--limit", type=int, default=0, help="post at most N offers")
    ap.add_argument("--no-web-image", action="store_true", help="don't try to read images from Shopee")
    ap.add_argument("--repost", action="store_true", help="ignore the posted log")
    ap.add_argument("--whatsapp-only", action="store_true", help="only write the WhatsApp texts, skip Telegram")
    args = ap.parse_args(argv)

    if not args.config.exists():
        print(f"Config not found: {args.config}. Copy config.example.json to config.json.")
        return 1
    cfg = load_config(args.config)
    overrides = load_config(args.overrides) if args.overrides.exists() else {}
    offers = read_offers(args.csv)
    if not offers:
        print("No offers found in the CSV.")
        return 1

    if cfg.get("whatsapp_template_file"):
        wa_offers = offers[: args.limit] if args.limit else offers
        wa_posts = [(o.item_id, build_post(o, cfg, overrides, "whatsapp")) for o in wa_offers]
        txt_path, html_path = write_whatsapp(wa_posts, args.preview_dir)
        print(f"WhatsApp texts for {len(wa_posts)} offer(s): {html_path} and {txt_path.name}")
    if args.whatsapp_only:
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHANNEL_ID", "")
    if args.send and (not token or not chat_id):
        print("Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID before using --send.")
        return 1

    log = load_log(args.log)
    channel_key = chat_id or "preview"
    already = set(log.get(channel_key, {}))

    todo = [o for o in offers if args.repost or o.item_id not in already]
    skipped = len(offers) - len(todo)
    if args.limit:
        todo = todo[: args.limit]
    print(f"{len(offers)} offer(s) in CSV, {skipped} already posted, {len(todo)} to process.")

    previews = []
    for index, offer in enumerate(todo, 1):
        text = build_post(offer, cfg, overrides)
        source, image = resolve_image(offer, args.images, overrides, try_web=not args.no_web_image)
        print(f"[{index}/{len(todo)}] {offer.item_id} - image: {source}")
        if not args.send:
            previews.append({"item_id": offer.item_id, "text": text, "image": image, "image_source": source})
            continue
        try:
            send_offer(token, chat_id, text, image)
        except TelegramError as err:
            print(f"  FAILED: {err}")
            continue
        log.setdefault(channel_key, {})[offer.item_id] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_log(args.log, log)
        print("  posted")
        if index < len(todo):
            time.sleep(args.delay)

    if not args.send:
        page = write_preview(previews, args.preview_dir)
        print(f"Preview written to {page} (nothing was sent).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
