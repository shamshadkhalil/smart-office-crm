"""Read-only social feed for the Office Promotion portal (FB / IG / Meta tabs).

Live part  : Messenger conversations of the 3 authorised pages via Graph API
             (pages_messaging scope, GET only) using tokens in meta_webhook_config.json.
Static part: social_feed_static.json (project root) (comments, flagged items, ads
             snapshot copied from the read-only Meta Business Suite audit; never invented).
Nothing here writes to Meta. Tokens are never logged or returned.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "meta_webhook_config.json"
STATIC_PATH = ROOT / "social_feed_static.json"
GRAPH = "https://graph.facebook.com/v21.0"
CACHE_TTL = 90
PAGES = {
    "100000000000001": {"key": "mag", "label": "Sunrise Monthly", "business": "200000000000001"},
    "100000000000002": {"key": "kid", "label": "Kids Digest", "business": "200000000000002"},
    "100000000000003": {"key": "bookhouse", "label": "Demo Book House", "business": "200000000000003"},
}
PKT = timezone(timedelta(hours=5))
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None, "busy": False}


def _pkt(iso: str) -> str:
    try:
        dt = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S%z").astimezone(PKT)
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return iso or ""


def _now() -> str:
    return datetime.now(PKT).strftime("%Y-%m-%d %H:%M:%S Asia/Karachi")


def _get(url: str) -> dict:
    try:
        with urllib.request.urlopen(url, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8")).get("error", {})
        except Exception:
            err = {}
        return {"error": {"code": err.get("code", e.code), "message": str(err.get("message", "HTTP error"))[:200]}}
    except Exception as e:  # network
        return {"error": {"code": 0, "message": e.__class__.__name__}}


def _tokens() -> dict:
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        t = cfg.get("page_tokens")
        return t if isinstance(t, dict) else {}
    except Exception:
        return {}


def _fetch_page(pid: str, token: str) -> tuple[list, dict]:
    meta = PAGES[pid]
    q = urllib.parse.urlencode({
        "platform": "messenger",
        "fields": "id,updated_time,unread_count,message_count,participants,messages.limit(8){id,created_time,from,message,attachments{mime_type,name},sticker}",
        "limit": 25,
        "access_token": token,
    })
    r = _get(f"{GRAPH}/{pid}/conversations?{q}")
    if "error" in r:
        return [], {"ok": False, "error": f"{r['error'].get('code')}: {r['error'].get('message')}"}
    items = []
    for c in r.get("data", []):
        parts = (c.get("participants") or {}).get("data") or []
        other = next((p for p in parts if str(p.get("id")) != pid), {})
        msgs = []
        for m in reversed((c.get("messages") or {}).get("data") or []):
            frm = m.get("from") or {}
            text = (m.get("message") or "").strip()
            att = (m.get("attachments") or {}).get("data") or []
            if not text:
                text = "[sticker]" if m.get("sticker") else ("[attachment: %s]" % (att[0].get("mime_type") or "file") if att else "[no text]")
            msgs.append({"from": "page" if str(frm.get("id")) == pid else "customer",
                         "name": frm.get("name") or "", "text": text, "time": _pkt(m.get("created_time", ""))})
        if not msgs:
            continue
        last = msgs[-1]
        last_cust = next((m for m in reversed(msgs) if m["from"] == "customer"), None)
        pending = last["from"] == "customer"
        user = other.get("name") or "Unknown"
        items.append({
            "id": "fbmsg:" + str(c.get("id")),
            "platform": "Facebook",
            "page": meta["label"],
            "pageKey": meta["key"],
            "userName": user,
            "date": _pkt(c.get("updated_time", ""))[:10],
            "time": _pkt(c.get("updated_time", "")),
            "messageSummary": (last_cust or last)["text"],
            "lastFrom": last["from"],
            "messages": msgs,
            "unread": int(c.get("unread_count") or 0),
            "messageCount": int(c.get("message_count") or len(msgs)),
            "replySent": ("No — pending (customer wrote last at %s)" % last["time"]) if pending else ("Yes — page replied last at %s" % last["time"]),
            "leadStatus": "Needs reply" if pending else "Replied",
            "source": "Live Graph API (pages_messaging), read-only",
            "link": f"https://business.facebook.com/latest/inbox/all/?business_id={meta['business']}&asset_id={pid}",
            "notes": "",
        })
    return items, {"ok": True, "count": len(items)}


def _build() -> dict:
    static = {}
    try:
        static = json.loads(STATIC_PATH.read_text(encoding="utf-8"))
    except Exception:
        static = {}
    toks = _tokens()
    inbox, status = [], {}
    results: dict = {}

    def _one(pid, tok):
        results[pid] = _fetch_page(pid, tok)

    threads = []
    for pid, meta in PAGES.items():
        tok = toks.get(pid)
        if not tok:
            status[meta["key"]] = {"ok": False, "error": "no page token configured"}
            continue
        t = threading.Thread(target=_one, args=(pid, tok), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(60)
    for pid, meta in PAGES.items():
        if pid in results:
            rows, st = results[pid]
            inbox += rows
            st["checked"] = _now()
            status[meta["key"]] = st
        elif meta["key"] not in status:
            status[meta["key"]] = {"ok": False, "error": "timeout", "checked": _now()}
    return {
        "ok": True,
        "generatedAt": _now(),
        "live": status,
        "inbox": inbox,
        "comments": static.get("comments", []),
        "flagged": static.get("flagged", []),
        "ads": static.get("ads", []),
        "adSummaries": static.get("adSummaries", []),
        "watching": static.get("watching", {}),
        "snapshotNote": static.get("snapshotNote", ""),
        "limits": static.get("limits", []),
    }


def _refresh() -> None:
    try:
        data = _build()
        with _lock:
            _cache["data"] = data
            _cache["at"] = time.time()
    finally:
        with _lock:
            _cache["busy"] = False


def get_feed(force: bool = False) -> dict:
    with _lock:
        data, age, busy = _cache["data"], time.time() - _cache["at"], _cache["busy"]
        need = force or data is None or age > CACHE_TTL
        if need and not busy:
            _cache["busy"] = True
        else:
            need = False
    if need:
        if data is None or force:
            _refresh()
        else:
            threading.Thread(target=_refresh, daemon=True).start()
    with _lock:
        return _cache["data"] or {"ok": True, "generatedAt": _now(), "live": {}, "inbox": [], "comments": [], "flagged": [], "ads": [], "adSummaries": [], "watching": {}}
