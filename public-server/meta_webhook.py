#!/usr/bin/env python3
"""Meta webhook + Graph API reply helpers for OfficePromotionServer/1.1.

Secrets live only in meta_webhook_config.json (see meta_webhook_config.example.json).
This module never prints secret values.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "meta_webhook_config.json"
EVENTS_PATH = ROOT / "meta_webhook_events.jsonl"

AI_WEBHOOK_URL = os.environ.get("AI_WEBHOOK_URL", "")  # optional: AI assistant webhook (disabled in demo)
GRAPH_API_VERSION = "v21.0"
GRAPH_API_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"

SENSITIVE_NAMES = {
    "meta_webhook_config.json",
    "meta_webhook_events.jsonl",
}

MAX_WEBHOOK_BYTES = 1_000_000
MAX_REPLY_BYTES = 16_384
DEDUP_BOUND = 8000
FORWARD_TIMEOUT_SEC = 20
FORWARD_RETRIES = 1

_config_lock = threading.Lock()
_events_lock = threading.Lock()
_seen_ids: deque[str] = deque(maxlen=DEDUP_BOUND)
_seen_set: set[str] = set()
_seen_loaded = False
_config_cache: dict[str, Any] | None = None
_config_mtime: float | None = None


def _karachi_now() -> str:
    try:
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo("Asia/Karachi"))
    except Exception:
        now = datetime.now(timezone(timedelta(hours=5)))
    return now.strftime("%Y-%m-%d %H:%M:%S Asia/Karachi")


def is_sensitive_path(url_path: str) -> bool:
    rel = (url_path or "").split("?", 1)[0].split("#", 1)[0].replace("\\", "/")
    name = Path(rel).name.lower()
    if name in SENSITIVE_NAMES:
        return True
    if name.startswith("meta_webhook_config.") or name.startswith("meta_webhook_events."):
        return True
    return False


def _default_config() -> dict[str, Any]:
    return {
        "_comments": {
            "meta_verify_token": "Paste this value into Meta App Dashboard > Webhooks > Verify token. Keep it only in this file.",
            "meta_app_secret": "Paste App Secret from Meta Developers > App Settings > Basic.",
            "ai_webhook_secret": "Paste the AI assistant routine webhook key (the Bearer token). Never put it in chat.",
            "meta_reply_secret": "Already generated. AI assistant must send Authorization: Bearer <this> when calling POST /meta-reply.",
            "page_tokens": "Map each Facebook Page ID to its long-lived Page access token.",
        },
        "meta_verify_token": "mag_kid_meta_verify_" + secrets.token_hex(8),
        "meta_app_secret": "",
        "ai_webhook_secret": "",
        "meta_reply_secret": secrets.token_urlsafe(32),
        "ai_webhook_url": AI_WEBHOOK_URL,
        "graph_api_version": GRAPH_API_VERSION,
        "page_tokens": {},
    }


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(str(tmp), str(path))


def ensure_config() -> dict[str, Any]:
    """Create the config file if missing; add any new keys without overwriting secrets."""
    with _config_lock:
        created = not CONFIG_PATH.is_file()
        if created:
            data = _default_config()
            _write_json_atomic(CONFIG_PATH, data)
            return data
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        defaults = _default_config()
        changed = False
        # Preserve existing verify token / secrets; only fill blanks for required generated keys.
        for key in ("_comments", "ai_webhook_url", "graph_api_version"):
            if key not in data or data[key] in ("", None):
                data[key] = defaults[key]
                changed = True
        if not str(data.get("meta_verify_token") or "").strip():
            data["meta_verify_token"] = defaults["meta_verify_token"]
            changed = True
        if not str(data.get("meta_reply_secret") or "").strip():
            data["meta_reply_secret"] = defaults["meta_reply_secret"]
            changed = True
        if "meta_app_secret" not in data:
            data["meta_app_secret"] = ""
            changed = True
        if "ai_webhook_secret" not in data:
            data["ai_webhook_secret"] = ""
            changed = True
        if not isinstance(data.get("page_tokens"), dict):
            data["page_tokens"] = {}
            changed = True
        if changed:
            _write_json_atomic(CONFIG_PATH, data)
        return data


def load_config() -> dict[str, Any]:
    global _config_cache, _config_mtime
    with _config_lock:
        try:
            mtime = CONFIG_PATH.stat().st_mtime
        except OSError:
            data = ensure_config()
            _config_cache = data
            _config_mtime = time.time()
            return data
        if _config_cache is not None and _config_mtime == mtime:
            return _config_cache
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = ensure_config()
        except Exception:
            data = ensure_config()
        _config_cache = data
        _config_mtime = mtime
        return data


def _secret(data: dict[str, Any], key: str) -> str:
    return str(data.get(key) or "").strip()


def _load_seen_locked() -> None:
    global _seen_loaded
    if _seen_loaded:
        return
    _seen_loaded = True
    if not EVENTS_PATH.is_file():
        return
    try:
        # Read only the tail so startup stays fast.
        data = EVENTS_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    lines = data.splitlines()[-DEDUP_BOUND:]
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        ids = rec.get("ids") or []
        if isinstance(ids, list):
            for ev_id in ids:
                ev_id = str(ev_id)
                if ev_id and ev_id not in _seen_set:
                    if len(_seen_ids) == _seen_ids.maxlen:
                        old = _seen_ids[0]
                        _seen_set.discard(old)
                    _seen_ids.append(ev_id)
                    _seen_set.add(ev_id)


def remember_and_filter(ids: list[str]) -> tuple[list[str], list[str]]:
    """Return (new_ids, duplicate_ids). Records new IDs in the in-memory set."""
    new_ids: list[str] = []
    dup_ids: list[str] = []
    with _events_lock:
        _load_seen_locked()
        for ev_id in ids:
            ev_id = str(ev_id)
            if not ev_id:
                continue
            if ev_id in _seen_set:
                dup_ids.append(ev_id)
                continue
            if len(_seen_ids) == _seen_ids.maxlen:
                old = _seen_ids[0]
                _seen_set.discard(old)
            _seen_ids.append(ev_id)
            _seen_set.add(ev_id)
            new_ids.append(ev_id)
    return new_ids, dup_ids


def append_event(record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _events_lock:
        with open(EVENTS_PATH, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()


def extract_event_ids(payload: Any, raw: bytes) -> list[str]:
    ids: list[str] = []
    if isinstance(payload, dict):
        for entry in payload.get("entry") or []:
            if not isinstance(entry, dict):
                continue
            for msg in entry.get("messaging") or []:
                if not isinstance(msg, dict):
                    continue
                mid = (msg.get("message") or {}).get("mid") if isinstance(msg.get("message"), dict) else None
                if mid:
                    ids.append(f"mid:{mid}")
            for change in entry.get("changes") or []:
                if not isinstance(change, dict):
                    continue
                value = change.get("value") if isinstance(change.get("value"), dict) else {}
                if value.get("comment_id"):
                    ids.append(f"comment:{value['comment_id']}")
                field = str(change.get("field") or "")
                if field in {"comments", "live_comments", "mentions", "feed"} and value.get("id"):
                    # Avoid duplicating post ids when comment_id is already present.
                    if not value.get("comment_id"):
                        ids.append(f"id:{value['id']}")
    # Unique, stable order
    seen: set[str] = set()
    unique: list[str] = []
    for ev_id in ids:
        if ev_id not in seen:
            seen.add(ev_id)
            unique.append(ev_id)
    if not unique:
        unique.append("sha256:" + hashlib.sha256(raw).hexdigest())
    return unique


def verify_signature(raw: bytes, header: str, app_secret: str) -> bool:
    if not app_secret:
        return False
    if not header:
        return False
    parts = header.strip().split("=", 1)
    if len(parts) != 2 or parts[0].lower() != "sha256" or not parts[1]:
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    provided = parts[1].strip().lower()
    if len(provided) != len(expected):
        return False
    return hmac.compare_digest(expected, provided)


def _safe_log(message: str) -> None:
    # Never include tokens, secrets, or raw Authorization headers.
    print(f"{_karachi_now()} {message}", flush=True)


def _forward_to_ai(payload_obj: dict[str, Any], event_ids: list[str], cfg: dict[str, Any]) -> None:
    secret = _secret(cfg, "ai_webhook_secret")
    if not secret:
        _safe_log("meta-webhook: skip forward (ai_webhook_secret not configured)")
        return
    url = _secret(cfg, "ai_webhook_url") or AI_WEBHOOK_URL
    body = json.dumps(
        {
            "source": "office-pc-meta-webhook",
            "received_at": _karachi_now(),
            "event_ids": event_ids,
            "payload": payload_obj,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    last_error = "unknown"
    for attempt in range(FORWARD_RETRIES + 1):
        try:
            req = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={
                    "Authorization": "Bearer " + secret,
                    "Content-Type": "application/json",
                    "User-Agent": "OfficePromotionServer/1.1",
                },
            )
            with urllib.request.urlopen(req, timeout=FORWARD_TIMEOUT_SEC) as resp:
                status = getattr(resp, "status", 0)
            _safe_log(f"meta-webhook: forwarded ids={event_ids} status={status}")
            return
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
        except Exception as exc:
            last_error = exc.__class__.__name__
        if attempt < FORWARD_RETRIES:
            time.sleep(2)
    _safe_log(f"meta-webhook: forward failed ids={event_ids} error={last_error}")



def _allowed_page_ids(cfg: dict[str, Any]) -> set[str]:
    v = cfg.get("allowed_page_ids")
    return {str(x).strip() for x in v} if isinstance(v, list) and v else set()


def _entry_allowed(obj: Any, entry: Any, cfg: dict[str, Any]) -> bool:
    allowed = _allowed_page_ids(cfg)
    if not allowed:
        return True
    eid = str(entry.get("id") or "").strip() if isinstance(entry, dict) else ""
    if obj == "instagram":
        ig = cfg.get("instagram_account_ids")
        ig_ids = {str(x).strip() for x in ig.values()} if isinstance(ig, dict) else set()
        return (eid in ig_ids) if ig_ids else True
    return eid in allowed


def handle_get(handler) -> None:
    query = urlparse(handler.path).query
    from urllib.parse import parse_qs

    params = parse_qs(query, keep_blank_values=True)
    mode = (params.get("hub.mode") or [""])[0]
    token = (params.get("hub.verify_token") or [""])[0]
    challenge = (params.get("hub.challenge") or [""])[0]
    cfg = load_config()
    expected = _secret(cfg, "meta_verify_token")
    if mode == "subscribe" and expected and hmac.compare_digest(token, expected):
        body = challenge.encode("utf-8")
        handler._send_bytes(200, body, "text/plain")
        _safe_log("meta-webhook: verification OK")
        return
    handler._send_bytes(403, b"Forbidden", "text/plain; charset=utf-8")
    _safe_log("meta-webhook: verification failed")


def handle_post(handler) -> None:
    length_raw = handler.headers.get("Content-Length") or "0"
    try:
        length = int(length_raw)
    except ValueError:
        handler._send_bytes(HTTPStatus.BAD_REQUEST, b"Bad request", "text/plain; charset=utf-8")
        return
    if length < 0 or length > MAX_WEBHOOK_BYTES:
        handler._send_bytes(HTTPStatus.BAD_REQUEST, b"Bad request", "text/plain; charset=utf-8")
        return
    raw = handler.rfile.read(length) if length else b""
    cfg = load_config()
    app_secret = _secret(cfg, "meta_app_secret")
    if not app_secret:
        handler._send_bytes(HTTPStatus.SERVICE_UNAVAILABLE, b"Webhook not configured", "text/plain; charset=utf-8")
        _safe_log("meta-webhook: POST rejected (meta_app_secret not configured)")
        return
    sig = handler.headers.get("X-Hub-Signature-256") or handler.headers.get("x-hub-signature-256") or ""
    if not verify_signature(raw, sig, app_secret):
        handler._send_bytes(403, b"Forbidden", "text/plain; charset=utf-8")
        _safe_log("meta-webhook: invalid signature")
        return
    try:
        payload_obj = json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        payload_obj = {}
    ignored_ids: list[str] = []
    if isinstance(payload_obj, dict) and isinstance(payload_obj.get("entry"), list):
        _obj = payload_obj.get("object")
        _keep = [e for e in payload_obj["entry"] if _entry_allowed(_obj, e, cfg)]
        ignored_ids = [str(e.get("id")) for e in payload_obj["entry"] if isinstance(e, dict) and not _entry_allowed(_obj, e, cfg)]
        if ignored_ids:
            _safe_log(f"meta-webhook: ignored entries for non-allowed ids={ignored_ids}")
        if len(_keep) != len(payload_obj["entry"]):
            payload_obj = dict(payload_obj)
            payload_obj["entry"] = _keep
            raw = json.dumps(payload_obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
            if not _keep:
                append_event({"ts": _karachi_now(), "object": payload_obj.get("object"), "ids": [], "new_ids": [], "duplicate_ids": [], "forwarded": False, "ignored_entry_ids": ignored_ids, "bytes": length})
                handler._send_bytes(200, b"EVENT_RECEIVED", "text/plain; charset=utf-8")
                return
    event_ids = extract_event_ids(payload_obj, raw)
    new_ids, dup_ids = remember_and_filter(event_ids)
    should_forward = bool(new_ids)
    append_event(
        {
            "ts": _karachi_now(),
            "object": payload_obj.get("object") if isinstance(payload_obj, dict) else None,
            "ids": event_ids,
            "new_ids": new_ids,
            "duplicate_ids": dup_ids,
            "forwarded": should_forward,
            "bytes": length,
        }
    )
    if should_forward:
        thread = threading.Thread(
            target=_forward_to_ai,
            args=(payload_obj, new_ids, cfg),
            name="meta-webhook-forward",
            daemon=True,
        )
        thread.start()
    handler._send_bytes(200, b"EVENT_RECEIVED", "text/plain; charset=utf-8")
    _safe_log(
        f"meta-webhook: accepted object={payload_obj.get('object') if isinstance(payload_obj, dict) else 'n/a'} "
        f"new={len(new_ids)} dup={len(dup_ids)}"
    )


def _client_looks_forwarded(handler) -> bool:
    if handler.headers.get("X-Forwarded-For") or handler.headers.get("X-Forwarded-Host"):
        return True
    host = (handler.headers.get("Host") or "").lower()
    return "ts.net" in host


def _reply_authorized(handler, cfg: dict[str, Any]) -> bool:
    expected = _secret(cfg, "meta_reply_secret")
    if not expected:
        return False
    header = handler.headers.get("Authorization") or ""
    prefix = "Bearer "
    if not header.startswith(prefix):
        return False
    got = header[len(prefix):].strip()
    if len(got) != len(expected):
        hmac.compare_digest(expected, expected)
        return False
    return hmac.compare_digest(got, expected)


def _graph_post(url: str, data: dict[str, Any], token: str) -> tuple[int, dict[str, Any]]:
    body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
            "User-Agent": "OfficePromotionServer/1.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            status = getattr(resp, "status", 200)
    except urllib.error.HTTPError as exc:
        raw = exc.read() if exc.fp else b""
        status = exc.code
    except Exception as exc:
        return 502, {"ok": False, "error": exc.__class__.__name__}
    try:
        parsed = json.loads(raw.decode("utf-8") or "{}")
    except Exception:
        parsed = {"raw": "non-json response"}
    if not isinstance(parsed, dict):
        parsed = {"result": parsed}
    return status, parsed


def handle_reply(handler) -> None:
    cfg = load_config()
    if not _reply_authorized(handler, cfg):
        handler._send_json(403, {"ok": False, "error": "Forbidden"})
        _safe_log("meta-reply: unauthorized")
        return
    length_raw = handler.headers.get("Content-Length") or "0"
    try:
        length = int(length_raw)
    except ValueError:
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Bad request"})
        return
    if length < 0 or length > MAX_REPLY_BYTES:
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
        return
    raw = handler.rfile.read(length) if length else b"{}"
    typ = (handler.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if typ not in ("application/json", "text/json", ""):
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Expected JSON"})
        return
    try:
        data = json.loads(raw.decode("utf-8") or "{}")
    except Exception:
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
        return
    if not isinstance(data, dict):
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
        return
    platform = str(data.get("platform") or "").strip()
    page_id = str(data.get("page_id") or "").strip()
    target_id = str(data.get("target_id") or "").strip()
    message = str(data.get("message") or "")
    if platform not in {"fb_dm", "ig_dm", "fb_comment", "ig_comment"}:
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid platform"})
        return
    if not page_id or not target_id or not message.strip():
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "page_id, target_id, and message are required"})
        return
    _al = _allowed_page_ids(cfg)
    if _al and page_id not in _al:
        _safe_log(f"meta-reply: blocked page_id={page_id} (not in allowed_page_ids)")
        handler._send_json(403, {"ok": False, "error": "Page not enabled for replies"})
        return
    tokens = cfg.get("page_tokens") if isinstance(cfg.get("page_tokens"), dict) else {}
    token = str(tokens.get(page_id) or "").strip()
    if not token:
        handler._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "No Page token configured for this page_id"})
        return
    version = _secret(cfg, "graph_api_version") or GRAPH_API_VERSION
    base = f"https://graph.facebook.com/{version}"
    if platform in {"fb_dm", "ig_dm"}:
        url = f"{base}/{page_id}/messages"
        graph_body: dict[str, Any] = {
            "recipient": {"id": target_id},
            "messaging_type": "RESPONSE",
            "message": {"text": message},
        }
    elif platform == "fb_comment":
        url = f"{base}/{target_id}/comments"
        graph_body = {"message": message}
    else:
        url = f"{base}/{target_id}/replies"
        graph_body = {"message": message}
    status, result = _graph_post(url, graph_body, token)
    ok = 200 <= status < 300 and not result.get("error")
    _safe_log(f"meta-reply: platform={platform} page_id={page_id} graph_status={status} ok={ok}")
    handler._send_json(
        200 if ok else (status if status >= 400 else 502),
        {"ok": ok, "graph_status": status, "result": result},
    )
