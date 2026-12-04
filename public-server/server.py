#!/usr/bin/env python3
"""Password-protected local server for the Office Promotion dashboard.

Binds only to 127.0.0.1. All customer files stay behind a login session.
The site root serves WhatsApp_Profiles_Dashboard.html. Opening dashboard
HTML files directly still works offline because this server does not modify them on disk.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import re
import json
import mimetypes
import os
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import meta_webhook
import social_feed
import stats_api
import promo

SERVER_DIR = Path(__file__).resolve().parent
ROOT = SERVER_DIR.parent
CONFIG_PATH = SERVER_DIR / "config.json"

INSTRUCTIONS_PATH = ROOT / "manager_instructions.json"
INSTRUCTIONS_MAX_BYTES = 65536
_instructions_lock = threading.Lock()


def _dashboard_build() -> str:
    try:
        st = (ROOT / "WhatsApp_Profiles_Dashboard.html").stat()
        return "%x-%x" % (st.st_mtime_ns // 1000, st.st_size)
    except OSError:
        return ""


def _phone_key(raw) -> str:
    d = re.sub(r"\D", "", str(raw or ""))
    if d.startswith("0092"):
        d = d[2:]
    if d.startswith("92") and len(d) == 12:
        d = d[2:]
    elif d.startswith("0") and len(d) == 11:
        d = d[1:]
    return d[-10:] if len(d) >= 10 else d


def _h32(s) -> str:
    h = 5381
    data = str(s or "").encode("utf-16-le")
    for i in range(0, len(data), 2):
        h = (h * 33 + (data[i] | (data[i + 1] << 8))) & 0xFFFFFFFF
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    while h:
        h, r = divmod(h, 36)
        out = digits[r] + out
    return out or "0"


def _seeded_need_id(r: dict) -> str:
    key = "ns:" + "|".join(str(r.get(k) or "") for k in ("account", "customerId", "phone", "customerName", "date", "category"))
    return key + "|" + _h32(r.get("issueSummary"))


def _seeded_need_rows() -> list:
    try:
        txt = (ROOT / "wa_profiles_data.js").read_text(encoding="utf-8")
        data = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
        rows = data.get("needsManager") or []
        return [r for r in rows if isinstance(r, dict)]
    except Exception:
        return []


def _karachi_now() -> str:
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Asia/Karachi"))
    except Exception:
        now = datetime.now(timezone(timedelta(hours=5)))
    return now.strftime("%Y-%m-%d %H:%M:%S Asia/Karachi")


def _empty_instructions() -> dict:
    return {"updatedAt": "", "items": []}


def read_instructions() -> dict:
    if not INSTRUCTIONS_PATH.is_file():
        return _empty_instructions()
    try:
        data = json.loads(INSTRUCTIONS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return _empty_instructions()
    if not isinstance(data, dict):
        return _empty_instructions()
    items = data.get("items")
    if not isinstance(items, list):
        items = []
    data["items"] = [it for it in items if isinstance(it, dict) and str(it.get("id") or "").strip()]
    data["updatedAt"] = str(data.get("updatedAt") or "")
    return data


def write_instructions_atomic(data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    INSTRUCTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="manager_instructions.",
        suffix=".tmp",
        dir=str(INSTRUCTIONS_PATH.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(INSTRUCTIONS_PATH))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Portal card state (Done / comments) + two-way comment webhook
# ---------------------------------------------------------------------------
CARD_STATE_PATH = ROOT / "portal_card_state.json"
COMMENT_SECRET_PATH = SERVER_DIR / "portal_comment_secret.txt"
PORTAL_WEBHOOK_URL = os.environ.get("PORTAL_WEBHOOK_URL", "")  # optional: AI assistant webhook (disabled in demo)
PORTAL_BOT_REPLY_URL = os.environ.get("PORTAL_BOT_REPLY_URL", "http://127.0.0.1:8800/api/card-comments/bot-reply")
CARD_JSON_MAX_BYTES = 65536
COMMENT_MAX_CHARS = 4000
SIGNATURE_TOLERANCE_SEC = 300
MAX_COMMENTS_PER_CARD = 200
_card_lock = threading.Lock()


def _empty_card_state() -> dict:
    return {"updatedAt": "", "done": {}, "comments": {}, "cards": {}, "need_reply": []}


def read_card_state() -> dict:
    if not CARD_STATE_PATH.is_file():
        return _empty_card_state()
    try:
        data = json.loads(CARD_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return _empty_card_state()
    if not isinstance(data, dict):
        return _empty_card_state()
    for key in ("done", "comments", "cards"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    if not isinstance(data.get("need_reply"), list):
        data["need_reply"] = []
    data["updatedAt"] = str(data.get("updatedAt") or "")
    return data


def write_card_state_atomic(data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    CARD_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="portal_card_state.", suffix=".tmp", dir=str(CARD_STATE_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(CARD_STATE_PATH))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise



# ---------------------------------------------------------------------------
# Confirmed orders (Orders tab) — stored separately from wa_profiles_data.js
# ---------------------------------------------------------------------------
ORDERS_PATH = ROOT / "confirmed_orders.json"
ORDERS_NEW_CUSTOMERS_PATH = ROOT / "orders_new_customers.json"
CUSTOMERS_XLSX = ROOT / "Customers.xlsx"
CUSTOMERS_JS = ROOT / "customers_data.js"
ORDERS_MAX_BYTES = 262144
_orders_lock = threading.Lock()
_customers_file_lock = threading.Lock()


def _empty_orders() -> dict:
    return {"updatedAt": "", "orders": []}


def read_orders() -> dict:
    if not ORDERS_PATH.is_file():
        return _empty_orders()
    try:
        data = json.loads(ORDERS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return _empty_orders()
    if not isinstance(data, dict):
        return _empty_orders()
    items = data.get("orders")
    if not isinstance(items, list):
        items = []
    data["orders"] = [it for it in items if isinstance(it, dict)]
    data["updatedAt"] = str(data.get("updatedAt") or "")
    return data


def write_orders_atomic(data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    ORDERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="confirmed_orders.", suffix=".tmp", dir=str(ORDERS_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(ORDERS_PATH))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _orders_sig() -> str:
    try:
        st = ORDERS_PATH.stat()
        return "%x-%x" % (st.st_mtime_ns // 1000, st.st_size)
    except OSError:
        return ""


def _parse_amount(val):
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val) if float(val).is_integer() else float(val)
    s = re.sub(r"^\s*Rs\s*", "", str(val), flags=re.I)
    s = s.replace(",", "").strip()
    if not s:
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    return int(n) if n.is_integer() else n


def _order_is_cod(order: dict) -> bool:
    t = " ".join(str(order.get(k) or "") for k in ("paymentMethod", "payment_method", "payType", "paymentType"))
    return bool(re.search(r"\bCOD\b|cash on delivery|cash-on-delivery", t, re.I))


def _order_is_received(order: dict) -> bool:
    status = " ".join(str(order.get(k) or "") for k in ("paymentStatus", "collectionStatus", "codCollected", "bankVerified"))
    if _order_is_cod(order):
        collected = str(order.get("codCollected") or "")
        return bool(re.match(r"^(Yes|true)$", collected, re.I) or re.search(r"\b(collected|received|paid|cleared)\b", status, re.I))
    return str(order.get("bankVerified") or "") == "Yes" or bool(
        re.search(r"\b(verified|received|paid|cleared|confirmed)\b", str(order.get("paymentStatus") or ""), re.I)
    )


def _earnings_summary(orders: list) -> dict:
    received = pending = 0
    online = {"count": 0, "booked": 0, "received": 0}
    cod = {"count": 0, "booked": 0, "received": 0}
    for order in orders:
        amt = _parse_amount(order.get("total_pkr", order.get("amountPkr", order.get("amount")))) or 0
        got = _order_is_received(order)
        if _order_is_cod(order):
            bucket = cod
        else:
            bucket = online
        bucket["count"] += 1
        bucket["booked"] += amt
        if got:
            bucket["received"] += amt
            received += amt
        else:
            pending += amt
    return {
        "totalReceived": received,
        "pending": pending,
        "online": online,
        "cod": cod,
    }


def _karachi_date() -> str:
    return _karachi_now()[:10]


def _next_order_id(orders: list) -> str:
    day = _karachi_date().replace("-", "")
    prefix = f"ORD-{day}-"
    n = 0
    for order in orders:
        oid = str(order.get("orderId") or "")
        if oid.startswith(prefix):
            tail = oid[len(prefix):]
            if tail.isdigit():
                n = max(n, int(tail))
    return f"{prefix}{n + 1:03d}"


def _load_customers_bundle() -> dict:
    if not CUSTOMERS_JS.is_file():
        return {"updatedAt": "", "customers": []}
    txt = CUSTOMERS_JS.read_text(encoding="utf-8")
    start = txt.find("{")
    end = txt.rfind("}")
    if start < 0 or end < start:
        return {"updatedAt": "", "customers": []}
    data = json.loads(txt[start:end + 1])
    if not isinstance(data, dict):
        return {"updatedAt": "", "customers": []}
    if not isinstance(data.get("customers"), list):
        data["customers"] = []
    return data


def _write_customers_js_atomic(data: dict) -> None:
    payload = (
        "/* Auto-generated by sync_excel_to_html.py — do not edit by hand. */\n"
        "window.CUSTOMERS_DATA = "
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    CUSTOMERS_JS.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="customers_data.", suffix=".tmp", dir=str(CUSTOMERS_JS.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(CUSTOMERS_JS))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _append_pending_customer(rec: dict) -> None:
    items: list = []
    if ORDERS_NEW_CUSTOMERS_PATH.is_file():
        try:
            raw = json.loads(ORDERS_NEW_CUSTOMERS_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("customers"), list):
                items = [c for c in raw["customers"] if isinstance(c, dict)]
        except Exception:
            items = []
    if not any(str(c.get("id") or "") == rec["id"] for c in items):
        items.append(rec)
    payload = json.dumps({"updatedAt": _karachi_now(), "customers": items}, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix="orders_new_customers.", suffix=".tmp", dir=str(ORDERS_NEW_CUSTOMERS_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(ORDERS_NEW_CUSTOMERS_PATH))
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _try_append_customer_xlsx(rec: dict) -> str:
    try:
        from openpyxl import load_workbook  # type: ignore
    except ImportError:
        return "skipped-no-openpyxl"
    if not CUSTOMERS_XLSX.is_file():
        return "skipped-no-xlsx"
    header_map = {
        "customer id": "id",
        "date added": "dateAdded",
        "name": "name",
        "phone / whatsapp": "phone",
        "city / country": "city",
        "tags": "tags",
        "source": "source",
        "status": "status",
        "comment": "comment",
    }
    tmp_path = None
    try:
        staging = CUSTOMERS_XLSX.with_name("Customers.xlsx.orders-tmp")
        import shutil
        shutil.copy2(CUSTOMERS_XLSX, staging)
        tmp_path = staging
        wb = load_workbook(staging)
        sheet_name = "All Customers" if "All Customers" in wb.sheetnames else wb.sheetnames[0]
        ws = wb[sheet_name]
        headers = []
        for cell in next(ws.iter_rows(min_row=1, max_row=1)):
            key = str(cell.value or "").strip().lower()
            headers.append(header_map.get(key, key))
        values = {
            "id": rec.get("id") or "",
            "dateAdded": rec.get("dateAdded") or "",
            "name": rec.get("name") or "",
            "phone": rec.get("phone") or "",
            "city": rec.get("city") or "",
            "tags": ", ".join(rec.get("tags") or []) if isinstance(rec.get("tags"), list) else str(rec.get("tags") or ""),
            "source": rec.get("source") or "",
            "status": rec.get("status") or "",
            "comment": rec.get("comment") or "",
        }
        row = [values.get(h, "") for h in headers] if headers else list(values.values())
        ws.append(row)
        wb.save(staging)
        wb.close()
        os.replace(str(staging), str(CUSTOMERS_XLSX))
        tmp_path = None
        return "updated"
    except Exception as exc:
        return "error:" + exc.__class__.__name__
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _tags_from_order(body: dict) -> list[str]:
    tags: list[str] = ["WhatsApp"]
    hay = " ".join(
        str(body.get(k) or "")
        for k in ("product", "order_summary", "account", "items", "source")
    )
    if re.search(r"\bKID\b|kids", hay, re.I):
        tags.extend(["KID Hard Copy", "KID"])
    if re.search(r"\bMAG\b|sunrise monthly", hay, re.I) and not re.search(r"kids", hay, re.I):
        tags.extend(["MAG Hard Copy", "MAG"])
    if re.search(r"\bbook|BOOK\b", hay, re.I):
        tags.append("Books")
    account = str(body.get("account") or "")
    if re.search(r"WA-1|Promotion", account, re.I):
        tags.extend(["WA: Promotion", "WA-1"])
    elif re.search(r"WA-2|Book House", account, re.I):
        tags.extend(["WA: Book House", "WA-2"])
    elif re.search(r"WA-4|Kids", account, re.I):
        tags.extend(["WA: Kids Digest", "WA-4"])
    elif re.search(r"WA-3|Sunrise Monthly", account, re.I):
        tags.extend(["WA: Sunrise Monthly", "WA-3"])
    out: list[str] = []
    for tag in tags:
        if tag and tag not in out:
            out.append(tag)
    return out


def _next_customer_id(customers: list) -> str:
    n = 0
    for c in customers:
        cid = str((c or {}).get("id") or "")
        m = re.match(r"CUST-(\d+)$", cid, re.I)
        if m:
            n = max(n, int(m.group(1)))
    return f"CUST-{n + 1:03d}"


def _find_or_create_customer(body: dict) -> tuple[dict | None, bool, str]:
    """Return (customer, created, excel_status)."""
    wanted_id = str(body.get("customerId") or body.get("customer_id") or "").strip()
    phone = str(body.get("phone") or "").strip()
    key = _phone_key(phone)
    with _customers_file_lock:
        data = _load_customers_bundle()
        customers = [c for c in data.get("customers") or [] if isinstance(c, dict)]
        found = None
        if wanted_id:
            found = next((c for c in customers if str(c.get("id") or "") == wanted_id), None)
        if found is None and key:
            for c in customers:
                if _phone_key(c.get("phone")) == key:
                    found = c
                    break
        if found is not None:
            return found, False, "existing"
        if not (phone or str(body.get("customerName") or "").strip()):
            return None, False, "skipped-no-identity"
        rec = {
            "id": _next_customer_id(customers),
            "dateAdded": _karachi_date(),
            "name": str(body.get("customerName") or body.get("name") or "").strip(),
            "phone": phone,
            "city": str(body.get("city") or "").strip(),
            "tags": _tags_from_order(body),
            "source": str(body.get("source") or body.get("account") or "WhatsApp").strip(),
            "status": "Order Confirmed",
            "comment": "Order " + str(body.get("orderId") or "") + " · " + str(body.get("order_summary") or body.get("product") or "").strip(),
        }
        customers.append(rec)
        data["customers"] = customers
        data["updatedAt"] = _karachi_now()
        _write_customers_js_atomic(data)
        excel_status = _try_append_customer_xlsx(rec)
        if excel_status != "updated":
            _append_pending_customer(rec)
        return rec, True, excel_status


def _normalize_order(body: dict, prev: dict | None, order_id: str) -> dict:
    prev = prev or {}
    items = body.get("items", prev.get("items"))
    if items is not None and not isinstance(items, (list, str)):
        items = str(items)
    product = str(body.get("product") or prev.get("product") or "").strip()
    summary = str(body.get("order_summary") or prev.get("order_summary") or "").strip()
    if not summary:
        if isinstance(items, list) and items:
            parts = []
            for it in items:
                if isinstance(it, str):
                    parts.append(it)
                elif isinstance(it, dict):
                    name = str(it.get("name") or it.get("product") or it.get("title") or "").strip()
                    qty = it.get("qty") or it.get("quantity")
                    parts.append(f"{name} × {qty}" if name and qty else name)
            summary = ", ".join(p for p in parts if p)
        elif product:
            qty = body.get("quantity", prev.get("quantity"))
            summary = f"{product} × {qty}" if qty else product
    method_raw = str(body.get("paymentMethod") or body.get("payment_method") or prev.get("paymentMethod") or "").strip()
    if re.search(r"\bCOD\b|cash on delivery", method_raw, re.I):
        method = "COD"
    elif method_raw:
        method = "Payment Slip"
    else:
        method = "Payment Slip" if (body.get("paymentSlipFile") or prev.get("paymentSlipFile")) else ""
    amount = _parse_amount(body.get("total_pkr", body.get("amountPkr", body.get("amount", prev.get("total_pkr", prev.get("amountPkr"))))))
    bank = str(body.get("bankVerified") or prev.get("bankVerified") or "No").strip() or "No"
    pay_status = str(body.get("paymentStatus") or prev.get("paymentStatus") or "").strip()
    if not pay_status:
        if method == "COD":
            pay_status = "collected" if str(body.get("codCollected") or "") in ("Yes", "true") else "pending"
        else:
            pay_status = "verified" if bank == "Yes" else "pending"
    account = str(body.get("account") or prev.get("account") or "WA-1 Promotion").strip() or "WA-1 Promotion"
    now = _karachi_now()
    return {
        "orderId": order_id,
        "orderDate": str(body.get("orderDate") or prev.get("orderDate") or _karachi_date()),
        "customerName": str(body.get("customerName") or prev.get("customerName") or "").strip(),
        "phone": str(body.get("phone") or prev.get("phone") or "").strip(),
        "customerId": str(body.get("customerId") or prev.get("customerId") or "").strip(),
        "account": account,
        "address": str(body.get("address") or prev.get("address") or "").strip(),
        "city": str(body.get("city") or prev.get("city") or "").strip(),
        "product": product,
        "items": items if items is not None else prev.get("items") or [],
        "order_summary": summary,
        "quantity": body.get("quantity", prev.get("quantity")),
        "amountPkr": amount,
        "total_pkr": amount,
        "paymentMethod": method or str(prev.get("paymentMethod") or ""),
        "paymentSlipFile": str(body.get("paymentSlipFile") or prev.get("paymentSlipFile") or "").strip(),
        "bankVerified": bank,
        "paymentStatus": pay_status,
        "codCollected": body.get("codCollected", prev.get("codCollected") or ""),
        "dispatchStatus": str(body.get("dispatchStatus") or prev.get("dispatchStatus") or "Confirmed").strip() or "Confirmed",
        "notes": str(body.get("notes") or prev.get("notes") or "").strip(),
        "source": str(body.get("source") or prev.get("source") or account),
        "createdAt": str(prev.get("createdAt") or now),
        "updatedAt": now,
    }


def _portal_secret() -> str:
    try:
        return COMMENT_SECRET_PATH.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _portal_signature_header(secret: str, raw: bytes) -> str:
    t = str(int(time.time()))
    mac = hmac.new(secret.encode("utf-8"), t.encode("ascii") + b"." + raw, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def _portal_signature_valid(secret: str, header: str, raw: bytes) -> bool:
    if not secret or not header:
        return False
    parts = {}
    for chunk in header.split(","):
        k, _, v = chunk.strip().partition("=")
        if k and v:
            parts.setdefault(k, v.strip())
    t = parts.get("t", "")
    v1 = parts.get("v1", "")
    if not t.isdigit() or not v1:
        return False
    if abs(time.time() - int(t)) > SIGNATURE_TOLERANCE_SEC:
        return False
    expected = hmac.new(secret.encode("utf-8"), t.encode("ascii") + b"." + raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1.lower())


def _portal_bearer_valid(secret: str, header: str) -> bool:
    if not secret or not header.startswith("Bearer "):
        return False
    got = header[len("Bearer "):].strip()
    return hmac.compare_digest(got.encode("utf-8"), secret.encode("utf-8"))


def _clip(value, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _card_meta_from_body(body: dict) -> dict:
    return {
        "card_type": _clip(body.get("card_type"), 40),
        "customer_name": _clip(body.get("customer_name"), 200),
        "phone": _clip(body.get("phone"), 60),
        "account": _clip(body.get("account"), 120),
        "product": _clip(body.get("product"), 200),
        "status_label": _clip(body.get("status_label"), 200),
        "what_happened": _clip(body.get("what_happened"), 1200),
        "next_step": _clip(body.get("next_step"), 600),
    }


def _deliver_portal_comment(card_id: str, comment_id: str) -> None:
    """Background thread: signed webhook POST to AI assistant. Never logs the secret."""
    secret = _portal_secret()
    if not secret:
        print(f"{_karachi_now()} portal-comment: webhook skipped (secret file missing)", flush=True)
        _set_comment_delivery(card_id, comment_id, "failed")
        return
    with _card_lock:
        state = read_card_state()
        thread = list(state["comments"].get(card_id) or [])
        card = dict(state["cards"].get(card_id) or {})
    comment = next((c for c in thread if c.get("id") == comment_id), None)
    if not comment:
        return
    payload = {
        "event": "portal_comment",
        "source": "office-promotion-portal",
        "comment_id": comment_id,
        "card_id": card_id,
        "text": comment.get("text", ""),
        "created_at": comment.get("created_at", ""),
        "card": card,
        "recent_comments": [
            {"author": c.get("author"), "text": c.get("text"), "created_at": c.get("created_at")}
            for c in thread[-8:]
        ],
        "bot_reply_url": PORTAL_BOT_REPLY_URL,
    }
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    result = "failed"
    last_error = "unknown"
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                PORTAL_WEBHOOK_URL,
                data=raw,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "X-Portal-Signature": _portal_signature_header(secret, raw),
                    "User-Agent": "OfficePromotionServer/1.2",
                },
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = getattr(resp, "status", 0)
            if 200 <= int(status) < 300:
                result = "delivered"
                last_error = f"HTTP {status}"
                break
            last_error = f"HTTP {status}"
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
        except Exception as exc:
            last_error = exc.__class__.__name__
        time.sleep(2)
    print(f"{_karachi_now()} portal-comment: webhook {result} comment={comment_id} ({last_error})", flush=True)
    _set_comment_delivery(card_id, comment_id, result)


def _redeliver_pending_comments(max_age_sec: float = 36 * 3600) -> int:
    """Re-send comments whose webhook failed or never completed (pending > 90s)."""
    todo = []
    now_s = time.time()
    with _card_lock:
        state = read_card_state()
        for cid, thread in state["comments"].items():
            if not thread:
                continue
            last = thread[-1]
            if last.get("author") == "bot":
                continue
            d = last.get("delivery") or ""
            if d == "delivered":
                continue
            att = int(last.get("attempts") or 0)
            if att >= 12:
                continue
            if d == "pending":
                try:
                    ts = time.mktime(time.strptime(str(last.get("created_at", ""))[:19], "%Y-%m-%d %H:%M:%S"))
                except Exception:
                    ts = 0
                if now_s - ts < 90:
                    continue
            last["attempts"] = att + 1
            todo.append((cid, last.get("id")))
        if todo:
            write_card_state_atomic(state)
    for cid, mid in todo:
        _deliver_portal_comment(cid, mid)
    return len(todo)


def _comment_retry_loop() -> None:
    time.sleep(20)
    while True:
        try:
            _redeliver_pending_comments()
        except Exception as exc:
            print(f"{_karachi_now()} portal-comment: retry sweep error {exc.__class__.__name__}", flush=True)
        time.sleep(60)


def _set_comment_delivery(card_id: str, comment_id: str, delivery: str) -> None:
    try:
        with _card_lock:
            state = read_card_state()
            for c in state["comments"].get(card_id) or []:
                if c.get("id") == comment_id:
                    c["delivery"] = delivery
            write_card_state_atomic(state)
    except Exception as exc:
        print(f"{_karachi_now()} portal-comment: delivery update failed ({exc.__class__.__name__})", flush=True)


COOKIE_NAME = "op_session"
BLOCKED_NAMES = {
    "public-server",
    "server.py",
    "portal_sessions.json",
    "portal_sessions.tmp",
    "run-server.ps1",
    "config.json",
    "manager_instructions.json",
    "manager_instructions.json.tmp",
    "portal_card_state.json",
    "portal_comment_secret.txt",
    "meta_webhook_config.json",
    "meta_webhook_config.json.tmp",
    "meta_webhook_events.jsonl",
    "meta_webhook.py",
    "social_feed.py",
    "stats_api.py",
    "wa_availability_checked.json",
    "social_feed_static.json",
}
BLOCKED_NAMES.update(promo.BLOCKED)
BLOCKED_SUFFIXES = {".py", ".ps1", ".vbs", ".cmd", ".bat"}

_sessions: dict[str, float] = {}
_sessions_lock = threading.Lock()
_password = "123"
_session_hours = 24
_host = "127.0.0.1"
_port = 8800

_gzip_cache: dict[tuple[str, int, int], bytes] = {}
_gzip_lock = threading.Lock()
_GZIP_SUFFIXES = {".js", ".css", ".html", ".htm", ".json", ".svg", ".md", ".txt", ".xml", ".csv"}
_CACHEABLE_SUFFIXES = {".js", ".css"}
_MIN_GZIP = 512


def gzip_cached(path: Path, data: bytes) -> bytes:
    """Compress once per file version and keep the result in memory."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    with _gzip_lock:
        cached = _gzip_cache.get(key)
        if cached is not None:
            return cached
        for old_key in [k for k in _gzip_cache if k[0] == str(path)]:
            _gzip_cache.pop(old_key, None)
        out = gzip.compress(data, compresslevel=5)
        _gzip_cache[key] = out
        return out


def wants_gzip(accept_encoding: str) -> bool:
    # Honour q=0, otherwise a simple "gzip" token is enough.
    for part in (accept_encoding or "").split(","):
        token, _, rest = part.strip().lower().partition(";")
        if token != "gzip":
            continue
        q = 1.0
        if "q=" in rest:
            try:
                q = float(rest.split("q=", 1)[1].split(";", 1)[0].strip())
            except ValueError:
                q = 1.0
        return q > 0
    return False


def load_config() -> None:
    global _password, _session_hours, _host, _port
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    _password = str(data.get("password", "123"))
    _session_hours = float(data.get("session_hours", 24))
    _host = str(data.get("host", "127.0.0.1"))
    _port = int(data.get("port", 8800))


SESSIONS_PATH = SERVER_DIR / "portal_sessions.json"
_sessions_saved_at = 0.0


def _sessions_load() -> None:
    try:
        data = json.loads(SESSIONS_PATH.read_text(encoding="utf-8"))
        now = time.time()
        with _sessions_lock:
            for tok, exp in (data or {}).items():
                if isinstance(exp, (int, float)) and exp > now:
                    _sessions[str(tok)] = float(exp)
    except Exception:
        pass


def _sessions_save(force: bool = False) -> None:
    global _sessions_saved_at
    now = time.time()
    if not force and now - _sessions_saved_at < 60:
        return
    _sessions_saved_at = now
    try:
        with _sessions_lock:
            snap = dict(_sessions)
        tmp = SESSIONS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(snap), encoding="utf-8")
        os.replace(str(tmp), str(SESSIONS_PATH))
    except Exception:
        pass


def _purge_sessions(now: float) -> None:
    expired = [token for token, exp in _sessions.items() if exp <= now]
    for token in expired:
        _sessions.pop(token, None)


def create_session() -> str:
    token = secrets.token_urlsafe(32)
    with _sessions_lock:
        _purge_sessions(time.time())
        _sessions[token] = time.time() + (_session_hours * 3600)
    _sessions_save(True)
    return token


def session_valid(token: str | None) -> bool:
    if not token:
        return False
    now = time.time()
    with _sessions_lock:
        _purge_sessions(now)
        exp = _sessions.get(token)
        if exp is None:
            return False
        # sliding renewal
        _sessions[token] = now + (_session_hours * 3600)
    _sessions_save()
    return True


def drop_session(token: str | None) -> None:
    if not token:
        return
    with _sessions_lock:
        _sessions.pop(token, None)
    _sessions_save(True)


def passwords_match(given: str) -> bool:
    expected = _password.encode("utf-8")
    got = given.encode("utf-8")
    if len(got) != len(expected):
        # still compare to keep the branch simple; length mismatch is a miss
        secrets.compare_digest(expected, expected)
        return False
    return secrets.compare_digest(expected, got)



PUBLIC_PREFIX = "/office-promotion"


def split_prefix(path: str) -> tuple[str, str]:
    """Return (public_prefix, rest_path). Prefix is used when Funnel is on :443."""
    if path == PUBLIC_PREFIX or path.startswith(PUBLIC_PREFIX + "/"):
        rest = path[len(PUBLIC_PREFIX):] or "/"
        if not rest.startswith("/"):
            rest = "/" + rest
        return PUBLIC_PREFIX, rest
    return "", path


def infer_prefix(handler) -> tuple[str, str]:
    """Tailscale Funnel on :443 strips /office-promotion before proxying.

    Detect that case from the Host header so login forms, redirects, and
    <base href> still use the public prefix. Port 8443 stays at the root.
    """
    raw_path = urlparse(handler.path).path or "/"
    prefix, rest = split_prefix(raw_path)
    if prefix:
        return prefix, rest
    raw_host = (handler.headers.get("X-Forwarded-Host") or handler.headers.get("Host") or "").split(",")[0].strip().lower()
    host, _, port = raw_host.partition(":")
    if port == "8443":
        return "", rest
    if host.endswith(".ts.net") and port in ("", "443"):
        return PUBLIC_PREFIX, rest
    return "", rest


def join_prefix(prefix: str, rest: str) -> str:
    if not rest.startswith("/"):
        rest = "/" + rest
    return (prefix or "") + rest


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex, nofollow" />
  <title>Office Promotion — Login</title>
  <style>
    :root {
      --ink: #10242B;
      --muted: #5B7077;
      --line: #D7E1E4;
      --bg: #F3F6F7;
      --teal: #0F3D4C;
      --teal-2: #16697A;
      --gold: #C4A35A;
      --shadow: 0 8px 24px rgba(16, 36, 43, 0.08);
    }
    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    body {
      min-height: 100vh;
      font-family: "Segoe UI", "Noto Nastaliq Urdu", "Jameel Noori Nastaleeq", system-ui, sans-serif;
      color: var(--ink);
      background:
        radial-gradient(1200px 400px at 10% -10%, #e7f3f5 0%, transparent 55%),
        radial-gradient(900px 300px at 100% 0%, #f8f1e3 0%, transparent 50%),
        var(--bg);
      display: grid;
      place-items: center;
      padding: 24px;
    }
    .card {
      width: min(420px, 100%);
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 20px;
      box-shadow: var(--shadow);
      padding: 28px 28px 24px;
    }
    .mark {
      width: 52px; height: 52px; border-radius: 14px;
      background: linear-gradient(160deg, var(--teal) 0%, var(--teal-2) 100%);
      color: #fff; display: grid; place-items: center;
      font-weight: 700; letter-spacing: 0.04em; font-size: 13px;
      margin-bottom: 16px;
    }
    h1 { margin: 0; font-size: 24px; letter-spacing: -0.03em; }
    .sub { margin: 6px 0 22px; color: var(--muted); font-size: 14px; line-height: 1.45; }
    label { display: block; font-weight: 600; font-size: 13px; margin-bottom: 8px; }
    input[type=password] {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 12px 14px;
      font-size: 16px;
      outline: none;
    }
    input[type=password]:focus { border-color: var(--teal-2); box-shadow: 0 0 0 3px #e6f1f3; }
    button {
      appearance: none; border: 0; cursor: pointer;
      width: 100%; margin-top: 16px;
      background: var(--teal); color: #fff;
      padding: 12px 16px; border-radius: 12px;
      font-weight: 600; font-size: 15px;
      box-shadow: var(--shadow);
    }
    button:hover { background: #14586A; }
    .err {
      background: #FDECEC;
      color: #8A1C1C;
      border-radius: 12px;
      padding: 10px 12px;
      font-size: 13px;
      margin-bottom: 14px;
      display: __ERR_DISPLAY__;
    }
  </style>
</head>
<body>
  <form class="card" method="post" action="__LOGIN_ACTION__" autocomplete="current-password">
    <div class="mark">OP</div>
    <h1>Office Promotion</h1>
    <p class="sub">Customer dashboard is password protected. Enter the office password to continue.</p>
    <div class="err">Wrong password. Please try again.</div>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" required autofocus />
    <button type="submit">Open Dashboard</button>
  </form>
</body>
</html>
"""

LOGOUT_BAR = (
    '<div id="op-logout-bar" style="position:fixed;right:16px;bottom:16px;z-index:9999;'
    'font:600 13px/1.2 Segoe UI,system-ui,sans-serif">'
    '<a href="__LOGOUT_HREF__" style="background:#0F3D4C;color:#fff;text-decoration:none;'
    'padding:10px 14px;border-radius:10px;box-shadow:0 8px 24px rgba(16,36,43,.08)">Log out</a>'
    "</div>"
)

ROBOTS = "User-agent: *\nDisallow: /\n"


def login_html(error: bool = False, prefix: str = "") -> bytes:
    display = "block" if error else "none"
    action = join_prefix(prefix, "/login")
    html = LOGIN_PAGE.replace("__ERR_DISPLAY__", display).replace("__LOGIN_ACTION__", action)
    return html.encode("utf-8")


def is_blocked(path: Path) -> bool:
    try:
        rel = path.resolve().relative_to(ROOT.resolve())
    except ValueError:
        return True
    parts = rel.parts
    if not parts:
        return True
    if parts[0] in BLOCKED_NAMES or parts[0] == "logs":
        return True
    if path.name in BLOCKED_NAMES:
        return True
    if path.suffix.lower() in BLOCKED_SUFFIXES:
        return True
    if meta_webhook.is_sensitive_path(path.name):
        return True
    return False


def resolve_file(url_path: str) -> Path | None:
    rel = unquote(url_path).split("?", 1)[0].split("#", 1)[0]
    rel = rel.lstrip("/")
    if rel == "":
        return (ROOT / "WhatsApp_Profiles_Dashboard.html").resolve()
    candidate = (ROOT / rel).resolve()
    try:
        candidate.relative_to(ROOT.resolve())
    except ValueError:
        return None
    if is_blocked(candidate):
        return None
    return candidate


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "OfficePromotionServer/1.2"
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:
        msg = fmt % args
        # Never log Meta verify tokens or other query-string secrets.
        if "meta-webhook" in msg and "?" in msg:
            msg = re.sub(r"(meta-webhook/?)\?[^ ]*", r"\1?[redacted]", msg)
        print("%s - %s" % (self.log_date_time_string(), msg), flush=True)

    def _prefix_and_rest(self) -> tuple[str, str]:
        return infer_prefix(self)

    def _cookie_token(self) -> str | None:
        raw = self.headers.get("Cookie", "")
        if not raw:
            return None
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except Exception:
            return None
        if COOKIE_NAME not in jar:
            return None
        return jar[COOKIE_NAME].value

    def _authed(self) -> bool:
        return session_valid(self._cookie_token())

    def _wants_html(self) -> bool:
        # Only treat real navigation as HTML. Browsers send */* for scripts
        # and files; those must get 401, not a login-page redirect body.
        accept = (self.headers.get("Accept") or "").lower()
        return "text/html" in accept

    def _set_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")

    def _set_no_store(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, private")
        self.send_header("Pragma", "no-cache")
        self._set_security_headers()

    def _cookie_flags(self) -> str:
        flags = "Path=/; HttpOnly; SameSite=Lax"
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower()
        if proto == "https" or ":8443" in (self.headers.get("Host") or ""):
            flags += "; Secure"
        return flags

    def _set_session_cookie(self, token: str) -> None:
        max_age = int(_session_hours * 3600)
        self.send_header(
            "Set-Cookie",
            f"{COOKIE_NAME}={token}; Max-Age={max_age}; {self._cookie_flags()}",
        )

    def _clear_session_cookie(self) -> None:
        self.send_header(
            "Set-Cookie",
            f"{COOKIE_NAME}=; Max-Age=0; {self._cookie_flags()}",
        )

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        encoding: str | None = None,
        etag: str | None = None,
        cache_control: str | None = None,
        vary: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if encoding:
            self.send_header("Content-Encoding", encoding)
        if vary:
            self.send_header("Vary", vary)
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(body)))
        if cache_control:
            self.send_header("Cache-Control", cache_control)
            if "no-store" in cache_control or "no-cache" in cache_control:
                self.send_header("Pragma", "no-cache")
            self._set_security_headers()
        else:
            self._set_no_store()
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _send_login(self, status: int = 200, error: bool = False, prefix: str = "") -> None:
        self._send_bytes(status, login_html(error=error, prefix=prefix), "text/html; charset=utf-8")

    def _send_redirect(self, location: str, token: str | None = None, clear: bool = False) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self._set_no_store()
        if token:
            self._set_session_cookie(token)
        if clear:
            self._clear_session_cookie()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _deny(self) -> None:
        prefix, rest = infer_prefix(self)
        # Always show the login page for the site root, even if the client
        # did not send Accept: text/html (curl, some in-app browsers).
        if self.command in ("GET", "HEAD") and rest in ("/", "/login", ""):
            self._send_login(200, error=False, prefix=prefix)
            return
        if self._wants_html() and self.command in ("GET", "HEAD"):
            self._send_redirect(join_prefix(prefix, "/"))
            return
        body = b"Unauthorized"
        self._send_bytes(HTTPStatus.UNAUTHORIZED, body, "text/plain; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        raw_path = parsed.path or "/"
        prefix, path = infer_prefix(self)

        if meta_webhook.is_sensitive_path(path) or meta_webhook.is_sensitive_path(raw_path):
            self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain; charset=utf-8")
            return

        if path.rstrip("/") == "/meta-webhook":
            meta_webhook.handle_get(self)
            return

        if path == "/robots.txt" or raw_path == "/robots.txt":
            self._send_bytes(200, ROBOTS.encode("utf-8"), "text/plain; charset=utf-8")
            return

        # /office-promotion -> /office-promotion/
        if raw_path == PUBLIC_PREFIX:
            self._send_redirect(PUBLIC_PREFIX + "/")
            return

        if path == "/logout":
            drop_session(self._cookie_token())
            self._send_redirect(join_prefix(prefix, "/"), clear=True)
            return

        if path == "/login":
            if self._authed():
                self._send_redirect(join_prefix(prefix, "/"))
                return
            self._send_login(200, error=False, prefix=prefix)
            return

        if promo.handle(self, "GET", path):
            return

        if not self._authed():
            self._deny()
            return

        if path == "/api/instructions":
            self._get_instructions()
            return

        if path.rstrip("/") == "/api/card-state":
            self._get_card_state()
            return

        if path.rstrip("/") == "/api/live":
            def _sig(name):
                try:
                    st = (ROOT / name).stat()
                    return "%x-%x" % (st.st_mtime_ns // 1000, st.st_size)
                except OSError:
                    return ""
            self._send_json(200, {"ok": True, "now": _karachi_now(), "build": _dashboard_build(),
                                  "files": {"wa_profiles": _sig("wa_profiles_data.js"), "customers": _sig("customers_data.js"),
                                            "orders": _orders_sig()}})
            return

        if path.rstrip("/") == "/api/orders":
            self._get_orders()
            return

        if path.rstrip("/") == "/api/stats":
            try:
                self._send_json(200, stats_api.get_stats())
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": exc.__class__.__name__})
            return

        if path.rstrip("/") == "/api/social-feed":
            force = "force=1" in (parsed.query or "")
            try:
                self._send_json(200, social_feed.get_feed(force=force))
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": exc.__class__.__name__})
            return

        if path == "/":
            self._serve_dashboard(prefix)
            return

        target = resolve_file(path)
        if target is None or not target.is_file():
            self._send_bytes(404, b"Not found", "text/plain; charset=utf-8")
            return
        self._serve_file(target)

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        prefix, path = infer_prefix(self)
        raw_path = urlparse(self.path).path or "/"
        if meta_webhook.is_sensitive_path(path) or meta_webhook.is_sensitive_path(raw_path):
            self._send_bytes(HTTPStatus.FORBIDDEN, b"Forbidden", "text/plain; charset=utf-8")
            return
        if promo.handle(self, "POST", path):
            return
        if path.rstrip("/") == "/meta-webhook":
            meta_webhook.handle_post(self)
            return
        if path.rstrip("/") == "/meta-reply":
            meta_webhook.handle_reply(self)
            return
        if path == "/api/instructions":
            if not self._authed():
                self._deny()
                return
            self._post_instructions()
            return
        if path.rstrip("/") == "/api/card-comments/bot-reply":
            # Authenticated by shared secret (X-Portal-Signature or Bearer), not by cookie.
            self._post_card_bot_reply()
            return
        if path.rstrip("/") == "/api/need-reply/resolve-by-phone":
            self._post_need_resolve_by_phone()
            return

        if path.rstrip("/") == "/api/need-reply":
            # Bot adds a "Need Reply" card (customer or non-customer important message).
            self._post_need_reply()
            return
        if path.rstrip("/") == "/api/card-state":
            if not self._authed():
                self._deny()
                return
            self._post_card_state()
            return
        if path.rstrip("/") == "/api/orders":
            self._post_orders()
            return
        if path.rstrip("/") == "/api/card-comments":
            if not self._authed():
                self._deny()
                return
            self._post_card_comment()
            return
        if path != "/login":
            self._send_bytes(HTTPStatus.METHOD_NOT_ALLOWED, b"Method not allowed", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length") or "0")
        if length < 0 or length > 4096:
            self._send_bytes(HTTPStatus.BAD_REQUEST, b"Bad request", "text/plain; charset=utf-8")
            return
        raw = self.rfile.read(length) if length else b""
        typ = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        password = ""
        if typ in ("application/x-www-form-urlencoded", ""):
            form = parse_qs(raw.decode("utf-8", errors="replace"), keep_blank_values=True)
            password = (form.get("password") or [""])[0]
        elif typ == "application/json":
            try:
                data = json.loads(raw.decode("utf-8"))
                password = str(data.get("password") or "")
            except Exception:
                password = ""
        prefix, _rest = infer_prefix(self)
        if passwords_match(password):
            token = create_session()
            self._send_redirect(join_prefix(prefix, "/"), token=token)
            return
        self._send_login(401, error=True, prefix=prefix)



    def _orders_request_authed(self, raw: bytes = b"") -> bool:
        if self._authed():
            return True
        secret = _portal_secret()
        return _portal_signature_valid(secret, self.headers.get("X-Portal-Signature") or "", raw) or _portal_bearer_valid(
            secret, self.headers.get("Authorization") or ""
        )

    def _get_orders(self) -> None:
        if not self._orders_request_authed():
            self._deny()
            return
        with _orders_lock:
            data = read_orders()
        orders = data.get("orders") or []
        self._send_json(200, {
            "ok": True,
            "updatedAt": data.get("updatedAt") or "",
            "orders": orders,
            "earnings": _earnings_summary(orders),
        })

    def _post_orders(self) -> None:
        raw, body = self._read_json_body(ORDERS_MAX_BYTES)
        if raw is None:
            return
        if not self._orders_request_authed(raw):
            self._deny()
            return
        with _orders_lock:
            data = read_orders()
            orders = data.get("orders") or []
            wanted_id = str(body.get("orderId") or body.get("id") or "").strip()
            idx = next((i for i, it in enumerate(orders) if str(it.get("orderId") or "") == wanted_id), -1) if wanted_id else -1
            prev = orders[idx] if idx >= 0 else None
            order_id = wanted_id or _next_order_id(orders)
            # Link / create the customer first so the order stores customerId.
            body_for_cust = dict(body)
            body_for_cust["orderId"] = order_id
            if prev:
                for k in ("customerId", "phone", "customerName", "account", "product", "order_summary", "city"):
                    body_for_cust.setdefault(k, prev.get(k))
            cust, created, excel_status = _find_or_create_customer(body_for_cust)
            if cust and cust.get("id"):
                body["customerId"] = cust["id"]
                if not body.get("customerName"):
                    body["customerName"] = cust.get("name") or ""
                if not body.get("phone"):
                    body["phone"] = cust.get("phone") or ""
            order = _normalize_order(body, prev, order_id)
            if idx >= 0:
                orders[idx] = order
            else:
                orders.append(order)
            data["orders"] = orders
            data["updatedAt"] = _karachi_now()
            write_orders_atomic(data)
        self._send_json(200, {
            "ok": True,
            "updatedAt": data["updatedAt"],
            "order": order,
            "customer": cust,
            "customerCreated": created,
            "excelStatus": excel_status,
            "earnings": _earnings_summary(orders),
        })

    def _send_json(self, status: int, payload: dict) -> None:
        body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _get_instructions(self) -> None:
        with _instructions_lock:
            data = read_instructions()
        self._send_json(200, {"ok": True, "updatedAt": data.get("updatedAt") or "", "items": data.get("items") or []})

    def _post_instructions(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        if length < 0 or length > INSTRUCTIONS_MAX_BYTES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        typ = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if typ not in ("application/json", "text/json", ""):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Expected JSON"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid payload"})
            return
        key = str(body.get("id") or body.get("key") or "").strip()
        if not key or len(key) > 500:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Missing id"})
            return
        instruction = body.get("instruction")
        if instruction is None:
            instruction = ""
        if not isinstance(instruction, str):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Instruction must be text"})
            return
        instruction = instruction.strip()
        if len(instruction) > 8000:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Instruction too long"})
            return
        status = str(body.get("status") or ("pending" if instruction else "done")).strip().lower()
        if status not in ("pending", "done"):
            status = "pending" if instruction else "done"
        now = _karachi_now()
        with _instructions_lock:
            data = read_instructions()
            items = data.get("items") or []
            idx = next((i for i, it in enumerate(items) if str(it.get("id") or "") == key), -1)
            if not instruction:
                if idx >= 0:
                    items.pop(idx)
                item = {"id": key, "instruction": "", "status": "done", "updatedAt": now}
            else:
                prev = items[idx] if idx >= 0 else {}
                item = {
                    "id": key,
                    "customerName": str(body.get("customerName") or prev.get("customerName") or ""),
                    "phone": str(body.get("phone") or prev.get("phone") or ""),
                    "account": str(body.get("account") or prev.get("account") or ""),
                    "customerId": str(body.get("customerId") or prev.get("customerId") or ""),
                    "instruction": instruction,
                    "status": status,
                    "createdAt": str(prev.get("createdAt") or now),
                    "updatedAt": now,
                }
                if idx >= 0:
                    items[idx] = item
                else:
                    items.append(item)
            data["items"] = items
            data["updatedAt"] = now
            write_instructions_atomic(data)
        self._send_json(200, {"ok": True, "updatedAt": now, "item": item, "items": items})

    def _read_json_body(self, max_bytes: int = CARD_JSON_MAX_BYTES):
        """Return (raw_bytes, parsed_dict) or (None, None) after sending an error."""
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length < 0 or length > max_bytes:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
            return None, None
        raw = self.rfile.read(length) if length else b"{}"
        typ = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if typ not in ("application/json", "text/json"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Expected JSON"})
            return None, None
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return None, None
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid payload"})
            return None, None
        return raw, body

    def _get_card_state(self) -> None:
        with _card_lock:
            state = read_card_state()
        self._send_json(200, {
            "ok": True,
            "updatedAt": state.get("updatedAt") or "",
            "done": state.get("done") or {},
            "comments": state.get("comments") or {},
            "need_reply": state.get("need_reply") or [],
            "build": _dashboard_build(),
        })

    def _post_card_state(self) -> None:
        raw, body = self._read_json_body()
        if body is None:
            return
        card_id = _clip(body.get("card_id") or body.get("id"), 500)
        if not card_id:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Missing card_id"})
            return
        wanted = _clip(body.get("state") or body.get("status") or "done", 20).lower()
        if wanted not in ("done", "active"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "state must be done or active"})
            return
        now = _karachi_now()
        with _card_lock:
            state = read_card_state()
            if wanted == "done":
                meta = _card_meta_from_body(body)
                state["done"][card_id] = {"done_at": now, "by": "manager", **{k: v for k, v in meta.items() if v}}
                if any(meta.values()):
                    state["cards"][card_id] = {**(state["cards"].get(card_id) or {}), **{k: v for k, v in meta.items() if v}}
            else:
                state["done"].pop(card_id, None)
            state["updatedAt"] = now
            write_card_state_atomic(state)
            done_count = len(state["done"])
        self._send_json(200, {"ok": True, "card_id": card_id, "state": wanted, "updatedAt": now, "done_count": done_count})

    def _post_card_comment(self) -> None:
        raw, body = self._read_json_body()
        if body is None:
            return
        card_id = _clip(body.get("card_id") or body.get("id"), 500)
        text = str(body.get("text") or "").strip()
        if not card_id or not text:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "card_id and text are required"})
            return
        if len(text) > COMMENT_MAX_CHARS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Comment too long"})
            return
        now = _karachi_now()
        comment = {
            "id": "c" + secrets.token_hex(6),
            "author": "manager",
            "text": text,
            "created_at": now,
            "ts": int(time.time()),
            "delivery": "pending",
        }
        meta = _card_meta_from_body(body)
        client_id = _clip(body.get("client_id"), 60)
        if client_id:
            comment["client_id"] = client_id
        with _card_lock:
            state = read_card_state()
            thread = state["comments"].setdefault(card_id, [])
            if client_id:
                dup = next((c for c in thread if c.get("client_id") == client_id), None)
                if dup:
                    self._send_json(200, {"ok": True, "card_id": card_id, "comment": dup, "updatedAt": now, "duplicate": True})
                    return
            thread.append(comment)
            if len(thread) > MAX_COMMENTS_PER_CARD:
                del thread[: len(thread) - MAX_COMMENTS_PER_CARD]
            state["cards"][card_id] = {**(state["cards"].get(card_id) or {}), **{k: v for k, v in meta.items() if v}}
            state["updatedAt"] = now
            write_card_state_atomic(state)
        threading.Thread(target=_deliver_portal_comment, args=(card_id, comment["id"]), daemon=True).start()
        self._send_json(200, {"ok": True, "card_id": card_id, "comment": comment, "updatedAt": now})

    def _post_card_bot_reply(self) -> None:
        secret = _portal_secret()
        length_hdr = self.headers.get("Content-Length") or "0"
        try:
            length = int(length_hdr)
        except ValueError:
            length = -1
        if length < 0 or length > CARD_JSON_MAX_BYTES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        sig = self.headers.get("X-Portal-Signature") or ""
        auth = self.headers.get("Authorization") or ""
        if not (_portal_signature_valid(secret, sig, raw) or _portal_bearer_valid(secret, auth)):
            print(f"{_karachi_now()} portal-comment: bot-reply unauthorized", flush=True)
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = None
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return
        card_id = _clip(body.get("card_id") or body.get("id"), 500)
        text = str(body.get("text") or body.get("message") or "").strip()
        if not card_id or not text:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "card_id and text are required"})
            return
        if len(text) > COMMENT_MAX_CHARS:
            text = text[:COMMENT_MAX_CHARS]
        now = _karachi_now()
        reply = {
            "id": "b" + secrets.token_hex(6),
            "author": "bot",
            "text": text,
            "created_at": now,
            "ts": int(time.time()),
        }
        in_reply_to = _clip(body.get("in_reply_to") or body.get("comment_id"), 60)
        if in_reply_to:
            reply["in_reply_to"] = in_reply_to
        with _card_lock:
            state = read_card_state()
            thread = state["comments"].setdefault(card_id, [])
            thread.append(reply)
            if len(thread) > MAX_COMMENTS_PER_CARD:
                del thread[: len(thread) - MAX_COMMENTS_PER_CARD]
            state["updatedAt"] = now
            write_card_state_atomic(state)
        print(f"{_karachi_now()} portal-comment: bot reply stored reply={reply['id']}", flush=True)
        self._send_json(200, {"ok": True, "card_id": card_id, "comment": reply, "updatedAt": now})

    def _post_need_resolve_by_phone(self) -> None:
        """WA-1 bot replied to a customer: resolve that phone's open Need Reply cards."""
        secret = _portal_secret()
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length < 0 or length > CARD_JSON_MAX_BYTES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        if not (_portal_signature_valid(secret, self.headers.get("X-Portal-Signature") or "", raw)
                or _portal_bearer_valid(secret, self.headers.get("Authorization") or "")):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = None
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return
        pkey = _phone_key(body.get("phone"))
        if len(pkey) < 7:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "phone is required"})
            return
        acct = _clip(body.get("account") or "WA-1 Promotion", 60).lower()
        note = _clip(body.get("note") or body.get("reason") or "Replied on WA-1", 300)
        now = _karachi_now()
        resolved = []
        with _card_lock:
            state = read_card_state()
            for it in state["need_reply"]:
                if not isinstance(it, dict) or str(it.get("status") or "Open") != "Open":
                    continue
                if str(it.get("account") or "").lower() != acct or _phone_key(it.get("phone")) != pkey:
                    continue
                it["status"] = "Resolved"
                it["resolvedAt"] = now
                it["resolvedBy"] = "wa1-bot"
                it["resolveNote"] = note
                cid = "nr:" + str(it.get("id"))
                state["done"][cid] = {"done_at": now, "by": "wa1-bot", "note": note}
                resolved.append(cid)
            for row in _seeded_need_rows():
                if str(row.get("account") or "").lower() != acct or _phone_key(row.get("phone")) != pkey:
                    continue
                if str(row.get("status") or "Open") != "Open":
                    continue
                cid = _seeded_need_id(row)
                if cid in state["done"]:
                    continue
                state["done"][cid] = {"done_at": now, "by": "wa1-bot", "note": note}
                resolved.append(cid)
            if resolved:
                state["updatedAt"] = now
                write_card_state_atomic(state)
        self._send_json(200, {"ok": True, "phone_key": pkey, "resolved": resolved, "count": len(resolved)})

    def _post_need_reply(self) -> None:
        secret = _portal_secret()
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = -1
        if length < 0 or length > CARD_JSON_MAX_BYTES:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Request too large"})
            return
        raw = self.rfile.read(length) if length else b"{}"
        if not (_portal_signature_valid(secret, self.headers.get("X-Portal-Signature") or "", raw)
                or _portal_bearer_valid(secret, self.headers.get("Authorization") or "")):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "Forbidden"})
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = None
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Invalid JSON"})
            return
        summary = _clip(body.get("issue_summary") or body.get("summary"), 1500)
        if not summary:
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "summary is required"})
            return
        now = _karachi_now()
        ctype = _clip(body.get("contact_type"), 30).lower().replace("-", "_").replace(" ", "_")
        if ctype not in ("customer", "non_customer"):
            ctype = "customer"
        item = {
            "id": _clip(body.get("id"), 120) or ("nr" + secrets.token_hex(6)),
            "date": _clip(body.get("date"), 20) or now[:10],
            "account": _clip(body.get("account"), 120) or "WA-1 Promotion",
            "customerId": _clip(body.get("customer_id"), 60),
            "customerName": _clip(body.get("customer_name"), 200) or "Unsaved contact",
            "phone": _clip(body.get("phone"), 60),
            "category": _clip(body.get("category"), 80) or "Other",
            "contactType": ctype,
            "issueSummary": summary,
            "nextStep": _clip(body.get("next_step"), 600),
            "priority": _clip(body.get("priority"), 20) or "High",
            "status": "Open",
            "notes": _clip(body.get("notes"), 2000),
            "addedAt": now,
        }
        with _card_lock:
            state = read_card_state()
            items = [it for it in state["need_reply"] if isinstance(it, dict) and it.get("id") != item["id"]]
            items.append(item)
            state["need_reply"] = items[-500:]
            state["updatedAt"] = now
            write_card_state_atomic(state)
        self._send_json(200, {"ok": True, "item": item})

    def _serve_dashboard(self, prefix: str = "") -> None:
        path = ROOT / "WhatsApp_Profiles_Dashboard.html"
        data = path.read_bytes()
        html = data.decode("utf-8", errors="replace")
        html = html.replace("<head>", '<head>\n  <meta name="op-build" content="%s">' % _dashboard_build(), 1)
        bar = LOGOUT_BAR.replace("__LOGOUT_HREF__", join_prefix(prefix, "/logout"))
        if prefix:
            base = f'<base href="{prefix}/">'
            if "<head>" in html:
                html = html.replace("<head>", "<head>\n  " + base, 1)
            else:
                html = base + html
        if "</body>" in html:
            html = html.replace("</body>", bar + "\n</body>", 1)
        else:
            html += bar
        body = html.encode("utf-8")
        self._send_bytes(200, body, "text/html; charset=utf-8")

    def _serve_file(self, path: Path) -> None:
        data = path.read_bytes()
        suffix = path.suffix.lower()
        ctype, _ = mimetypes.guess_type(str(path))
        if suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif suffix == ".xlsx":
            ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif suffix == ".pdf":
            ctype = "application/pdf"
        elif suffix == ".md":
            ctype = "text/markdown; charset=utf-8"
        elif suffix in {".html", ".htm"}:
            ctype = "text/html; charset=utf-8"
        elif not ctype:
            ctype = "application/octet-stream"
        elif ctype.startswith("text/") and "charset" not in ctype:
            ctype += "; charset=utf-8"

        st = path.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        cacheable = suffix in _CACHEABLE_SUFFIXES
        cache_control = (
            "no-cache, must-revalidate, private"
            if cacheable
            else "no-store, no-cache, must-revalidate, private"
        )

        if cacheable and (self.headers.get("If-None-Match") or "").strip() == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control)
            self.send_header("Vary", "Accept-Encoding")
            self._set_security_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        encoding = None
        body = data
        vary = None
        if (
            suffix in _GZIP_SUFFIXES
            and len(data) >= _MIN_GZIP
            and wants_gzip(self.headers.get("Accept-Encoding") or "")
        ):
            compressed = gzip_cached(path, data)
            # Only send gzip when it is actually smaller.
            if len(compressed) < len(data):
                body = compressed
                encoding = "gzip"
            vary = "Accept-Encoding"

        self._send_bytes(
            200,
            body,
            ctype,
            encoding=encoding,
            etag=etag if cacheable else None,
            cache_control=cache_control,
            vary=vary,
        )


def main() -> None:
    load_config()
    meta_webhook.ensure_config()
    _sessions_load()
    threading.Thread(target=_comment_retry_loop, daemon=True).start()
    # Do not serve this folder through the file handler
    httpd = ThreadingHTTPServer((_host, _port), Handler)
    print(f"Office Promotion server listening on http://{_host}:{_port}", flush=True)
    print(f"Serving locked folder: {ROOT}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Shutting down", flush=True)
        httpd.server_close()


if __name__ == "__main__":
    main()
