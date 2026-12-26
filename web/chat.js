const $ = id => document.getElementById(id), token = location.hash.slice(1);
let shown = "", busy = false;
function fail(message) { $("error").textContent = message; $("error").hidden = false; }
async function load() {
  if (busy) return;
  const r = await fetch("/api/chat/" + encodeURIComponent(token));
  if (!r.ok) return fail("This chat link is not valid.");
  const c = await r.json(), key = JSON.stringify(c.messages);
  $("title").textContent = "Your " + c.brand + " delivery";
  if (key === shown) return;
  shown = key;
  $("chat").replaceChildren(...c.messages.map(m => { const d = document.createElement("div"); d.className = "msg " + m.role; d.textContent = m.text; return d; }));
  $("chat").scrollTop = $("chat").scrollHeight;
}
$("form").onsubmit = async e => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text || busy) return;
  busy = true; $("error").hidden = true;
  try {
    const r = await fetch("/api/chat/" + encodeURIComponent(token), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    if (!r.ok) throw new Error();
    $("text").value = "";
  } catch { fail("Your message was not sent. Please try again."); }
  busy = false; await load();
};
load(); setInterval(load, 4000);
