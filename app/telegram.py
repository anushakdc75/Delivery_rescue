"""Telegram Bot API adapter for customer delivery conversations."""
from __future__ import annotations

import httpx
from .config import env, flag


def telegram_enabled() -> bool:
    return flag("TELEGRAM_ENABLED") and bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_WEBHOOK_SECRET"))


def telegram_deep_link(token: str) -> str | None:
    username = env("TELEGRAM_BOT_USERNAME").strip().lstrip("@")
    return f"https://t.me/{username}?start={token}" if username else None


async def send_telegram_message(chat_id: str, text: str) -> None:
    token = env("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("Telegram bot token is not configured")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=12) as client:
        response = await client.post(url, json={"chat_id": chat_id, "text": text[:4096], "disable_web_page_preview": True})
        response.raise_for_status()
        if not response.json().get("ok"):
            raise RuntimeError("Telegram rejected the message")
