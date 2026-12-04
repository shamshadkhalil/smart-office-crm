# Smart Office CRM: AI-powered automation demo

A working demo of a **customer and promotion CRM for a small publishing office**. It brings customer records, WhatsApp conversations, Facebook/Instagram activity, orders and promo campaigns into one password-protected web portal, with AI assistants handling the routine work.

> **Demo only.** Every name, phone number, order and message in this repository is **fake sample data** made by `tools/generate_demo_data.py`. No real customer data is included.
> The demo login password is **`123`**. It is public on purpose so anyone can open the demo. Never use it in a real deployment.

---

## What it does

| Area | What the portal shows or does |
|---|---|
| **Dashboard / Action Center** | Live counters: unique customers, WhatsApp-verified numbers, open "Need Reply" cards, orders waiting for payment checks, overdue follow-ups, unanswered FB/IG chats |
| **All Contacts** | Master customer database with search, product/status tags, duplicate-aware counts and one-click "Open WhatsApp" |
| **WhatsApp accounts** | One page per business WhatsApp line (active reply or read-only), with daily activity, a follow-up pipeline (Day 1, 3, 7, 15) and escalations to the manager |
| **Need Reply cards** | Issues the AI assistant could not settle alone (payment proof, complaints, bulk orders). Staff mark them done or comment, and comments can be sent to the assistant over a signed webhook |
| **Orders** | Confirmed orders with COD and bank-transfer tracking, payment verification and an earnings summary |
| **FB / Insta / Meta** | Read-only social feed: Messenger chats, important and flagged comments, ad snapshots (Meta Graph API) |
| **Promo Msg** | Campaign manager: audiences, daily limits, time windows, dry-run mode, progress and send log |
| **Ideas** | Campaign ideas library linked to products |
| **AI quality audit** | A log of AI reply mistakes (wrong template, wrong price, reply loops) so the assistant's prompts can be improved |

## Where the AI comes in

- **AI assistants** answer customers on WhatsApp and Meta inboxes within set rules (official prices only, escalate when unsure).
- Every escalation becomes a **Need Reply card** in the portal, and staff decide.
- Staff comments on a card are **pushed to the assistant over a signed (HMAC) webhook**, and the assistant posts its answer back to the card.
- Meta webhooks (new messages and comments) are verified and forwarded to the assistant; replies go back through a token-protected endpoint.
- Sync scripts turn the office's spreadsheets into the portal's data files, so non-technical staff can keep working in Excel.

## Architecture

```mermaid
flowchart LR
    subgraph Office["Office PC"]
        XLS["Excel sheets<br/>(customers, WhatsApp log)"] -->|sync_*.py| DATA["JSON / JS data files"]
        SRV["Python portal server<br/>public-server/server.py"]
        DATA --> SRV
    end
    U["Staff browser<br/>(password login)"] <-->|HTTPS via tunnel| SRV
    SRV -->|"signed webhook<br/>(card comments)"| AI["AI assistant<br/>(automation)"]
    AI -->|"bot-reply API"| SRV
    META["Meta Graph API<br/>FB / IG pages"] -->|"webhook events"| SRV
    SRV -->|"read-only feed"| META
    SRV -->|"forward events"| AI
    AI <-->|"customer chats"| WA["WhatsApp / Messenger customers"]
    PROMO["Promo sender<br/>(not included)"] <-->|"/api/promo/daemon<br/>Bearer token"| SRV
```

**Server modules (`public-server/`)**

| File | Role |
|---|---|
| `server.py` | HTTP server (standard library only): login and sessions, static dashboard files, a blocklist for sensitive files, gzip, APIs for orders, card state, comments, stats and the live feed |
| `stats_api.py` | Headline numbers: duplicate-aware customer count, WhatsApp-verified numbers |
| `meta_webhook.py` | Meta webhook verification (`hub.challenge`), `X-Hub-Signature-256` checks, de-duplication, forwarding to the AI assistant, a protected reply endpoint |
| `social_feed.py` | Read-only Messenger and comments feed over the Graph API, with caching |
| `promo.py` | Campaign API for the UI, plus a token-protected endpoint for an external sender |

**Front end:** single-page dashboards in plain HTML, CSS and JavaScript (`WhatsApp_Profiles_Dashboard.html`, `Customers_Dashboard.html`, `promo_tab.js`). No build step.

## Tech stack

- Python 3.10+ (standard library only for the server; `openpyxl` only for the Excel sync scripts)
- Vanilla JavaScript, HTML and CSS; SheetJS from a CDN for Excel import in the browser
- Meta Graph API and webhooks; HMAC-signed outgoing webhooks
- Runs on Windows or Linux; exposed through a secure tunnel in production

## Run the demo locally

```bash
git clone https://github.com/shamshadkhalil/smart-office-crm.git
cd smart-office-crm
python3 tools/generate_demo_data.py   # optional: reset the fake data
cd public-server
python3 server.py                     # Windows: py -3 server.py
```

Open **http://127.0.0.1:8800** and log in with **`123`**.

The settings are in `public-server/config.json` (host, port, demo password). Optional integrations stay switched off until you set them:

- `PORTAL_WEBHOOK_URL` / `PORTAL_BOT_REPLY_URL` environment variables, plus `public-server/portal_comment_secret.txt`, for the AI comment webhook
- `meta_webhook_config.json` (see `meta_webhook_config.example.json`) for Meta pages
- `public-server/promo_daemon_secret.txt` for an external campaign sender

## Screenshots (fake demo data)

| | |
|---|---|
| ![Login](docs/screenshots/01-login.png) | ![Dashboard](docs/screenshots/02-dashboard.png) |
| ![All contacts](docs/screenshots/04-contacts.png) | ![WhatsApp account](docs/screenshots/05-wa1-need-reply.png) |
| ![Promo campaigns](docs/screenshots/06-promo-campaigns.png) | ![Ideas](docs/screenshots/07-ideas.png) |
| ![Customers dashboard](docs/screenshots/03-customers.png) | |

## What is not in this repository

- **No real data:** no customer lists, phone numbers, orders, payment or bank details, backups or spreadsheets
- **No secrets:** no tokens, keys, webhook URLs, tunnel host names or session files
- **No bulk-messaging automation.** The WhatsApp sender and desktop automation scripts are left out on purpose. Bulk or automated messaging on personal WhatsApp accounts is against WhatsApp's terms; a real deployment should use the official WhatsApp Business Platform (Cloud API) with opt-in templates. The Promo Msg tab here is a campaign manager in dry-run mode.

## Security notes for a real deployment

Use a strong password, add a login rate limit, keep secrets in files outside the web root (already blocked by the server's blocklist), and rotate any token that was ever shared.

## License

All rights reserved. Viewing for evaluation only; see [LICENSE](LICENSE).

---

Want a system like this for your business? Contact **Shamshad Khalil** on GitHub: [@shamshadkhalil](https://github.com/shamshadkhalil).
