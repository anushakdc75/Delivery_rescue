const $ = id => document.getElementById(id);
let token = sessionStorage.getItem("ops") || "", selected = null;
const el = (tag, text, cls) => { const n = document.createElement(tag); if (text != null) n.textContent = text; if (cls) n.className = cls; return n; };

async function api(path, options = {}) {
  const r = await fetch(path, { ...options, headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" } });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) { if (r.status === 401) signOut(); throw new Error(typeof body.detail === "string" ? body.detail : "Request failed (" + r.status + ")"); }
  return body;
}
const guard = fn => async (...a) => { try { $("error").hidden = true; await fn(...a); } catch (e) { $("error").textContent = e.message; $("error").hidden = false; } };
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}) });

function signOut() { token = ""; sessionStorage.removeItem("ops"); selected = null; $("desk").hidden = true; $("login").hidden = false; }

async function load() {
  if (!token) return;
  const p = new URLSearchParams();
  for (const id of ["q", "state", "reason", "brand", "language"]) if ($(id).value) p.set(id, $(id).value);
  if ($("needs_human").checked) p.set("needs_human", "true");
  const [list, m] = await Promise.all([api("/api/ops/conversations?limit=200&" + p), api("/api/ops/metrics")]);
  $("login").hidden = true; $("desk").hidden = false;
  const mins = m.median_seconds_to_resolve == null ? "none yet" : (m.median_seconds_to_resolve / 60).toFixed(1) + " min";
  $("tally").replaceChildren(...[["Contacted", m.contacted], ["Replied", m.replied], ["Resolved in TMS", m.resolved],
    ["Delivered (rescued)", m.rescued], ["Rescued %", m.rescued_pct + "%"], ["Median time to resolve", mins],
    ["Need a person", m.needs_human], ["LLM cost per rescue", m.llm_cost_per_rescued_inr == null ? "no data" : "₹" + m.llm_cost_per_rescued_inr]]
    .map(([k, v]) => { const d = el("div"); d.append(el("b", v), el("span", k)); return d; }));
  const chosen = $("brand").value;
  $("brand").replaceChildren(...["", ...list.brands].map(b => { const o = el("option", b || "All brands"); o.value = b; return o; }));
  $("brand").value = chosen;
  $("rows").replaceChildren(...list.items.map(c => {
    const tr = el("tr", null, c.needs_human ? "flag" : "");
    tr.tabIndex = 0; tr.setAttribute("aria-selected", c.id === selected);
    for (const v of [c.awb, c.brand, c.reason.replaceAll("_", " ").toLowerCase(), c.language, c.state.replaceAll("_", " ")]) tr.append(el("td", v));
    const open = guard(async () => { selected = c.id; await load(); });
    tr.onclick = open; tr.onkeydown = e => { if (e.key === "Enter") open(); };
    return tr;
  }));
  $("count").textContent = list.total ? list.items.length + " of " + list.total + " conversations" : "No conversations match. Contact open NDRs or clear the filters.";
  if (selected) await detail();
}

async function detail() {
  const c = await api("/api/ops/conversations/" + selected);
  $("detail").hidden = false;
  $("title").textContent = c.awb + ", " + c.brand;
  $("sub").textContent = "State: " + c.state.replaceAll("_", " ") + (c.outcome ? ". Outcome: " + c.outcome.type.replaceAll("_", " ") : "");
  $("chat").replaceChildren(...c.messages.map(m => { const d = el("div", m.text, "msg " + m.role); d.append(el("small", m.role + ", " + new Date(m.at).toLocaleTimeString())); return d; }));
  $("events").replaceChildren(...c.timeline.map(e => {
    const extra = [e.action, e.result, e.outcome, e.why, e.actor].filter(Boolean).join(", ");
    const li = el("li", e.type.replaceAll("_", " ") + (extra ? ": " + extra.replaceAll("_", " ") : ""));
    li.append(el("span", new Date(e.at).toLocaleString())); return li;
  }));
  $("custlink").href = c.chat_url;
  const human = c.state === "human";
  $("take").hidden = human; $("release").hidden = !human; $("replyForm").hidden = !human;
}

$("loginForm").onsubmit = guard(async e => { e.preventDefault(); token = $("token").value.trim(); $("token").value = ""; await load(); sessionStorage.setItem("ops", token); });
$("out").onclick = signOut;
for (const id of ["q", "state", "reason", "brand", "language", "needs_human"]) $(id).oninput = guard(load);
$("take").onclick = guard(async () => { await post(`/api/ops/conversations/${selected}/takeover`); await load(); });
$("release").onclick = guard(async () => { await post(`/api/ops/conversations/${selected}/release`); await load(); });
$("replyForm").onsubmit = guard(async e => { e.preventDefault(); const text = $("reply").value.trim(); if (!text) return; await post(`/api/ops/conversations/${selected}/messages`, { text }); $("reply").value = ""; await load(); });
$("ingest").onclick = guard(async () => { $("ingest").disabled = true; try { await post("/api/ops/ingest", { limit: 10 }); await load(); } finally { $("ingest").disabled = false; } });

$("demo").onclick = guard(async () => {
  $("demo").disabled = true;
  try {
    const result = await post("/api/demo/simulate");
    $("demoPanel").hidden = false;
    $("demoNotice").textContent = result.mode;
    const panels = [];
    for (const [name, item] of [["WhatsApp conversation", result.whatsapp], ["Voice call transcript", result.voice]]) {
      const panel = el("section");
      panel.append(el("h3", name + " — " + item.status));
      panel.append(el("p", "Synthetic AWB: " + item.awb + " · " + item.customer));
      const transcript = el("div", null, "chat");
      for (const msg of (item.messages || item.transcript)) {
        const line = el("div", msg.role ? msg.role + ": " + msg.text : msg.speaker + ": " + msg.text, "msg " + (msg.role || msg.speaker));
        transcript.append(line);
      }
      panel.append(transcript);
      panel.append(el("h4", "Event trace"));
      const list = el("ol");
      for (const event of item.events) list.append(el("li", event));
      panel.append(list);
      panels.push(panel);
    }
    const guardrails = el("p", result.guardrails.join(" · "), "note");
    $("demoOutput").replaceChildren(...panels, guardrails);
  } finally { $("demo").disabled = false; }
});

guard(load)();
setInterval(() => { if (!document.hidden) guard(load)(); }, 10000);
