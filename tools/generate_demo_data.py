#!/usr/bin/env python3
"""Generate clearly FAKE sample data for the Smart Office CRM demo.

Every name, phone number and message produced here is invented.
Phone numbers use the reserved-looking pattern 0300-0000xxx; names end in
"(Demo)". Run again any time to reset the demo:  python3 tools/generate_demo_data.py
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
rnd = random.Random(42)
TODAY = date(2026, 12, 1)

FIRST = ["Ahmed", "Sara", "Bilal", "Ayesha", "Usman", "Fatima", "Hamza", "Zainab", "Omar", "Hira",
         "Ali", "Maryam", "Hassan", "Amna", "Saad", "Noor", "Faisal", "Iqra", "Danish", "Sana"]
LAST = ["Sample", "Demo", "Test", "Example", "Placeholder"]
CITIES = ["Karachi", "Lahore", "Islamabad", "Rawalpindi", "Multan", "Faisalabad", "Peshawar", "Quetta", "Hyderabad", "Sialkot"]
STATUSES = ["Expired Subscriber"] * 6 + ["Active Subscriber"] * 3 + ["Interested", "Waiting Reply", "Order Placed",
            "Payment Check Needed", "Pre-Customer", "Not Interested", "Delivery Pending"]
ACCOUNTS = [("wa1", "WA-1 Promotion", "WA: Promotion", "Active Reply"),
            ("wa2", "WA-2 Book House", "WA: Book House", "Read-Only"),
            ("wa3", "WA-3 Sunrise Monthly", "WA: Sunrise Monthly", "Read-Only"),
            ("wa4", "WA-4 Kids Digest", "WA: Kids Digest", "Read-Only")]
PRODUCTS = ["MAG Hard Copy", "MAG Web", "KID Hard Copy", "KID Web", "BOOK Books"]


def phone(i: int) -> str:
    return f"0300-0000{i:03d}"


def intl(i: int) -> str:
    return f"+92 300 0000{i:03d}"


def name(i: int) -> str:
    return f"{FIRST[i % len(FIRST)]} {LAST[(i // len(FIRST)) % len(LAST)]} (Demo)"


def day(offset: int) -> str:
    return (TODAY - timedelta(days=offset)).isoformat()


def write_js(path: Path, var: str, data, header: str = "") -> None:
    path.write_text(header + f"window.{var} = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n", encoding="utf-8")


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def customers(n: int = 150) -> list:
    out = []
    for i in range(1, n + 1):
        mag = rnd.random() < 0.8
        kid = rnd.random() < 0.3 or not mag
        tags = []
        src = []
        if mag:
            tags += ["MAG", "MAG Hard Copy", "DB: MAG"]
            src.append("MAG DB")
        if kid:
            tags += ["KID", "KID Hard Copy", "DB: KID"]
            src.append("KID DB")
        status = rnd.choice(STATUSES)
        tags.append("Hard Copy Active" if "Active" in status else "Hard Copy Expire")
        if rnd.random() < 0.35:
            acc = rnd.choice(ACCOUNTS)
            tags += ["WhatsApp", acc[2], acc[1][:4]]
            src.append(f"WhatsApp ({acc[1][5:]})")
        if status == "Interested":
            tags.append("Interested")
        r = {
            "id": f"CUST-{i:03d}",
            "dateAdded": day(rnd.randint(0, 60)),
            "name": name(i),
            "phone": phone(i),
            "city": rnd.choice(CITIES),
            "tags": tags,
            "source": "; ".join(src),
            "status": status,
            "comment": "Fake demo record. " + rnd.choice([
                "Asked about yearly subscription.", "Prefers Urdu replies.", "Wants delivery to office address.",
                "Renewal reminder due next month.", "Sent payment slip (demo).", ""]),
        }
        if i % 12 == 0:
            r.update({"magWebStatus": "Active", "magWebPlan": "Recurring Plan (demo)",
                      "magWebStart": day(200), "magWebExpiry": (TODAY + timedelta(days=165)).isoformat()})
        out.append(r)
    return out


def wa_profiles(custs: list) -> dict:
    def pick():
        return rnd.choice(custs)

    daily, needs, follow, mistakes, chats = [], [], [], [], []
    for k in range(30):
        c, acc = pick(), rnd.choice(ACCOUNTS)
        daily.append({"date": day(k % 5), "account": acc[1], "mode": acc[3], "customerId": c["id"],
                      "customerName": c["name"], "phone": intl(int(c["id"][5:])),
                      "summary": rnd.choice(["Asked for subscription price", "Shared payment slip", "Asked about delivery date",
                                             "Wants back issues", "Asked for the book list"]),
                      "actionTaken": rnd.choice(["Replied with official price", "Logged for staff", "Sent order form"]),
                      "resolutionStatus": rnd.choice(["Logged", "Escalated", "Needs Follow-Up"]), "notes": "Demo entry"})
    for k, cat in enumerate(["Unverified Payment", "Complaint", "Bulk or Stall", "Staff Confirmation", "Other", "Unverified Payment"]):
        c = pick()
        needs.append({"date": day(k), "account": "WA-1 Promotion", "customerId": c["id"], "customerName": c["name"],
                      "phone": intl(int(c["id"][5:])), "category": cat,
                      "issueSummary": f"Demo issue: {cat.lower()} needs a manager decision.",
                      "priority": rnd.choice(["High", "Medium"]), "status": "Open", "notes": "Demo"})
    for k in range(8):
        c = pick()
        follow.append({"customerId": c["id"], "customerName": c["name"], "phone": intl(int(c["id"][5:])),
                       "account": "WA-1 Promotion", "interestedProduct": rnd.choice(PRODUCTS),
                       "interestNote": "Interested after promo message (demo)", "stage": rnd.choice(["Day 1", "Day 3", "Day 7", "Day 15"]),
                       "lastContactDate": day(k + 2), "nextFollowUpDate": day(k - 3), "followUpCount": rnd.randint(1, 4),
                       "status": rnd.choice(["Due", "Overdue", "Open"]), "notes": "Demo"})
    for k, cat in enumerate(["Wrong template sent", "Robotic auto-reply loop", "Stuck on voice notes", "Wrong combined price", "Stalled intro"]):
        c = pick()
        mistakes.append({"number": k + 1, "account": "WA-3 Sunrise Monthly", "customerName": c["name"],
                         "phone": intl(int(c["id"][5:])), "issueCategory": cat,
                         "summary": f"Demo audit finding: {cat.lower()}.", "source": "AI reply audit (demo)"})
    for k in range(10):
        c = pick()
        chats.append({"date": day(k % 4), "platform": rnd.choice(["Facebook", "Instagram"]),
                      "page": rnd.choice(["Sunrise Monthly", "Kids Digest", "Demo Book House"]), "userName": c["name"],
                      "customerId": c["id"], "messageSummary": "Asked how to subscribe (demo)",
                      "replySent": "Shared WhatsApp link (demo)", "leadStatus": rnd.choice(["New", "Warm", "Resolved"]), "notes": "Demo"})
    contact_counts = {a[2]: sum(1 for c in custs if a[2] in c["tags"]) for a in ACCOUNTS}
    profiles = [{"account": a[1], "phone": intl(900 + j), "mode": a[3], "role": "Demo role", "rules": "Demo rules",
                 "auditProgress": "Demo", "folder": f"WhatsApp_Profiles/{a[0]}", "dashboard": "", "masterDatabase": "customers_data.js",
                 "notes": "Demo"} for j, a in enumerate(ACCOUNTS, 1)]
    data = {
        "generatedAt": "2026-12-01 12:00 Asia/Karachi", "source": "tools/generate_demo_data.py (FAKE DATA)",
        "dailyActivity": daily, "needsManager": needs, "followUp": follow, "orders": [], "accountProfiles": profiles,
        "aiMistakes": mistakes, "fbIgChats": chats, "fbIgComments": [], "fbIgFlagged": [], "fbIgMetaAds": [],
    }
    data["counts"] = {k: len(v) for k, v in data.items() if isinstance(v, list)}
    data["contactCounts"] = contact_counts
    data["accounts"] = [{"id": a[0], "account": a[1], "tag": a[2], "phone": intl(900 + j), "phoneSource": "demo",
                         "mode": a[3], "contacts": contact_counts[a[2]]} for j, a in enumerate(ACCOUNTS, 1)]
    data["socialPages"] = [
        {"id": "fb-mag", "platform": "Facebook", "page": "Sunrise Monthly", "url": "https://www.facebook.com/example-sunrise-monthly", "instagram": ""},
        {"id": "fb-kid", "platform": "Facebook", "page": "Kids Digest", "url": "https://www.facebook.com/example-kids-digest", "instagram": ""},
        {"id": "fb-bookhouse", "platform": "Facebook", "page": "Demo Book House", "url": "https://www.facebook.com/example-book-house", "instagram": ""},
        {"id": "ig-mag", "platform": "Instagram", "page": "IG: example-sunrise-monthly", "url": "https://www.instagram.com/example-sunrise-monthly/", "instagram": ""},
    ]
    return data


def orders(custs: list) -> dict:
    out = []
    for k in range(12):
        c = custs[k * 7]
        prod = rnd.choice(["MAG Hard Copy (1 year)", "KID Hard Copy (1 year)", "Book bundle"])
        amt = rnd.choice([2400, 2360, 1500, 3200])
        cod = k % 3 == 0
        out.append({"orderId": f"ORD-202612{(k % 4) + 1:02d}-{k + 1:03d}", "orderDate": day(k % 4), "customerName": c["name"],
                    "phone": c["phone"], "customerId": c["id"], "account": "WA-1 Promotion", "address": f"House {k + 1}, Demo Street",
                    "city": c["city"], "product": prod, "items": prod, "order_summary": f"1 x {prod}", "quantity": 1,
                    "amountPkr": amt, "total_pkr": amt, "paymentMethod": "COD" if cod else "Bank Transfer",
                    "paymentSlipFile": "", "bankVerified": "" if cod else rnd.choice(["Yes", "No"]),
                    "paymentStatus": rnd.choice(["Pending", "Verified"]), "codCollected": rnd.choice(["Yes", "No"]) if cod else "",
                    "dispatchStatus": rnd.choice(["Pending", "Dispatched", "Delivered"]), "notes": "Demo order",
                    "source": "demo", "createdAt": day(k % 4) + " 12:00:00", "updatedAt": day(k % 4) + " 12:00:00"})
    return {"updatedAt": "2026-12-01 12:00:00 Asia/Karachi", "orders": out}


def ideas() -> dict:
    base = [
        ("Year-end renewal drive", ["MAG Hard Copy", "KID Hard Copy"], "Renew expiring subscribers before the new year."),
        ("Kids holiday reading", ["KID Hard Copy", "KID Web"], "Winter-break reading offer for parents."),
        ("Web edition free trial", ["MAG Web"], "Three-month free trial of the web edition."),
        ("School bulk orders", ["KID Hard Copy"], "Introduce bulk copies to schools after verifying contacts."),
        ("Book of the month", ["BOOK Books"], "Highlight one title per month on Status and social pages."),
    ]
    return {"updatedAt": "2026-12-01 12:00 Asia/Karachi", "source": "Demo ideas (fake)", "ideas": [
        {"id": f"IDEA-{i:03d}", "title": t, "products": p, "formatLabel": " + ".join(p), "timing": "Demo timing",
         "hook": h, "summary": h + " (demo)", "source": rnd.choice(["Campaign Research", "Customer Dealings", "Social Media Posts"]),
         "details": "Demo plan: segment the list, send a short message in the allowed time windows, follow up on Day 3 and Day 7, stop on 'Not Interested'."}
        for i, (t, p, h) in enumerate(base, 1)]}


def promo() -> tuple[dict, dict]:
    windows = [{"label": "Morning", "start": "10:00", "end": "12:00"}, {"label": "Evening", "start": "16:00", "end": "18:00"}]
    camps = {"campaigns": [
        {"id": "pc_demo001", "name": "Web edition launch (demo)", "message": "Assalam o Alaikum! Our web edition is live. (demo message)",
         "audience": "wa_db_mag", "channel": "whatsapp", "status": "paused", "daily_limit": 50, "windows": windows,
         "dry_run": True, "image": "", "created_at": "2026-12-01 10:00:00 PKT", "updated_at": "2026-12-01 10:00:00 PKT",
         "history": [{"at": "2026-12-01 10:00:00 PKT", "event": "created (Draft)"}]},
        {"id": "pc_demo002", "name": "Kids winter offer (demo)", "message": "Winter reading for kids. (demo message)",
         "audience": "wa_db_kid", "channel": "whatsapp", "status": "draft", "daily_limit": 50, "windows": windows,
         "dry_run": True, "image": "", "created_at": "2026-12-01 11:00:00 PKT", "updated_at": "2026-12-01 11:00:00 PKT", "history": []},
    ], "settings": {"locked_audiences": ["fb_kid", "fb_bookhouse", "ig_kid", "ig_bookhouse"], "wa_global_daily_cap": 50}}
    status = {"heartbeat": "", "progress": {"pc_demo001": {"total": 120, "sent": 0, "not_on_wa": 0, "skipped": 0, "failed": 0,
              "remaining": 120, "parked": 0, "deferred": 0, "today": 0, "dry_run": 5, "state_text": "Dry run only (demo)", "next_at": ""}},
              "log": [{"at": "2026-12-01 10:05:00", "campaign": "pc_demo001", "to": intl(i), "status": "dry_run", "detail": "demo"} for i in range(1, 6)],
              "audiences": {}}
    return camps, status


def social() -> dict:
    return {"comments": [{"id": f"c{i}", "platform": "Facebook", "page": "Sunrise Monthly", "pageKey": "mag", "commenterName": name(i),
                          "date": day(i), "commentText": "How can I subscribe? (demo)", "bucket": "buying", "status": "Open",
                          "postTitle": "December issue (demo)", "source": "demo", "notes": ""} for i in range(1, 4)],
            "flagged": [], "ads": [], "adSummaries": [], "watching": {}, "limits": ["Demo data only"], "snapshotNote": "Fake demo snapshot"}


def wa_checked(custs: list) -> dict:
    rows = [{"phone": c["phone"], "phone_keys": [c["phone"].replace("-", "")[1:]], "on_whatsapp": "yes" if i % 3 else "no",
             "checked_at": "2026-12-01 09:00", "batch": "demo"} for i, c in enumerate(custs[:60])]
    yes = sum(1 for r in rows if r["on_whatsapp"] == "yes")
    return {"updated_at": "2026-12-01 09:00", "source": "demo", "counts": {"yes": yes, "no": len(rows) - yes, "total": len(rows)}, "phones": rows}


def main() -> None:
    custs = customers()
    write_js(ROOT / "customers_data.js", "CUSTOMERS_DATA", {"updatedAt": "2026-12-01 12:00 Asia/Karachi", "customers": custs},
             "/* FAKE DEMO DATA generated by tools/generate_demo_data.py */\n")
    write_js(ROOT / "wa_profiles_data.js", "WA_PROFILES_DATA", wa_profiles(custs), "/* FAKE DEMO DATA */\n")
    write_js(ROOT / "ideas_data.js", "IDEAS_DATA", ideas(), "/* FAKE DEMO DATA */\n")
    write_json(ROOT / "confirmed_orders.json", orders(custs))
    camps, status = promo()
    write_json(ROOT / "promo_campaigns.json", camps)
    write_json(ROOT / "promo_status.json", status)
    write_json(ROOT / "social_feed_static.json", social())
    write_json(ROOT / "wa_availability_checked.json", wa_checked(custs))
    write_json(ROOT / "portal_card_state.json", {"updatedAt": "", "done": {}, "comments": {}, "cards": {}, "need_reply": []})
    write_json(ROOT / "manager_instructions.json", {"updatedAt": "", "items": []})
    print(f"Wrote fake demo data: {len(custs)} customers")


if __name__ == "__main__":
    main()
