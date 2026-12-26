// The parts of Loda's pages the Loda script relies on, with the same element names and made-up data.
const $ = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const root = document.querySelector("app-root"), API = "/20250101/";
const get = async (path, q) => {
  const r = await fetch(API + path + "?" + new URLSearchParams(q)).then((x) => x.json());
  if (r.ErrCode === "400.152.1") fetch(API + "auth/api/RefreshToken?refresh_token=x"); // the page renews the session by itself
  return r;
};
const mode = window.FAKE || {};
const signedIn = () => localStorage.getItem("accessToken");
const press = (what) => fetch("/pressed?" + encodeURIComponent(what)); // the test reads which buttons were used

const slideAway = (m) => new Promise((done) => { const a = m.animate([{ opacity: 1 }, { opacity: 0 }], 200); a.pause(); a.onfinish = () => { m.remove(); done(); }; a.play(); }); // as Loda: needs a page that is drawn
function modal(html, cls) {
  const m = $(`<ion-modal class="show-modal ${cls || ""}">${html}</ion-modal>`);
  m.dismiss = async () => { press("dismiss"); slideAway(m); return true; };
  document.body.append(m); return m;
}
function login() {
  const m = modal(`<app-login><form><ion-input formcontrolname="userName"><input type="text"></ion-input>
    <ion-input formcontrolname="userPwd"><input type="password"></ion-input>
    <span class="forgot">Forgot password</span><ion-button type="submit" class="submit-btn"><span>Login</span></ion-button></form>
    <ion-button class="facebook">FaceBook</ion-button></app-login>`);
  m.querySelector(".submit-btn").onclick = async () => {
    press("login");
    const [user, password] = Array.from(m.querySelectorAll("input")).map((i) => i.value);
    const r = await fetch(API + "auth/api/Login/", { method: "POST", body: JSON.stringify({ user, password }) }).then((x) => x.json());
    if (r.AccessToken) { localStorage.setItem("accessToken", r.AccessToken); await slideAway(m); show(); }
  };
}
function popup(html) { document.body.append($(`<ion-alert>${html}</ion-alert>`)); }

/* As Ionic's ion-infinite-scroll: only a scroll event near the end asks for more, or its own ionInfinite. */
function endless(content, load) {
  content.style.cssText = "display:block;height:300px;overflow-y:auto";
  const end = $(`<ion-infinite-scroll style="display:block;height:20px"></ion-infinite-scroll>`); content.append(end);
  content.getScrollElement = async () => content;
  content.scrollToBottom = async () => { content.scrollTop = content.scrollHeight; };
  content.addEventListener("scroll", () => { if (end.offsetHeight && content.scrollHeight - content.scrollTop - content.offsetHeight * 1.15 - end.offsetHeight < 0) load(); });
  end.addEventListener("ionInfinite", load);
}
const pages = {
  "/tabs/me"() {
    root.innerHTML = signedIn() ? `<app-me-header><span class="profile__name">Test Person</span><span class="profile__code">KH1</span></app-me-header>`
      : `<app-me-header><div>User not logged in</div><ion-button>Register</ion-button><ion-button id="in"> Login </ion-button></app-me-header>`;
    const b = document.getElementById("in"); if (b) b.onclick = () => { press("open login"); login(); };
    if (mode.popup === "known" && !window.asked) {
      window.asked = true; popup(`<h2>Enable Notifications</h2><button id="no">取消</button><button id="yes">确定</button>`);
      document.getElementById("no").onclick = () => { press("cancel"); document.querySelector("ion-alert").remove(); };
      document.getElementById("yes").onclick = () => press("ALLOW NOTIFICATIONS");
    }
    if (mode.popup === "unknown") popup(`<h2>Big sale</h2><button>Buy now</button>`);
  },
  "/express-module/my-package"() {
    const row = (names, on) => `<ion-segment>${names.map((n, i) => `<ion-segment-button class="${i === (on || 0) ? "segment-button-checked" : ""}"> ${n} </ion-segment-button>`).join("")}</ion-segment>`;
    root.innerHTML = `<app-my-package><ion-content>${row(["All", "China"])}${row(["All packages", "Warehousing"], mode.filter)}<div id="cards"></div></ion-content></app-my-package>
      <ion-modal class="overlay-hidden"></ion-modal><ion-modal class="overlay-hidden"></ion-modal>`;
    get("orders/api/TransportPackage", {}); // the list of states: not the packages
    const content = root.querySelector("ion-content"), cards = document.getElementById("cards");
    let page = 0, busy = false, more = true;
    endless(content, () => load());
    const day = (n) => { const d = new Date(); d.setMonth(d.getMonth() + n); return d.toISOString().slice(0, 10); };
    async function load() {
      if (busy || !more) return;
      busy = true; page += 1;
      const q = { page_size: 6, page_index: page, statu_id: mode.filter ? 20 : 0, combine_statu_id: 0, freight_type_id: 0, start_date: day(-1), end_date: day(0), source_type_id: 0 };
      const r = await get("orders/api/TransportPackage/", q);
      more = (r.TransportPackageList || []).length > 0;
      for (const p of r.TransportPackageList || []) {
        const c = $(`<ion-card class="packageList"><ion-button> View tracking </ion-button><ion-label><div>NO:${p.ExpressNo}</div></ion-label>
          <ion-icon class="edit">edit</ion-icon><ion-icon class="trash">delete</ion-icon><ion-button class="del">Delete</ion-button><p>State ${p.TransportPackageStatus}</p></ion-card>`);
        c.querySelector("ion-button").onclick = async () => {
          press("track " + p.ExpressNo);
          const m = modal(`<app-express-traces>Loading</app-express-traces>`, "modal-sheet sku-modal");
          const t = await get("orders/api/ExpressTraces", { Type: 0, ExpressNo: p.ExpressNo });
          m.querySelector("app-express-traces").textContent = (t.Trace || []).map((x) => x.Description).join(" / ");
        };
        for (const bad of [".edit", ".trash", ".del"]) c.querySelector(bad).onclick = () => press("DELETE " + p.ExpressNo);
        cards.append(c);
      }
      busy = false;
    }
    load();
  },
  "/express-module/service"() {
    root.innerHTML = `<ion-content><div class="message_type">${["Customer Service", "Order Message", "Pick Up Message"].map((n) => `<div class="message"><div class="name">${n}</div></div>`).join("")}</div><div class="messageBox"></div></ion-content>`;
    const content = root.querySelector("ion-content"), box = root.querySelector(".messageBox");
    let page = 0, type = 0, busy = false;
    async function load() {
      if (busy || !type) return;
      busy = true; page += 1;
      const r = await get("user/api/CustomerNotification/", { typeId: type, PageIndex: page, PageSIze: 20 });
      for (const n of r.Notices || []) { const d = $(`<div class="message_detail_info"><span></span><ion-icon>trash</ion-icon></div>`); d.firstChild.innerHTML = n.Message; d.querySelector("ion-icon").onclick = () => press("DELETE message"); box.append(d); }
      busy = (r.Notices || []).length < 20;
    }
    endless(content, () => load());
    root.querySelectorAll(".message").forEach((m, i) => (m.onclick = () => { press("tab " + i); type = i + 1; page = 0; busy = false; load(); }));
    get("user/api/CustomerNotification/", {});
  },
};
function show() {
  if (mode.loginLater && location.pathname === "/express-module/my-package") { localStorage.removeItem("accessToken"); login(); return; }
  (pages[location.pathname] || (() => { root.innerHTML = "<h1>Something else</h1>"; }))();
}
setTimeout(show, 50);
