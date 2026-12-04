"""Headline stats for the Office Promotion portal (read-only, cached by file mtime).

total customers : records in customers_data.js, minus TRUE duplicates
                  (same normalised phone number AND compatible name).
wa verified     : unique 10-digit numbers confirmed on WhatsApp =
                  numbers that passed the WhatsApp availability check (wa_availability_checked.json, on_whatsapp=yes)
                  + numbers of contacts that chat with the live WA-1 Promotion account (tag 'WA: Promotion').
                  A bare 'WhatsApp' tag or merely having a phone number does NOT count.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUSTOMERS = ROOT / "customers_data.js"
AVAIL = ROOT / "wa_availability_checked.json"
_cache: dict = {}
PLACEHOLDER = re.compile(r"^(|-|—|–|unsaved contact|unnamed|unknown|mag users.*)$", re.I)


def phone_keys(raw) -> list[str]:
    out = []
    for part in re.split(r"[;,/|]|\s&\s|\band\b", str(raw or ""), flags=re.I):
        d = re.sub(r"\D", "", re.sub(r"\(.*?\)", "", part))
        if not d:
            continue
        if d.startswith("0092"):
            d = d[2:]
        if d.startswith("92") and len(d) == 12:
            d = d[2:]
        elif d.startswith("0") and len(d) == 11:
            d = d[1:]
        if len(d) >= 7:
            out.append(d)
    return out


def _nk(n) -> str:
    s = re.sub(r"[^\w\s]", " ", str(n or "").lower())
    s = re.sub(r"\b(mr|mrs|ms|dr|sir|madam)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def name_compat(a, b) -> bool:
    if PLACEHOLDER.match(str(a or "").strip()) or PLACEHOLDER.match(str(b or "").strip()):
        return True
    ka, kb = _nk(a), _nk(b)
    if not ka or not kb or ka == kb:
        return True
    ta, tb = ka.split(), kb.split()
    sh, lo = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return len(sh) >= 2 and all(t in lo for t in sh)


def _compute() -> dict:
    s = CUSTOMERS.read_text(encoding="utf-8")
    data = json.loads(s[s.index("{"): s.rindex("}") + 1])
    rows = data.get("customers", [])
    by_key: dict = {}
    unique = no_phone = 0
    wa1_keys: set = set()
    for c in rows:
        tags = c.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in re.split(r"[,;]", tags)]
        keys = phone_keys(c.get("phone"))
        if "WA: Promotion" in tags:
            wa1_keys.update(k[-10:] for k in keys)
        if not keys:
            no_phone += 1
            unique += 1
            continue
        grp = by_key.setdefault(keys[0], [])
        if any(name_compat(n, c.get("name")) for n in grp):
            continue
        grp.append(c.get("name"))
        unique += 1
    yes, no = set(), set()
    checked = {}
    if AVAIL.is_file():
        checked = json.loads(AVAIL.read_text(encoding="utf-8"))
        for p in checked.get("phones", []):
            tgt = yes if p.get("on_whatsapp") == "yes" else no
            for k in p.get("phone_keys") or []:
                tgt.add(re.sub(r"\D", "", k)[-10:])
    verified = (yes | wa1_keys) - no
    return {
        "customers": {"records": len(rows), "unique": unique, "merged": len(rows) - unique,
                      "distinctNumbers": len(by_key), "noPhone": no_phone,
                      "definition": "Unique people = records minus true duplicates (same phone number AND same/compatible name). Records that only share a number with a different name are different people and stay separate."},
        "waVerified": {"total": len(verified), "availabilityCheckYes": len(yes), "wa1ChatContacts": len(wa1_keys),
                       "wa1NotInCheck": len(wa1_keys - yes), "checkedNo": len(no), "checkSource": checked.get("source", ""), "checkUpdated": checked.get("updated_at", ""),
                       "definition": "Unique numbers confirmed on WhatsApp: passed the WhatsApp availability check, or chat with WA-1 Promotion. A bare WhatsApp tag or just having a phone number does not count."},
        "verifiedKeys": sorted(verified),
        "customersFileUpdated": data.get("updatedAt", ""),
    }


def get_stats() -> dict:
    try:
        mt = (CUSTOMERS.stat().st_mtime_ns, AVAIL.stat().st_mtime_ns if AVAIL.is_file() else 0)
    except OSError:
        mt = (0, 0)
    if _cache.get("mt") != mt:
        _cache["data"] = _compute()
        _cache["mt"] = mt
    return {"ok": True, **_cache["data"]}
