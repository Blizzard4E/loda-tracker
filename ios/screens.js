/* After app.js and phone.js: what is different on an iPad or iPhone in Scriptable. */
"use strict";
applyTheme = (t) => { document.documentElement.dataset.theme = t === "light" ? "light" : "dark"; };
openAddWidget = () => openSheet("Add a widget from the home screen", [
  ["1. Hold an empty place on the home screen and add a Scriptable widget", () => {}],
  ["2. Hold the widget, choose Edit Widget, and pick this script", () => {}],
  ["3. As Parameter, type ready, coming or waiting for a list, next for the next package to pick up, or part of a name for that package. Leave it empty for the three numbers, or everything in a large widget", () => {}],
  ["<b>See how they look</b>", () => { Script.tell("preview"); toast("Close this page to see the widgets.", 6000); }],
]);
openLogin = () => { Script.tell("login"); toast("Close this page. Scriptable then asks for your login and opens it again.", 8000); };
copyText = async (text) => { Script.tell("copy", text); return true; };
/* The page had to be opened again to bring this answer: go on where it was asked. */
function goOn({ name, result }) {
  if (/^(neon|vercel)/.test(name)) S.route = "connectors";
  render();
  if (result.error) toast(result.error, 9000);
  else if (result.exists) openExisting(result);
  else if (result.pages) openExistingPage("", result.pages);
  else if (/share/.test(name)) openShare(name === "list_shares" ? result : undefined);
  else if (result.note) toast(result.note, 9000);
}
const pcRows = ["atLogin", "reveal", "rerunSetup", "testFail", "retrySeg", "keepErrors"];
tidySettings = () => {
  for (const id of pcRows) { const e = document.getElementById(id); if (e) e.closest(".panel-row").remove(); }
  const times = document.querySelector(".sched");
  if (times) {
    const words = times.previousElementSibling.querySelector("span");
    words.innerHTML = "The Shortcuts app starts the checks. Set it up once:<br><br>1. In Shortcuts, tap + and add Scriptable's <strong>Run Script</strong>. Choose this script and tap the blue arrow, then turn <strong>Open When Run</strong> off and <strong>Allow Long Running</strong> on.<br>2. Name the shortcut <strong>Refresh Loda</strong>. The arrow on the widgets runs it too.<br>3. Under Automation, add a <strong>Time of Day</strong> for each check time, set it to <strong>Run Immediately</strong>, and let it run Refresh Loda.";
    times.remove();
  }
};
const errorsOnPc = renderErrors;
renderErrors = () => errorsOnPc().replace(/<button class="btn" id="exportErr">.*?<\/button>/, "").replace(/<div class="section-title">Screenshots[^<]*<\/div>/, "");
/* the whole heading goes back, and so does a swipe to the right */
const goBack = () => { if ($overlay.innerHTML) return closeOverlay(); if (S.route !== "orders") { S.route = "orders"; render(); } };
document.addEventListener("click", (e) => { if (e.target.closest(".ph-page")) goBack(); });
let touch = null;
document.addEventListener("touchstart", (e) => { const t = e.touches[0]; touch = e.touches.length === 1 && !e.target.closest("input, textarea") ? { x: t.clientX, y: t.clientY, at: Date.now() } : null; }, { passive: true });
document.addEventListener("touchend", (e) => {
  if (!touch) return;
  const t = e.changedTouches[0], x = t.clientX - touch.x, y = Math.abs(t.clientY - touch.y);
  if (x > 90 && y < 50 && Date.now() - touch.at < 700) goBack();
  touch = null;
}, { passive: true });
PAGES.errors[1] = renderErrors; // phone.js took hold of the old ones
/* and a button far away from the bar at the top */
for (const p of Object.values(PAGES)) { const draw = p[1], bind = p[2]; p[1] = () => `${draw()}<button class="btn" id="toOrders" style="width:100%;padding:14px;margin-top:18px">Back to orders</button>`; p[2] = () => { bind(); document.getElementById("toOrders").onclick = goBack; }; }
window.dispatchEvent(new Event("pywebviewready"));
setTimeout(() => { // is the script listening?
  Script.tell("hello", { n: window.LODA_STATE.reply, width: innerWidth, height: innerHeight, inset: getComputedStyle(document.documentElement).getPropertyValue("--top"), scheme: location.protocol });
  if (window.LODA_STATE.call && S.view) goOn(window.LODA_STATE.call);
  if (S.view && !S.view.checked_at && !S.check.running && window.LODA_STATE.login.saved) startCheck(false);
}, 600);
