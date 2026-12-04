"""Promo Msg campaigns API for the Office Promotion portal.

UI (login cookie):      GET/POST  /api/promo
Box sender daemon:      GET/POST  /api/promo/daemon   (Authorization: Bearer <promo_daemon_secret.txt>)
State files (blocked from static serving): promo_campaigns.json, promo_status.json
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent
ROOT = SERVER_DIR.parent
CAMPAIGNS_PATH = ROOT / "promo_campaigns.json"
STATUS_PATH = ROOT / "promo_status.json"
SECRET_PATH = SERVER_DIR / "promo_daemon_secret.txt"
BLOCKED = {"promo_campaigns.json", "promo_status.json", "promo_daemon_secret.txt",
           "promo_campaigns.json.tmp", "promo_status.json.tmp"}
_lock = threading.Lock()

AUDIENCES = {
    "wa_all": ("whatsapp", "WhatsApp · All numbers"),
    "wa_db_mag": ("whatsapp", "WhatsApp · DB MAG"),
    "wa_db_kid": ("whatsapp", "WhatsApp · DB KID"),
    "wa_wa1": ("whatsapp", "WhatsApp · WA-1 contacts"),
    "fb_mag": ("facebook", "Facebook · Sunrise Monthly"),
    "fb_kid": ("facebook", "Facebook · Kids Digest"),
    "fb_bookhouse": ("facebook", "Facebook · Book House"),
    "ig_mag": ("instagram", "Instagram · sunrisemonthly_demo"),
    "ig_kid": ("instagram", "Instagram · Kids Digest"),
    "ig_bookhouse": ("instagram", "Instagram · Book House"),
}
DEFAULT_LOCKED = ["fb_kid", "fb_bookhouse", "ig_kid", "ig_bookhouse"]
DEFAULT_WINDOWS = [
    {"label": "Morning", "start": "10:00", "end": "12:00"},
    {"label": "Evening", "start": "16:00", "end": "18:00"},
    {"label": "Night", "start": "20:00", "end": "21:30"},
]
STATUSES = {"draft", "running", "paused", "stopped", "completed", "halted"}
WORD_WARN = re.compile(r"jazak|جزاک|rohani|روحانی|spiritual", re.I)
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _now() -> str:
    try:
        from zoneinfo import ZoneInfo
        n = datetime.now(ZoneInfo("Asia/Karachi"))
    except Exception:
        n = datetime.now(timezone(timedelta(hours=5)))
    return n.strftime("%Y-%m-%d %H:%M:%S PKT")


def _atomic_write(path: Path, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(path))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read(path: Path, empty: dict) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else dict(empty)
    except Exception:
        return dict(empty)


def read_campaigns() -> dict:
    d = _read(CAMPAIGNS_PATH, {})
    if not isinstance(d.get("campaigns"), list):
        d["campaigns"] = []
    s = d.get("settings") if isinstance(d.get("settings"), dict) else {}
    s.setdefault("locked_audiences", list(DEFAULT_LOCKED))
    s.setdefault("wa_global_daily_cap", 300)
    d["settings"] = s
    return d


def read_status() -> dict:
    return _read(STATUS_PATH, {"heartbeat": "", "progress": {}, "log": [], "audiences": {}})


def _clip(v, n: int) -> str:
    return str(v if v is not None else "").strip()[:n]


def _windows(raw) -> list:
    out = []
    if isinstance(raw, list):
        for w in raw[:6]:
            if not isinstance(w, dict):
                continue
            a, b = _clip(w.get("start"), 5), _clip(w.get("end"), 5)
            if TIME_RE.match(a) and TIME_RE.match(b) and a < b:
                out.append({"label": _clip(w.get("label"), 30) or "Window", "start": a, "end": b})
    return out or [dict(w) for w in DEFAULT_WINDOWS]


def _apply_fields(c: dict, body: dict) -> list:
    errs = []
    if "name" in body:
        c["name"] = _clip(body.get("name"), 120)
    if "message" in body:
        c["message"] = str(body.get("message") or "").replace("\r\n", "\n").strip()[:4000]
    if "audience" in body:
        a = _clip(body.get("audience"), 30)
        if a not in AUDIENCES:
            errs.append("Audience ghalat hai")
        else:
            c["audience"] = a
            c["channel"] = AUDIENCES[a][0]
    if "daily_limit" in body:
        try:
            c["daily_limit"] = max(1, min(1000, int(body.get("daily_limit"))))
        except (TypeError, ValueError):
            errs.append("Daily limit number hona chahiye")
    if "windows" in body:
        c["windows"] = _windows(body.get("windows"))
    if "dry_run" in body:
        c["dry_run"] = bool(body.get("dry_run"))
    if "image" in body:
        c["image"] = _clip(body.get("image"), 300)
    if not c.get("name"):
        errs.append("Campaign ka naam likhein")
    if not c.get("message"):
        errs.append("Message likhein")
    return errs


def _public(d: dict) -> dict:
    st = read_status()
    return {"ok": True, "campaigns": d["campaigns"], "settings": d["settings"], "audiences_meta": {
        k: {"channel": v[0], "label": v[1]} for k, v in AUDIENCES.items()}, "status": st, "now": _now()}


def _ui_post(body: dict) -> tuple[int, dict]:
    action = _clip(body.get("action"), 20)
    with _lock:
        d = read_campaigns()
        camps = d["campaigns"]
        warn = ""
        if action == "create":
            c = {"id": "pc" + secrets.token_hex(5), "status": "draft", "created_at": _now(), "daily_limit": 300,
                 "windows": [dict(w) for w in DEFAULT_WINDOWS], "audience": "wa_all", "channel": "whatsapp",
                 "dry_run": False, "image": "", "history": []}
            errs = _apply_fields(c, body)
            if errs:
                return 400, {"ok": False, "error": " · ".join(errs)}
            c["updated_at"] = _now()
            c["history"].append({"at": _now(), "event": "created (Draft)"})
            camps.append(c)
        else:
            cid = _clip(body.get("id"), 40)
            c = next((x for x in camps if x.get("id") == cid), None)
            if not c:
                return 404, {"ok": False, "error": "Campaign nahi mili"}
            st = c.get("status")
            if action == "update":
                if st == "running":
                    return 409, {"ok": False, "error": "Pehle Pause karein, phir edit karein"}
                errs = _apply_fields(c, body)
                if errs:
                    return 400, {"ok": False, "error": " · ".join(errs)}
                c["history"].append({"at": _now(), "event": "edited"})
            elif action in ("start", "resume"):
                if st in ("stopped", "completed"):
                    return 409, {"ok": False, "error": "Ye campaign band/mukammal ho chuki hai"}
                if c.get("audience") in d["settings"]["locked_audiences"]:
                    return 409, {"ok": False, "error": "Ye list abhi locked hai (sirf MAG live hai)"}
                c["status"] = "running"
                c.pop("flag", None)
                c["history"].append({"at": _now(), "event": action})
            elif action == "pause":
                if st not in ("running", "halted"):
                    return 409, {"ok": False, "error": "Campaign chal nahi rahi"}
                c["status"] = "paused"
                c["history"].append({"at": _now(), "event": "paused"})
            elif action == "stop":
                c["status"] = "stopped"
                c["history"].append({"at": _now(), "event": "stopped"})
            elif action == "delete":
                if st != "draft":
                    return 409, {"ok": False, "error": "Sirf Draft delete ho sakta hai"}
                camps.remove(c)
            else:
                return 400, {"ok": False, "error": "Unknown action"}
            c["updated_at"] = _now()
            c["history"] = c.get("history", [])[-50:]
        if action in ("create", "update") and WORD_WARN.search(c.get("message", "")):
            warn = "Message mein aisa lafz hai jo hamari style mein mana hai (Jazak Allah / rohani). Shukriya istemal karein."
        _atomic_write(CAMPAIGNS_PATH, d)
        out = _public(d)
        out["warning"] = warn
        return 200, out


def _daemon_ok(handler) -> bool:
    try:
        secret = SECRET_PATH.read_text(encoding="utf-8").strip()
    except Exception:
        return False
    h = handler.headers.get("Authorization") or ""
    if not secret or not h.startswith("Bearer "):
        return False
    return hmac.compare_digest(h[7:].strip().encode(), secret.encode())


def _daemon_post(body: dict) -> tuple[int, dict]:
    with _lock:
        st = read_status()
        st["heartbeat"] = _now()
        for k in ("daemon", "audiences", "wa_today"):
            if k in body:
                st[k] = body[k]
        if isinstance(body.get("progress"), dict):
            st.setdefault("progress", {}).update(body["progress"])
        if isinstance(body.get("log"), list):
            st["log"] = (st.get("log") or []) + body["log"][-200:]
            st["log"] = st["log"][-300:]
        _atomic_write(STATUS_PATH, st)
        changed = False
        d = read_campaigns()
        for u in body.get("campaign_updates") or []:
            c = next((x for x in d["campaigns"] if x.get("id") == u.get("id")), None)
            if not c or u.get("status") not in STATUSES:
                continue
            if u["status"] == "halted" or (u["status"] == "completed" and c.get("status") == "running"):
                c["status"] = u["status"]
                c["flag"] = _clip(u.get("flag"), 500)
                c["updated_at"] = _now()
                c.setdefault("history", []).append({"at": _now(), "event": f"daemon: {u['status']} {c['flag']}"[:200]})
                changed = True
        if isinstance(body.get("import_campaigns"), list):
            ids = {x.get("id") for x in d["campaigns"]}
            for c in body["import_campaigns"]:
                if isinstance(c, dict) and c.get("id") and c["id"] not in ids:
                    d["campaigns"].append(c)
                    changed = True
        if changed:
            _atomic_write(CAMPAIGNS_PATH, d)
        return 200, {"ok": True, "campaigns": d["campaigns"], "settings": d["settings"]}


def handle(handler, method: str, path: str) -> bool:
    """Return True if this module handled the request."""
    p = path.rstrip("/")
    if p not in ("/api/promo", "/api/promo/daemon"):
        return False
    if p == "/api/promo/daemon":
        if not _daemon_ok(handler):
            handler._send_json(403, {"ok": False, "error": "Forbidden"})
            return True
        if method == "GET":
            d = read_campaigns()
            handler._send_json(200, {"ok": True, "campaigns": d["campaigns"], "settings": d["settings"]})
            return True
        raw, body = handler._read_json_body(2_000_000)
        if body is None:
            return True
        code, out = _daemon_post(body)
        handler._send_json(code, out)
        return True
    if not handler._authed():
        handler._deny()
        return True
    if method == "GET":
        handler._send_json(200, _public(read_campaigns()))
        return True
    raw, body = handler._read_json_body(200_000)
    if body is None:
        return True
    code, out = _ui_post(body)
    handler._send_json(code, out)
    return True
