#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Regenerate customers_data.js from Customers.xlsx so the live dashboard
updates instantly on reload.

Writes compact JSON (no pretty-print whitespace) so ~18,000 rows stay
fast to load over Tailscale Funnel and on mobile.

Usage (Office PC office laptop):
    python3 "sync_excel_to_html.py"

Usage (box mirror):
    python3 /workspace/office-promotion/sync_excel_to_html.py

Requires: Python 3 + openpyxl  (pip install openpyxl)
If openpyxl is not installed, the dashboard can still be updated with the
"Load / Sync Customers.xlsx" button in Customers_Dashboard.html.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from openpyxl import load_workbook
except ImportError:
    print("openpyxl is not installed. Install it with:\n    pip install openpyxl")
    sys.exit(1)

HERE = Path(__file__).resolve().parent
XLSX = HERE / "Customers.xlsx"
OUT = HERE / "customers_data.js"

MASTER = "All Customers"
CATEGORY_SHEETS = [
    "All Customers",
    "MAG Web",
    "MAG Hard Copy",
    "KID Web",
    "KID Hard Copy",
    "BOOK Books",
]
SHEET_DEFAULT_TAG = {
    "MAG Web": "MAG Web",
    "MAG Hard Copy": "MAG Hard Copy",
    "KID Web": "KID Web",
    "KID Hard Copy": "KID Hard Copy",
    "BOOK Books": "Books",
}
HEADERS = {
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


def cell_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value).strip()


def split_tags(raw: str) -> list[str]:
    if not raw:
        return []
    seen = []
    for part in raw.replace(";", ",").split(","):
        tag = " ".join(part.split())
        if tag and tag not in seen:
            seen.append(tag)
    return seen


def row_is_empty(record: dict) -> bool:
    return not any(
        [
            record.get("id"),
            record.get("dateAdded"),
            record.get("name"),
            record.get("phone"),
            record.get("city"),
            record.get("tags"),
            record.get("source"),
            record.get("status"),
            record.get("comment"),
        ]
    )


def fingerprint(record: dict) -> str:
    if record.get("id"):
        return "id:" + record["id"].lower()
    key = "|".join(
        [
            record.get("name", "").lower(),
            record.get("phone", "").lower(),
            record.get("dateAdded", ""),
        ]
    )
    return "row:" + key


def read_sheet(ws, sheet_name: str) -> list[dict]:
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = [cell_str(c).lower() for c in rows[0]]
    index = {}
    for i, name in enumerate(header):
        if name in HEADERS:
            index[HEADERS[name]] = i
    if "name" not in index and "phone" not in index:
        return []

    out = []
    for raw in rows[1:]:
        def get(key: str) -> str:
            i = index.get(key)
            if i is None or i >= len(raw):
                return ""
            return cell_str(raw[i])

        record = {
            "id": get("id"),
            "dateAdded": get("dateAdded"),
            "name": get("name"),
            "phone": get("phone"),
            "city": get("city"),
            "tags": split_tags(get("tags")),
            "source": get("source"),
            "status": get("status"),
            "comment": get("comment"),
            "sheet": sheet_name,
        }
        if row_is_empty(record):
            continue
        default_tag = SHEET_DEFAULT_TAG.get(sheet_name)
        if default_tag and default_tag not in record["tags"]:
            # Keep the person's own tags; only hint the sheet if they entered
            # a row on a category tab with no product tag at all.
            product_tags = {
                "MAG Web",
                "MAG Hard Copy",
                "KID Web",
                "KID Hard Copy",
                "Books",
            }
            if not (set(record["tags"]) & product_tags):
                record["tags"] = record["tags"] + [default_tag]
        out.append(record)
    return out


def merge_customers(by_sheet: dict[str, list[dict]]) -> list[dict]:
    """Prefer All Customers as the master list. Add unique rows from other tabs."""
    merged: list[dict] = []
    seen: set[str] = set()
    for sheet in CATEGORY_SHEETS:
        for record in by_sheet.get(sheet, []):
            fp = fingerprint(record)
            if fp in seen and not fp.startswith("row:|"):
                continue
            # Avoid collapsing many truly-empty-key rows together
            if fp.startswith("row:|") and not record.get("name") and not record.get("phone"):
                fp = fp + "|" + str(len(merged))
            if fp in seen:
                continue
            seen.add(fp)
            merged.append(record)
    return merged


def compact_customer(record: dict) -> dict:
    """Drop empty optional fields and the helper 'sheet' key to keep JS small."""
    out = {"id": record.get("id") or ""}
    for key in ("dateAdded", "name", "phone", "city"):
        val = record.get(key) or ""
        if val:
            out[key] = val
    out["tags"] = list(record.get("tags") or [])
    for key in ("source", "status", "comment"):
        val = record.get(key) or ""
        if val:
            out[key] = val
    return out


def js_payload(customers: list[dict]) -> str:
    now = datetime.now(ZoneInfo("Asia/Karachi")).strftime("%Y-%m-%d %H:%M Asia/Karachi")
    data = {"updatedAt": now, "customers": [compact_customer(c) for c in customers]}
    # Compact JSON — 18,000+ rows must stay small enough for Tailscale Funnel / mobile.
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return (
        "/* Auto-generated by sync_excel_to_html.py — do not edit by hand. */\n"
        "window.CUSTOMERS_DATA = "
        + body
        + ";\n"
    )


def main() -> int:
    if not XLSX.exists():
        print(f"Could not find {XLSX}")
        return 1
    wb = load_workbook(XLSX, data_only=True, read_only=True)
    by_sheet: dict[str, list[dict]] = {}
    for name in CATEGORY_SHEETS:
        if name in wb.sheetnames:
            by_sheet[name] = read_sheet(wb[name], name)
        else:
            by_sheet[name] = []
    wb.close()
    customers = merge_customers(by_sheet)
    OUT.write_text(js_payload(customers), encoding="utf-8")
    print(f"Updated {OUT}")
    print(f"Customers written: {len(customers)}")
    print(f"updatedAt: {datetime.now(ZoneInfo('Asia/Karachi')).strftime('%Y-%m-%d %H:%M Asia/Karachi')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
