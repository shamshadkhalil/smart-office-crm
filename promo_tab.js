/* Promo Msg tab for the Office Promotion portal. Exposes window.renderPromo(root). */
(function () {
  "use strict";
  const API = "api/promo";
  const CSS = `
  #pm-root{--pm-wa:#16a34a;--pm-fb:#1d4ed8;--pm-ig:#c026d3;font-size:16.5px}
  #pm-root .pm-hero{position:relative;overflow:hidden;border-radius:20px;padding:22px 24px;color:#fff;
    background:linear-gradient(120deg,#0f766e,#4f46e5,#0d9488);background-size:220% 220%;animation:pmGrad 9s ease infinite;
    box-shadow:0 14px 34px rgba(79,70,229,.25);margin-bottom:18px}
  #pm-root .pm-hero h3{margin:0;font-size:26px;font-weight:800;letter-spacing:-.02em}
  #pm-root .pm-hero p{margin:6px 0 0;font-size:15.5px;opacity:.92}
  #pm-root .pm-hero .pm-chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
  #pm-root .pm-chip{display:inline-flex;align-items:center;gap:7px;background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.28);
    padding:6px 12px;border-radius:999px;font-weight:700;font-size:14px}
  #pm-root .pm-dot{width:9px;height:9px;border-radius:50%;background:#34d399;animation:pulseDot 1.8s ease-out infinite}
  #pm-root .pm-dot.off{background:#f87171;animation:none}
  @keyframes pmGrad{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
  @keyframes pmIn{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
  @keyframes pmStripe{from{background-position:0 0}to{background-position:40px 0}}
  #pm-root .pm-card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:18px 20px;box-shadow:var(--shadow);
    margin-bottom:14px;animation:pmIn .35s ease both;transition:transform .2s ease,box-shadow .2s ease}
  #pm-root .pm-card:hover{transform:translateY(-2px);box-shadow:0 14px 30px rgba(15,23,42,.1)}
  #pm-root .pm-row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
  #pm-root .pm-name{font-size:20px;font-weight:800;letter-spacing:-.02em}
  #pm-root .pm-sub{color:var(--muted);font-size:14.5px;font-weight:600;margin-top:2px}
  #pm-root .pm-st{display:inline-flex;align-items:center;gap:7px;padding:5px 12px;border-radius:999px;font-weight:800;font-size:13.5px;text-transform:uppercase;letter-spacing:.04em}
  #pm-root .st-draft{background:#f1f5f9;color:#475569}#pm-root .st-paused{background:#fffbeb;color:#b45309}
  #pm-root .st-running{background:#ecfdf5;color:#047857}#pm-root .st-stopped{background:#f1f5f9;color:#64748b}
  #pm-root .st-completed{background:#eff6ff;color:#1d4ed8}#pm-root .st-halted{background:#fff1f2;color:#be123c}
  #pm-root .pm-bar{height:14px;border-radius:999px;background:#eef2f7;overflow:hidden;margin:14px 0 10px}
  #pm-root .pm-bar>i{display:block;height:100%;border-radius:999px;background:linear-gradient(90deg,#14b8a6,#6366f1);transition:width .8s ease}
  #pm-root .pm-bar.run>i{background-image:linear-gradient(45deg,rgba(255,255,255,.25) 25%,transparent 25%,transparent 50%,rgba(255,255,255,.25) 50%,rgba(255,255,255,.25) 75%,transparent 75%),linear-gradient(90deg,#14b8a6,#6366f1);background-size:40px 40px,100% 100%;animation:pmStripe 1s linear infinite}
  #pm-root .pm-stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));gap:10px}
  #pm-root .pm-stat{background:#f8fafc;border:1px solid var(--line);border-radius:14px;padding:10px 12px}
  #pm-root .pm-stat b{display:block;font-size:24px;font-weight:800;letter-spacing:-.03em}
  #pm-root .pm-stat span{color:var(--muted);font-size:12.5px;font-weight:800;text-transform:uppercase;letter-spacing:.04em}
  #pm-root .pm-btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}
  #pm-root .pm-btn{appearance:none;border:0;cursor:pointer;border-radius:12px;padding:10px 16px;font-weight:800;font-size:15px;color:#fff;
    transition:transform .15s ease,box-shadow .15s ease,opacity .15s}
  #pm-root .pm-btn:hover{transform:translateY(-1px)}#pm-root .pm-btn:disabled{opacity:.45;cursor:not-allowed;transform:none}
  #pm-root .b-start{background:linear-gradient(180deg,#16a34a,#15803d)}#pm-root .b-pause{background:linear-gradient(180deg,#f59e0b,#d97706)}
  #pm-root .b-stop{background:linear-gradient(180deg,#e11d48,#be123c)}#pm-root .b-edit{background:#fff;color:var(--ink);border:1px solid var(--line)}
  #pm-root .b-main{background:linear-gradient(180deg,#0f766e,#0d5e58);font-size:16px;padding:12px 20px}
  #pm-root .pm-form label{display:block;font-weight:800;font-size:14.5px;margin:14px 0 6px}
  #pm-root .pm-form input[type=text],#pm-root .pm-form input[type=number],#pm-root .pm-form input[type=time],#pm-root .pm-form textarea{
    width:100%;border:1px solid var(--line);border-radius:12px;padding:11px 13px;font-size:16px;background:#fff}
  #pm-root .pm-form textarea{min-height:170px;line-height:1.7;font-size:17px;resize:vertical}
  #pm-root .pm-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
  #pm-root .pm-tile{appearance:none;cursor:pointer;text-align:left;border:2px solid var(--line);background:#fff;border-radius:14px;padding:12px 14px;
    font-weight:800;font-size:16px;transition:all .18s ease}
  #pm-root .pm-tile small{display:block;color:var(--muted);font-weight:700;font-size:13px;margin-top:3px}
  #pm-root .pm-tile:hover{transform:translateY(-2px)}
  #pm-root .pm-tile.on{border-color:#0f766e;background:#f0fdfa;box-shadow:0 0 0 3px rgba(13,148,136,.15)}
  #pm-root .pm-tile.wa.on{border-color:var(--pm-wa)}#pm-root .pm-tile.fb.on{border-color:var(--pm-fb);background:#eff6ff}#pm-root .pm-tile.ig.on{border-color:var(--pm-ig);background:#fdf4ff}
  #pm-root .pm-tile.lock{opacity:.6;cursor:not-allowed}
  #pm-root .pm-win{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;align-items:center;margin-bottom:6px}
  #pm-root .pm-note{background:#fffbeb;border:1px solid #fde68a;color:#92400e;border-radius:12px;padding:10px 12px;font-weight:700;font-size:14.5px;margin-top:10px}
  #pm-root .pm-flag{background:#fff1f2;border:1px solid #fecdd3;color:#be123c;border-radius:12px;padding:10px 12px;font-weight:800;margin-top:10px}
  #pm-root .pm-msg{white-space:pre-wrap;direction:auto;unicode-bidi:plaintext;background:#f8fafc;border-radius:12px;padding:12px;font-size:17px;line-height:1.8}
  #pm-root table{width:100%;border-collapse:collapse;font-size:14.5px}#pm-root td,#pm-root th{padding:7px 8px;border-bottom:1px solid var(--line);text-align:left}
  #pm-root .pm-empty{text-align:center;color:var(--muted);padding:26px;font-weight:700}
  `;
  let data = null, timer = null, formOpen = false, editId = null, busy = false;
  let draft = { channel: "whatsapp", audience: "wa_all" };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const n = (x) => Number(x || 0).toLocaleString("en-US");
  const CH = { whatsapp: ["wa", "WhatsApp", "WA-1 Promotion (+92 300 0000001) se"], facebook: ["fb", "Facebook", "Page Messenger (24h window)"], instagram: ["ig", "Instagram", "IG Direct (24h window)"] };
  const SUBS = {
    whatsapp: [["wa_all", "All numbers"], ["wa_db_mag", "DB MAG"], ["wa_db_kid", "DB KID"], ["wa_wa1", "WA-1 contacts"]],
    facebook: [["fb_mag", "Sunrise Monthly"], ["fb_kid", "Kids Digest"], ["fb_bookhouse", "Book House"]],
    instagram: [["ig_mag", "sunrisemonthly_demo"], ["ig_kid", "Kids Digest"], ["ig_bookhouse", "Book House"]],
  };
  const DEFAULT_WIN = [{ label: "Morning", start: "10:00", end: "12:00" }, { label: "Evening", start: "16:00", end: "18:00" }, { label: "Night", start: "20:00", end: "21:30" }];
  function toastMsg(t) { try { const el = document.getElementById("toast"); if (el) { el.textContent = t; el.classList.add("show"); setTimeout(() => el.classList.remove("show"), 2600); } } catch (e) {} }
  function locked(a) { return ((data && data.settings && data.settings.locked_audiences) || []).includes(a); }
  function aud(a) { return ((data && data.status && data.status.audiences) || {})[a] || {}; }
  function audLabel(a) { const m = data && data.audiences_meta && data.audiences_meta[a]; return m ? m.label : a; }
  function online() {
    const hb = data && data.status && data.status.heartbeat; if (!hb) return false;
    const t = Date.parse(hb.replace(" PKT", "+05:00").replace(" ", "T")); return Date.now() - t < 3 * 60 * 1000;
  }
  async function load() {
    try { const r = await fetch(API, { credentials: "same-origin", cache: "no-store" }); if (r.ok) data = await r.json(); } catch (e) {}
  }
  async function act(body) {
    if (busy) return; busy = true;
    try {
      const r = await fetch(API, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) { toastMsg(j.error || "Kuch masla hua, dobara try karein"); return false; }
      data = j; if (j.warning) toastMsg(j.warning); return true;
    } finally { busy = false; }
  }
  function statusPill(s) { return `<span class="pm-st st-${esc(s)}">${s === "running" ? '<span class="pm-dot"></span>' : ""}${esc({ draft: "Draft", running: "Running", paused: "Paused", stopped: "Stopped", completed: "Completed", halted: "Halted" }[s] || s)}</span>`; }
  function formHtml() {
    const c = editId ? (data.campaigns || []).find((x) => x.id === editId) || {} : {};
    const wins = (c.windows && c.windows.length ? c.windows : DEFAULT_WIN);
    const ch = draft.channel;
    const tiles = Object.keys(CH).map((k) => `<button type="button" class="pm-tile ${CH[k][0]} ${ch === k ? "on" : ""}" data-pm-ch="${k}">${CH[k][1]}<small>${CH[k][2]}</small></button>`).join("");
    const subs = SUBS[ch].map(([id, l]) => {
      const a = aud(id), lk = locked(id);
      const cnt = a.count != null ? `${n(a.count)} users` : "count pending";
      const extra = a.error ? " · permission missing" : (a.in_24h_window != null && ch !== "whatsapp" ? ` · ${n(a.in_24h_window)} in 24h` : "");
      return `<button type="button" class="pm-tile ${CH[ch][0]} ${draft.audience === id ? "on" : ""} ${lk ? "lock" : ""}" data-pm-aud="${id}">${lk ? "🔒 " : ""}${esc(l)}<small>${lk ? "Locked (abhi sirf MAG live hai)" : esc(cnt + extra)}</small></button>`;
    }).join("");
    const metaNote = ch !== "whatsapp" ? `<div class="pm-note">Meta policy: sirf un users ko msg jata hai jinhon ne page ko msg kiya ho, aur sirf unke aakhri msg ke 24 ghante ke andar. Baqi users "Parked" mein dikhenge.${ch === "instagram" && aud(draft.audience).error ? "<br>Instagram ke liye abhi app ko <b>instagram_manage_messages</b> permission chahiye, is liye list khali hai." : ""}</div>` : "";
    return `<div class="pm-card pm-form" id="pm-form">
      <div class="pm-row"><div class="pm-name">${editId ? "Campaign edit karein" : "Nayi campaign"}</div><button type="button" class="pm-btn b-edit" data-pm="close">Band karein</button></div>
      <label>Campaign ka naam</label><input type="text" id="pm-f-name" value="${esc(c.name || "")}" placeholder="Misal: KID Web Promo (Dec)">
      <label>Message (Urdu / emoji sab chalega)</label><textarea id="pm-f-msg" dir="auto" placeholder="Yahan message likhein…">${esc(c.message || "")}</textarea>
      <label>Kahan bhejna hai?</label><div class="pm-tiles">${tiles}</div>
      <label>Kis list ko?</label><div class="pm-tiles">${subs}</div>${metaNote}
      <label>Rozana kitne messages</label><input type="number" id="pm-f-limit" min="1" max="1000" value="${esc(c.daily_limit || 300)}">
      <details class="notes"><summary>Bhejne ke auqaat (PKT) — limit in mein barabar taqseem hogi</summary><div class="notes-body"><div class="notes-inner">
        ${wins.map((w, i) => `<div class="pm-win"><input type="text" data-pm-wl="${i}" value="${esc(w.label)}"><input type="time" data-pm-ws="${i}" value="${esc(w.start)}"><input type="time" data-pm-we="${i}" value="${esc(w.end)}"></div>`).join("")}
      </div></div></details>
      <details class="notes"><summary>Mazeed options</summary><div class="notes-body"><div class="notes-inner">
        <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="pm-f-dry" ${c.dry_run ? "checked" : ""}> Dry-run (sirf log banega, koi msg nahi jayega)</label>
        <p>Image attach karne ka option jald add hoga.</p>
      </div></div></details>
      <div class="pm-btns"><button type="button" class="pm-btn b-main" data-pm="save">${editId ? "Save karein" : "Draft save karein"}</button></div>
      <p class="pm-sub">Nayi campaign hamesha Draft mein banti hai. Jab aap <b>Start</b> dabayenge tab hi bhejna shuru hoga.</p>
    </div>`;
  }
  function campCard(c) {
    const p = ((data.status || {}).progress || {})[c.id] || {};
    const total = p.total != null ? p.total : (aud(c.audience).count || 0);
    const done = (p.sent || 0) + (p.not_on_wa || 0) + (p.skipped || 0);
    const pct = total ? Math.min(100, Math.round((done / total) * 100)) : 0;
    const st = c.status;
    const stats = [["Sent", p.sent], ["Remaining", p.remaining != null ? p.remaining : total], ["Not on WA", p.not_on_wa], ["Failed", p.failed], ["Aaj bheje", `${n(p.today)} / ${n(c.daily_limit)}`], ["Skipped", p.skipped]];
    if (c.channel !== "whatsapp") stats.push(["Parked (24h)", p.parked]);
    if (c.dry_run) stats.push(["Dry-run log", p.dry_run]);
    const logs = ((data.status || {}).log || []).filter((l) => l.campaign === c.id).slice(-25).reverse();
    const lk = locked(c.audience);
    return `<div class="pm-card">
      <div class="pm-row"><div><div class="pm-name">${esc(c.name)}</div><div class="pm-sub">${esc(audLabel(c.audience))} · ${n(c.daily_limit)}/din${c.dry_run ? " · Dry-run" : ""}</div></div>${statusPill(st)}</div>
      <div class="pm-bar ${st === "running" ? "run" : ""}"><i style="width:${pct}%"></i></div>
      <div class="pm-sub">${pct}% mukammal · ${esc(p.state_text || (st === "running" ? "Sender ka intezar…" : ""))}${p.next_at ? " · agla: " + esc(p.next_at) : ""}</div>
      <div class="pm-stats" style="margin-top:10px">${stats.map(([l, v]) => `<div class="pm-stat"><b>${typeof v === "string" ? esc(v) : n(v)}</b><span>${esc(l)}</span></div>`).join("")}</div>
      ${c.flag ? (st === "halted" ? `<div class="pm-flag">⚠️ ${esc(c.flag)}</div>` : `<div class="pm-note">ℹ️ ${esc(c.flag)}</div>`) : ""}
      ${lk ? `<div class="pm-note">🔒 Ye list abhi locked hai — sirf MAG live hai.</div>` : ""}
      <div class="pm-btns">
        ${st === "draft" ? `<button class="pm-btn b-start" data-pm="start" data-id="${c.id}" ${lk ? "disabled" : ""}>▶ Start</button>` : ""}
        ${st === "running" ? `<button class="pm-btn b-pause" data-pm="pause" data-id="${c.id}">⏸ Pause</button>` : ""}
        ${st === "paused" || st === "halted" ? `<button class="pm-btn b-start" data-pm="resume" data-id="${c.id}" ${lk ? "disabled" : ""}>▶ Resume</button>` : ""}
        ${!["stopped", "completed"].includes(st) ? `<button class="pm-btn b-stop" data-pm="stop" data-id="${c.id}">■ Stop</button>` : ""}
        ${st !== "running" && !["stopped", "completed"].includes(st) ? `<button class="pm-btn b-edit" data-pm="edit" data-id="${c.id}">✎ Edit</button>` : ""}
        ${st === "draft" ? `<button class="pm-btn b-edit" data-pm="delete" data-id="${c.id}">🗑 Delete</button>` : ""}
      </div>
      <details class="notes"><summary>Message dekhein</summary><div class="notes-body"><div class="notes-inner"><div class="pm-msg">${esc(c.message)}</div></div></div></details>
      <details class="notes"><summary>Auqaat aur history</summary><div class="notes-body"><div class="notes-inner">
        <p>${(c.windows || []).map((w) => `<b>${esc(w.label)}</b> ${esc(w.start)}–${esc(w.end)}`).join(" · ")} (PKT)</p>
        <table>${(c.history || []).slice(-12).reverse().map((h) => `<tr><td>${esc(h.at)}</td><td>${esc(h.event)}</td></tr>`).join("")}</table>
      </div></div></details>
      <details class="notes"><summary>Send log (${n(logs.length)} latest)</summary><div class="notes-body"><div class="notes-inner">
        ${logs.length ? `<table><tr><th>Waqt</th><th>Number / user</th><th>Status</th></tr>${logs.map((l) => `<tr><td>${esc(l.at)}</td><td>${esc(l.to)}</td><td>${esc(l.status)}</td></tr>`).join("")}</table>` : "<p>Abhi koi entry nahi.</p>"}
      </div></div></details>
    </div>`;
  }
  function html() {
    if (!data) return `<div class="pm-empty">Loading…</div>`;
    const on = online(), st = data.status || {}, wt = st.wa_today || {};
    const camps = (data.campaigns || []).slice().reverse();
    const A = (k) => n(aud(k).count);
    return `<style>${CSS}</style><div id="pm-root">
      <div class="pm-hero"><h3>📣 Promo Msg</h3><p>Campaign banayein, list chunein, aur Start dabayein — msgs series mein, aahista aur bina duplicate ke jayenge.</p>
        <div class="pm-chips"><span class="pm-chip"><span class="pm-dot ${on ? "" : "off"}"></span>Sender ${on ? "online" : "offline"}</span>
        <span class="pm-chip">WA-1 aaj: ${n(wt.sent)} / ${n((data.settings || {}).wa_global_daily_cap || 300)}</span>
        <span class="pm-chip">WhatsApp All ${A("wa_all")} · MAG ${A("wa_db_mag")} · KID ${A("wa_db_kid")} · WA-1 ${A("wa_wa1")}</span>
        <span class="pm-chip">FB MAG ${A("fb_mag")}</span></div></div>
      ${st.daemon && st.daemon.alert ? `<div class="pm-flag">⚠️ ${esc(st.daemon.alert)}</div>` : ""}
      ${formOpen ? formHtml() : `<div class="pm-btns" style="margin:0 0 16px"><button class="pm-btn b-main" data-pm="new">＋ Nayi campaign</button></div>`}
      ${camps.length ? camps.map(campCard).join("") : `<div class="pm-card pm-empty">Abhi koi campaign nahi. "Nayi campaign" dabayein.</div>`}
      <details class="notes pm-card"><summary>Ye kaise kaam karta hai?</summary><div class="notes-body"><div class="notes-inner">
        <p>• Sirf WA-1 Promotion se bhejta hai, har msg ke beech 45–90 second ka waqfa, aur ~50 msgs ke baad 15–20 minute ka break.</p>
        <p>• Ek number ko ek campaign kabhi dobara nahi jati. Office staff, groups, Not Interested, complaints, vendor/press aur WhatsApp par na hone wale numbers khud hi nikal diye jate hain.</p>
        <p>• Agar WhatsApp koi warning ya restriction dikhaye to campaign khud ruk jati hai aur yahan laal flag aata hai.</p>
        <p>• Jis customer ka unread msg pending ho, use promo baad mein jata hai taake pehle uska jawab ho.</p>
      </div></div></details>
    </div>`;
  }
  function readForm() {
    const q = (id) => document.getElementById(id);
    const wins = [];
    document.querySelectorAll("[data-pm-wl]").forEach((el) => { const i = el.getAttribute("data-pm-wl"); wins.push({ label: el.value, start: document.querySelector(`[data-pm-ws="${i}"]`).value, end: document.querySelector(`[data-pm-we="${i}"]`).value }); });
    return { name: q("pm-f-name").value, message: q("pm-f-msg").value, audience: draft.audience, daily_limit: q("pm-f-limit").value, windows: wins, dry_run: q("pm-f-dry").checked };
  }
  function keepForm(fn) { // preserve typed values across re-render
    const has = document.getElementById("pm-f-name"); const v = has ? readForm() : null; fn();
    if (v) { const q = (id) => document.getElementById(id); if (q("pm-f-name")) { q("pm-f-name").value = v.name; q("pm-f-msg").value = v.message; q("pm-f-limit").value = v.daily_limit; q("pm-f-dry").checked = v.dry_run; } }
  }
  function pmSig() { try { return JSON.stringify(data, (k, v) => (k === "heartbeat" ? undefined : v)) + "|" + online(); } catch (e) { return String(Math.random()); } }
  let rootEl = null;
  function paint() { if (rootEl && document.body.contains(rootEl)) keepForm(() => { rootEl.innerHTML = html(); }); }
  async function onClick(e) {
    const t = e.target.closest("[data-pm],[data-pm-ch],[data-pm-aud]"); if (!t || !rootEl.contains(t)) return;
    if (t.hasAttribute("data-pm-ch")) { draft.channel = t.getAttribute("data-pm-ch"); draft.audience = SUBS[draft.channel][0][0]; paint(); return; }
    if (t.hasAttribute("data-pm-aud")) { const a = t.getAttribute("data-pm-aud"); if (locked(a)) { toastMsg("Ye list abhi locked hai"); } draft.audience = a; paint(); return; }
    const a = t.getAttribute("data-pm"), id = t.getAttribute("data-id");
    if (a === "new") { formOpen = true; editId = null; draft = { channel: "whatsapp", audience: "wa_all" }; paint(); return; }
    if (a === "close") { formOpen = false; editId = null; paint(); return; }
    if (a === "edit") { const c = data.campaigns.find((x) => x.id === id); formOpen = true; editId = id; draft = { channel: c.channel || "whatsapp", audience: c.audience }; rootEl.innerHTML = html(); window.scrollTo({ top: 0, behavior: "smooth" }); return; }
    if (a === "save") { const body = Object.assign(readForm(), { action: editId ? "update" : "create", id: editId }); if (await act(body)) { formOpen = false; editId = null; toastMsg("Save ho gaya (Draft)"); paint(); } return; }
    if (a === "stop" && !confirm("Campaign band karni hai? Band hone ke baad dobara start nahi hogi.")) return;
    if (a === "delete" && !confirm("Ye draft delete karna hai?")) return;
    if (a === "start" && !confirm("Start karein? Msgs auqaat ke mutabiq jana shuru ho jayenge.")) return;
    if (await act({ action: a, id })) { toastMsg({ start: "Start ho gayi", pause: "Pause ho gayi", resume: "Dobara chal padi", stop: "Band ho gayi", delete: "Delete ho gaya" }[a] || "Done"); paint(); }
  }
  window.renderPromo = function (root) {
    rootEl = root; root.innerHTML = html();
    if (!root.__pmBound) { root.addEventListener("click", (e) => { if (document.getElementById("pm-root")) onClick(e); }); root.__pmBound = true; }
    load().then(paint);
    if (timer) clearInterval(timer);
    timer = setInterval(async () => {
      if (!document.getElementById("pm-root")) { clearInterval(timer); timer = null; return; }
      const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest("#pm-form");
      const sg0 = pmSig(); await load(); if (pmSig() === sg0) return; if (!typing && !(document.querySelector("#pm-root details[open]"))) paint();
    }, 12000);
  };
})();
