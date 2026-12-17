"""
Telegram phone alerts. Sends a TEXT MESSAGE to the user's own Telegram chat. Nothing else: no trading.
Settings live in .streamlit/telegram.json on this laptop (git-ignored).
"""
import json
import os

import requests

API = "https://api.telegram.org/bot{token}/{method}"


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d.get("token", ""), str(d.get("chat_id", ""))
    except (OSError, ValueError):
        return os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")


def save(path, token, chat_id):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"token": token, "chat_id": str(chat_id)}, f)


def find_chat_id(token, session=None, timeout=6):
    """After the user sends any message to their bot, returns that chat's id (or None)."""
    r = (session or requests).get(API.format(token=token, method="getUpdates"), timeout=timeout)
    r.raise_for_status()
    ups = r.json().get("result", [])
    for u in reversed(ups):
        msg = u.get("message") or u.get("channel_post") or {}
        if msg.get("chat", {}).get("id") is not None:
            return str(msg["chat"]["id"])
    return None


def send(token, chat_id, text, session=None, timeout=6):
    r = (session or requests).post(API.format(token=token, method="sendMessage"),
                                   data={"chat_id": chat_id, "text": text}, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"Telegram said {r.status_code}: {r.json().get('description', '') if r.content else ''}")
    return True


def health_message(info, trade_no, label):
    icon = {"HEALTHY": "✅", "WATCH": "⚠️", "CRITICAL": "🛑"}.get(info["state"], "ℹ️")
    lines = [f"{icon} DriftGuard: strategy is {info['state'].title()}",
             f"Closed trade #{trade_no} · {label}",
             f"Suggested size for next trade: {info['allocation']:.0%}"]
    if info.get("note"):
        lines.append(f"Why: {info['note']}")
    lines.append("DriftGuard only advises. It never trades or moves money.")
    return "\n".join(lines)
