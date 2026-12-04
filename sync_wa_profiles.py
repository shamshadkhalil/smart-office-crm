#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Regenerate wa_profiles_data.js from WhatsApp_Profiles.xlsx so the
WhatsApp & Social CRM dashboard updates instantly on reload.

Usage (Office PC office laptop):
    python3 "sync_wa_profiles.py"

Usage (box mirror):
    python3 /workspace/office-promotion/sync_wa_profiles.py

Requires: Python 3 + openpyxl
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from openpyxl import load_workbook
except ImportError:
    print("openpyxl is not installed. Install it with:\n    pip install openpyxl")
    sys.exit(1)

HERE = Path(__file__).resolve().parent
XLSX = HERE / "WhatsApp_Profiles.xlsx"
OUT = HERE / "wa_profiles_data.js"
TZ = ZoneInfo("Asia/Karachi")

SHEET_KEYS = {
    "Daily Activity Log": "dailyActivity",
    "Needs Manager": "needsManager",
    "Follow-Up Pipeline": "followUp",
    "Orders & Slips": "orders",
    "Account Profiles": "accountProfiles",
    "AI Mistakes Summary": "aiMistakes",
    "FB & IG Chats": "fbIgChats",
    "FB & IG Important Comments": "fbIgComments",
    "FB_IG_Flagged_Comments": "fbIgFlagged",
    "FB_IG_Meta_Ads": "fbIgMetaAds",
}

# Map spreadsheet headers to stable JS keys
HEADER_MAP = {
    "date": "date",
    "date / time": "dateTime",
    "account": "account",
    "mode": "mode",
    "customer id": "customerId",
    "customer name": "customerName",
    "phone": "phone",
    "summary / issue": "summary",
    "action taken": "actionTaken",
    "resolution status": "resolutionStatus",
    "notes": "notes",
    "category": "category",
    "issue summary": "issueSummary",
    "priority": "priority",
    "status": "status",
    "interested product": "interestedProduct",
    "interest note": "interestNote",
    "stage": "stage",
    "last contact date": "lastContactDate",
    "next follow-up date": "nextFollowUpDate",
    "follow-up count": "followUpCount",
    "order id": "orderId",
    "order date": "orderDate",
    "full postal address": "address",
    "city": "city",
    "product/plan": "product",
    "amount (pkr)": "amountPkr",
    "payment method": "paymentMethod",
    "payment slip file": "paymentSlipFile",
    "bank verified": "bankVerified",
    "dispatch status": "dispatchStatus",
    "role": "role",
    "rules": "rules",
    "audit progress": "auditProgress",
    "folder": "folder",
    "dashboard": "dashboard",
    "master database": "masterDatabase",
    "#": "number",
    "issue category": "issueCategory",
    "summary": "summary",
    "source": "source",
    "platform": "platform",
    "page": "page",
    "user name / handle": "userName",
    "message summary": "messageSummary",
    "reply sent": "replySent",
    "lead status": "leadStatus",
    "post topic/link": "postTopic",
    "commenter name": "commenterName",
    "comment text": "commentText",
    "bucket": "bucket",
    "public reply sent": "publicReplySent",
    "moved to dm/wa": "movedToDmWa",
    "flag id": "flagId",
    "approved page": "approvedPage",
    "post title / snippet": "postTitle",
    "post url": "postUrl",
    "exact comment text": "exactCommentText",
    "recommended action": "recommendedAction",
    "moderation status": "moderationStatus",
    "campaign name": "campaignName",
    "objective": "objective",
    "daily/total budget": "budget",
    "reach / leads": "reachLeads",
    "start–end date": "startEndDate",
    "start-end date": "startEndDate",
}


def cell_value(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        if value.hour or value.minute or value.second:
            return value.strftime("%Y-%m-%d %H:%M")
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (int, float)):
        return value
    return str(value).strip()


def is_empty_row(values):
    texts = [str(v).strip() for v in values if v not in (None, "")]
    if not texts:
        return True
    joined = " ".join(texts).lower()
    if joined.startswith("no rows seeded"):
        return True
    if joined.startswith("awaiting first meta business suite"):
        return True
    return False


def read_sheet(ws):
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    # Header is the first row that looks like a header (row 3 in our workbook,
    # but be tolerant if the banner rows shift).
    header_idx = None
    headers = []
    for i, row in enumerate(rows):
        cells = [cell_value(c) for c in row]
        lowered = [c.lower() for c in cells if c]
        if not lowered:
            continue
        if any(h in HEADER_MAP or h in ("date", "account", "flag id", "order id", "customer id", "platform") for h in lowered):
            # Require at least 3 mapped headers
            mapped = sum(1 for c in cells if c and c.lower() in HEADER_MAP)
            if mapped >= 3:
                header_idx = i
                headers = cells
                break
    if header_idx is None:
        return []

    keys = []
    for h in headers:
        key = HEADER_MAP.get((h or "").strip().lower())
        keys.append(key)

    out = []
    for row in rows[header_idx + 1:]:
        values = [cell_value(c) for c in row]
        # pad
        if is_empty_row(values):
            continue
        item = {}
        any_val = False
        for key, val in zip(keys, values):
            if not key:
                continue
            item[key] = val
            if val not in ("", None):
                any_val = True
        if any_val:
            out.append(item)
    return out



WA_ACCOUNT_META = [
    {
        "id": "wa1",
        "account": "WA-1 Promotion",
        "tag": "WA: Promotion",
        "mode": "Active Reply",
        "phone": "+92 300 0000001",
        "phoneSource": "confirmed",
    },
    {
        "id": "wa2",
        "account": "WA-2 Book House",
        "tag": "WA: Book House",
        "mode": "Read-Only",
        "phone": "+92 300 0000002",
        "phoneSource": "public-listing",
    },
    {
        "id": "wa3",
        "account": "WA-3 Sunrise Monthly",
        "tag": "WA: Sunrise Monthly",
        "mode": "Read-Only",
        "phone": "+92 300 0000003",
        "phoneSource": "public-listing",
    },
    {
        "id": "wa4",
        "account": "WA-4 Kids Digest",
        "tag": "WA: Kids Digest",
        "mode": "Read-Only",
        "phone": "+92 300 0000004",
        "phoneSource": "public-listing",
    },
]


def is_real_phone(value: object) -> bool:
    text = str(value or "").strip()
    if not text or re.search(r"to be confirmed|not recorded|n/?a", text, re.I):
        return False
    return bool(re.search(r"(\+?92|0)[\s-]*3\d{2}[\s-]*\d{7}", text))


def load_customer_tag_counts() -> dict[str, int]:
    """Live WA-tag counts from customers_data.js so dashboard cards are never 0 while that file loads."""
    src = HERE / "customers_data.js"
    counts = {item["tag"]: 0 for item in WA_ACCOUNT_META}
    if not src.exists():
        return counts
    raw = src.read_text(encoding="utf-8")
    match = re.search(r"window\.CUSTOMERS_DATA\s*=\s*(\{.*\})\s*;?\s*$", raw, re.S)
    if not match:
        return counts
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return counts
    wanted = set(counts)
    for row in payload.get("customers") or []:
        tags = row.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in re.split(r"[,;]", tags) if t.strip()]
        for tag in tags:
            if tag in wanted:
                counts[tag] += 1
    return counts


def build_accounts(account_profiles: list[dict], tag_counts: dict[str, int]) -> list[dict]:
    by_name = {str(r.get("account") or "").strip(): r for r in account_profiles}
    accounts = []
    for meta in WA_ACCOUNT_META:
        rec = by_name.get(meta["account"]) or {}
        sheet_phone = rec.get("phone")
        phone = str(sheet_phone).strip() if is_real_phone(sheet_phone) else meta["phone"]
        source = meta["phoneSource"]
        if is_real_phone(sheet_phone):
            # Keep confirmed only for the known WA-1 number; other sheet values stay public-listing unless already confirmed.
            if meta["phoneSource"] == "confirmed" or phone == "+92 300 0000001":
                source = "confirmed"
            else:
                source = rec.get("phoneSource") or "public-listing"
        accounts.append({
            "id": meta["id"],
            "account": meta["account"],
            "tag": meta["tag"],
            "phone": phone,
            "phoneSource": source,
            "mode": rec.get("mode") or meta["mode"],
            "contacts": int(tag_counts.get(meta["tag"]) or 0),
        })
    return accounts


def main():
    if not XLSX.exists():
        print(f"Missing {XLSX}")
        sys.exit(1)
    wb = load_workbook(XLSX, data_only=True, read_only=True)
    data = {
        "generatedAt": datetime.now(TZ).strftime("%Y-%m-%d %H:%M Asia/Karachi"),
        "source": str(XLSX.name),
    }
    counts = {}
    for sheet_name, key in SHEET_KEYS.items():
        if sheet_name in wb.sheetnames:
            records = read_sheet(wb[sheet_name])
        else:
            records = []
        data[key] = records
        counts[key] = len(records)
    data["counts"] = counts
    tag_counts = load_customer_tag_counts()
    data["contactCounts"] = tag_counts
    data["accounts"] = build_accounts(data.get("accountProfiles") or [], tag_counts)
    data["socialPages"] = [
        {
            "id": "fb-mag",
            "platform": "Facebook",
            "page": "Sunrise Monthly",
            "url": "https://www.facebook.com/example-sunrise-monthly",
            "instagram": "sunrisemonthly_demo",
        },
        {
            "id": "fb-kid",
            "platform": "Facebook",
            "page": "Kids Digest",
            "url": "https://www.facebook.com/example-kids-digest",
            "instagram": "kidsdigest-demo",
        },
        {
            "id": "fb-bookhouse",
            "platform": "Facebook",
            "page": "Demo Book House",
            "url": "https://www.facebook.com/example-book-house",
            "instagram": "",
        },
        {
            "id": "ig-mag",
            "platform": "Instagram",
            "page": "IG: sunrisemonthly_demo",
            "url": "https://www.instagram.com/example-sunrise-monthly/",
            "instagram": "sunrisemonthly_demo",
        },
    ]
    wb.close()

    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text("window.WA_PROFILES_DATA = " + payload + ";\n", encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size} bytes)")
    print("Counts:", counts)
    print("Contact counts:", tag_counts)
    print("Accounts:", data["accounts"])
    print("Generated at", data["generatedAt"])


if __name__ == "__main__":
    main()
