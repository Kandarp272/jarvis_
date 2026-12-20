"""Telegram delivery through the Telegram Bot API or an n8n webhook.

If ``telegram_bot_token`` is set, messages and documents go directly to the
Telegram Bot API. Otherwise the helper falls back to the configured n8n
Webhook URL.

Config keys in ``config/api_keys.json``:
  telegram_bot_token  - token from @BotFather for direct Telegram delivery
  telegram_chat_id    - Telegram chat id for the parent / teacher group
  n8n_webhook_url     - optional n8n production Webhook URL
                        (also accepts n8n_telegram_webhook)
"""
from __future__ import annotations

import base64
import json
import mimetypes
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

TELEGRAM_API = "https://api.telegram.org"


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


CONFIG_PATH = _base_dir() / "config" / "api_keys.json"


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_bot_token(cfg: dict | None = None) -> str:
    cfg = cfg if cfg is not None else load_config()
    for key in ("telegram_bot_token", "telegram_bot", "bot_token"):
        value = str(cfg.get(key) or "").strip()
        if value:
            return value
    return ""


def get_webhook_url(cfg: dict | None = None) -> str:
    cfg = cfg if cfg is not None else load_config()
    for key in ("n8n_telegram_webhook", "n8n_webhook_url", "n8n_attendance_webhook"):
        value = str(cfg.get(key) or "").strip()
        if value:
            return value
    return ""


def get_chat_id(cfg: dict | None = None, override: str = "") -> str:
    if str(override or "").strip():
        return str(override).strip()
    cfg = cfg if cfg is not None else load_config()
    for key in ("telegram_chat_id", "telegram_target_chat_id", "telegram_chat",
                "telegram_target_number"):
        value = str(cfg.get(key) or "").strip()
        if value:
            return value
    return ""


def _read_response(resp, timeout: float) -> tuple[bool, str]:
    try:
        raw = resp.read().decode("utf-8", "replace")
    except Exception:
        raw = ""
    status = getattr(resp, "status", 200)
    try:
        data = json.loads(raw) if raw else {}
    except Exception:
        data = {}
    if 200 <= status < 300 and data.get("ok", True):
        return True, f"Telegram accepted ({status})"
    description = data.get("description") or raw[:200] or f"HTTP {status}"
    return False, f"Telegram rejected: {description}"


def _telegram_request(url: str, body: bytes, content_type: str,
                      timeout: float) -> tuple[bool, str]:
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": content_type},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _read_response(resp, timeout)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", "replace")
            data = json.loads(raw) if raw else {}
            description = data.get("description") or raw[:200] or str(exc)
        except Exception:
            description = str(exc)
        return False, f"Telegram rejected: {description}"
    except Exception as exc:
        return False, f"Telegram request failed: {type(exc).__name__}: {exc}"


def _telegram_send_message(token: str, chat: str, text: str,
                           timeout: float) -> tuple[bool, str]:
    payload = {
        "chat_id": chat,
        "text": text,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _telegram_request(
        f"{TELEGRAM_API}/bot{token}/sendMessage",
        body,
        "application/json",
        timeout,
    )


def _multipart_field(boundary: str, name: str, value: str) -> bytes:
    return (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n"
    ).encode("utf-8")


def _telegram_send_document(token: str, chat: str, p: Path, caption: str,
                            timeout: float) -> tuple[bool, str]:
    try:
        file_bytes = p.read_bytes()
    except Exception as exc:
        return False, f"could not read {p.name}: {exc}"
    boundary = f"----VeridicBoundary{uuid.uuid4().hex}"
    body = bytearray()
    body += _multipart_field(boundary, "chat_id", chat)
    if caption:
        body += _multipart_field(boundary, "caption", caption)
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    body += (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="document"; filename="{p.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8")
    body += file_bytes
    body += b"\r\n"
    body += f"--{boundary}--\r\n".encode("utf-8")
    return _telegram_request(
        f"{TELEGRAM_API}/bot{token}/sendDocument",
        bytes(body),
        f"multipart/form-data; boundary={boundary}",
        timeout,
    )


def _post(payload: dict, timeout: float = 10.0) -> tuple[bool, str]:
    url = get_webhook_url()
    if not url:
        return False, "Telegram bot token or n8n webhook URL is not configured (set telegram_bot_token or n8n_webhook_url in config/api_keys.json)"
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= status < 300, f"n8n accepted ({status})"
    except Exception as exc:
        return False, f"n8n request failed: {type(exc).__name__}: {exc}"


def send_text(message: str, event: str = "notification", chat_id: str = "",
              extra: dict | None = None, timeout: float = 10.0) -> tuple[bool, str]:
    cfg = load_config()
    chat = get_chat_id(cfg, chat_id)
    token = get_bot_token(cfg)
    if token:
        if not chat:
            return False, "Telegram chat ID is not configured (set telegram_chat_id in config/api_keys.json)"
        return _telegram_send_message(token, chat, str(message), timeout)
    if not get_webhook_url(cfg):
        return False, "Telegram bot token or n8n webhook URL is not configured (set telegram_bot_token or n8n_webhook_url in config/api_keys.json)"
    payload = {
        "event": event,
        "platform": "telegram",
        "chat_id": chat,
        "telegram_chat_id": chat,
        "message": message,
        "text": message,
    }
    if extra:
        payload.update(extra)
    return _post(payload, timeout=timeout)


def send_document(file_path: str | Path, caption: str = "", event: str = "document",
                  chat_id: str = "", extra: dict | None = None,
                  timeout: float = 30.0) -> tuple[bool, str]:
    p = Path(file_path)
    if not p.is_file():
        return False, f"file not found: {p.name}"
    cfg = load_config()
    chat = get_chat_id(cfg, chat_id)
    token = get_bot_token(cfg)
    if token:
        if not chat:
            return False, "Telegram chat ID is not configured (set telegram_chat_id in config/api_keys.json)"
        return _telegram_send_document(token, chat, p, caption, timeout)
    if not get_webhook_url(cfg):
        return False, "Telegram bot token or n8n webhook URL is not configured (set telegram_bot_token or n8n_webhook_url in config/api_keys.json)"
    try:
        encoded = base64.b64encode(p.read_bytes()).decode("ascii")
    except Exception as exc:
        return False, f"could not read {p.name}: {exc}"
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    payload = {
        "event": event,
        "platform": "telegram",
        "chat_id": chat,
        "telegram_chat_id": chat,
        "message": caption,
        "text": caption,
        "caption": caption,
        "filename": p.name,
        "mime_type": mime,
        "document_base64": encoded,
        "file_base64": encoded,
    }
    if extra:
        payload.update(extra)
    return _post(payload, timeout=timeout)
