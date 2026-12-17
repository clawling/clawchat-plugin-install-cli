import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(fileURLToPath(new URL("..", import.meta.url)));
const INTRO = path.join(ROOT, "livewares/openclaw/liveware-sample/intro.i18n.json");
const LANGUAGES = ["en", "es", "ja", "ko", "zh", "zh_Hant"];

test("intro.i18n.json carries exactly the supported languages, all non-empty", () => {
  const data = JSON.parse(fs.readFileSync(INTRO, "utf8"));
  assert.equal(data.schema, 1);
  assert.deepEqual(Object.keys(data.intro).sort(), [...LANGUAGES].sort());
  for (const lang of LANGUAGES) {
    assert.equal(typeof data.intro[lang], "string", `${lang} must be a string`);
    assert.ok(data.intro[lang].trim().length > 0, `${lang} must be non-empty`);
  }
});

test("intro.i18n.json is listed for both targets in the generated manifest", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, "livewares/manifest.json"), "utf8"));
  for (const target of ["openclaw", "hermes"]) {
    const files = manifest.livewares[target]["liveware-sample"].files.map((f) => f.path);
    assert.ok(
      files.includes("openclaw/liveware-sample/intro.i18n.json"),
      `${target} must ship intro.i18n.json`,
    );
  }
});

// ---- Mini app template (livewares/miniapp-template) ----

const TEMPLATE = path.join(ROOT, "livewares/miniapp-template");
const HELPER_SOURCE = fs.readFileSync(path.join(TEMPLATE, "clawchat-miniapp.js"), "utf8");
const EXAMPLE_MANIFEST = JSON.parse(
  fs.readFileSync(path.join(TEMPLATE, "example/web/clawchat-miniapp.json"), "utf8"),
);
const DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36";
const PHONE_UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Mobile Safari/537.36";

const tick = () => new Promise((resolve) => setImmediate(resolve));

// A small same-document history model: pushState / replaceState / go and host
// fragment navigations, firing popstate then hashchange like a browser does.
function fakeBrowser({ hash = "", ua = DESKTOP_UA, dir = "", lang = "en" } = {}) {
  const handlers = { popstate: [], hashchange: [] };
  const docHandlers = { visibilitychange: [] };
  const entries = [{ state: null, hash }];
  let index = 0;
  const win = {
    navigator: { userAgent: ua },
    innerWidth: 400,
    location: { hash, href: "https://app.example/" + hash },
    document: {
      title: "",
      visibilityState: "visible",
      documentElement: { dir, lang },
      addEventListener: (type, fn) => docHandlers[type].push(fn),
    },
    addEventListener: (type, fn) => handlers[type].push(fn),
  };
  win.top = win;
  win.window = win;
  const setHash = (h) => {
    win.location.hash = h;
  };
  const fire = (prevHash) => {
    const state = entries[index].state;
    handlers.popstate.forEach((fn) => fn({ state }));
    if (win.location.hash !== prevHash) handlers.hashchange.forEach((fn) => fn({}));
  };
  win.history = {
    get state() {
      return entries[index].state;
    },
    pushState(state, _title, url) {
      entries.splice(index + 1);
      entries.push({ state, hash: url });
      index += 1;
      setHash(url);
    },
    replaceState(state, _title, url) {
      entries[index] = { state, hash: url };
      setHash(url);
    },
    go(n) {
      setImmediate(() => {
        // Like browsers: an out-of-range or zero delta does nothing and fires nothing.
        if (n === 0 || index + n < 0 || index + n >= entries.length) return;
        const prev = win.location.hash;
        index += n;
        setHash(entries[index].hash);
        fire(prev);
      });
    },
  };
  return {
    win,
    entries: () => entries.map((e) => e.hash),
    index: () => index,
    // The shell loads <entry URL>#<route>: a new entry without page state.
    hostNavigate(h) {
      const prev = win.location.hash;
      entries.splice(index + 1);
      entries.push({ state: null, hash: h });
      index += 1;
      setHash(h);
      fire(prev);
    },
    setVisibility(v) {
      win.document.visibilityState = v;
      docHandlers.visibilitychange.forEach((fn) => fn());
    },
  };
}

function loadHelper(browser) {
  vm.runInNewContext(HELPER_SOURCE, browser.win);
  return browser.win.cc;
}

async function startHelper(options = {}) {
  const browser = options.browser || fakeBrowser(options);
  const cc = loadHelper(browser);
  const routes = [];
  await cc.init({
    manifest: options.manifest || EXAMPLE_MANIFEST,
    titleElement: options.titleElement,
    onRoute: (route, query, kind, info) => routes.push({ route, query: { ...query }, kind, depth: info.depth }),
  });
  return { browser, cc, routes, last: () => routes[routes.length - 1] };
}

test("miniapp helper starts at the manifest entry and mirrors navigateTo into history", async () => {
  const { browser, cc, last } = await startHelper();
  assert.deepEqual(last(), { route: "/notes", query: {}, kind: "launch", depth: 1 });
  assert.equal(browser.win.location.hash, "#/notes");
  cc.navigateTo("/note/7?v=2");
  assert.deepEqual(last(), { route: "/note/7", query: { v: "2" }, kind: "navigateTo", depth: 2 });
  assert.deepEqual(browser.entries(), ["#/notes", "#/note/7?v=2"]);
  assert.equal(cc.navigateBack(1), true);
  await tick();
  assert.deepEqual(last(), { route: "/notes", query: {}, kind: "navigateBack", depth: 1 });
  assert.equal(cc.navigateBack(1), false, "the bottom entry is left to the host");
});

test("miniapp helper replaces instead of pushing without a user gesture or for the same hash", async () => {
  const { browser, cc, last } = await startHelper();
  cc.navigateTo("/notes");
  assert.deepEqual(last(), { route: "/notes", query: {}, kind: "redirectTo", depth: 1 });
  assert.equal(browser.entries().length, 1, "the same hash is never pushed twice");

  browser.win.navigator.userActivation = { isActive: false }; // e.g. a timer or fetch callback
  cc.navigateTo("/note/1");
  assert.deepEqual(last(), { route: "/note/1", query: {}, kind: "redirectTo", depth: 1 });
  assert.equal(browser.entries().length, 1);

  browser.win.navigator.userActivation = { isActive: true }; // inside a tap handler
  cc.navigateTo("/note/2");
  assert.deepEqual(last(), { route: "/note/2", query: {}, kind: "navigateTo", depth: 2 });
});

test("miniapp helper decides push versus replace when a queued navigateTo actually runs", async () => {
  const { browser, cc, last } = await startHelper();
  cc.navigateTo("/note/1");
  cc.navigateBack(1);
  cc.navigateTo("/note/1"); // queued; by the time it runs the current hash is /notes again
  await tick();
  assert.deepEqual(last(), { route: "/note/1", query: {}, kind: "navigateTo", depth: 2 });
  cc.navigateTo("/note/2");
  cc.navigateBack(1);
  cc.navigateTo("/note/1"); // queued; lands on /note/1, so it must not push a duplicate
  await tick();
  assert.deepEqual(last(), { route: "/note/1", query: {}, kind: "redirectTo", depth: 2 });
  assert.deepEqual(browser.entries().slice(0, browser.index() + 1), ["#/notes", "#/note/1"]);
});

test("miniapp helper treats a cold-start hash as the entry route", async () => {
  const { last, cc } = await startHelper({ hash: "#/note/3" });
  assert.deepEqual(last(), { route: "/note/3", query: {}, kind: "launch", depth: 1 });
  assert.equal(cc.depth(), 1);
});

test("miniapp helper switchTab unwinds to the bottom entry and replaces it", async () => {
  const { browser, cc, last } = await startHelper();
  cc.navigateTo("/note/1");
  cc.navigateTo("/note/2");
  cc.switchTab("/tags");
  await tick();
  assert.deepEqual(last(), { route: "/tags", query: {}, kind: "switchTab", depth: 1 });
  assert.equal(browser.index(), 0);
  assert.equal(browser.entries()[0], "#/tags");
  assert.equal(cc.isTab("/tags"), true);
});

test("miniapp helper maps host fragment changes to switchTab, reLaunch and navigateTo", async () => {
  const { browser, cc, last } = await startHelper();
  browser.hostNavigate("#/note/9");
  assert.deepEqual(last(), { route: "/note/9", query: {}, kind: "navigateTo", depth: 2 });
  browser.hostNavigate("#/about");
  await tick();
  assert.deepEqual(last(), { route: "/about", query: {}, kind: "switchTab", depth: 1 });
  assert.equal(browser.index(), 0);
  cc.navigateTo("/note/1");
  browser.hostNavigate("#/notes");
  await tick();
  assert.deepEqual(last(), { route: "/notes", query: {}, kind: "reLaunch", depth: 1 });
});

test("miniapp helper caps the page stack at 10 by turning navigateTo into redirectTo", async () => {
  const { cc, last, browser } = await startHelper();
  for (let i = 1; i < 10; i += 1) cc.navigateTo("/note/" + i);
  assert.equal(cc.depth(), 10);
  cc.navigateTo("/note/99");
  assert.deepEqual(last(), { route: "/note/99", query: {}, kind: "redirectTo", depth: 10 });
  assert.equal(browser.entries().length, 10);
});

test("miniapp helper undoes forward navigation", async () => {
  const { browser, cc, routes } = await startHelper();
  cc.navigateTo("/note/1");
  cc.navigateBack(1);
  await tick();
  const seen = routes.length;
  browser.win.history.go(1); // browser forward button
  await tick();
  await tick();
  assert.equal(browser.index(), 0);
  assert.equal(cc.depth(), 1);
  assert.equal(routes.length, seen, "forward navigation renders nothing");
});

test("miniapp helper setTitle writes document.title and the self-drawn bar only outside the shell", async () => {
  const titleElement = { textContent: "" };
  const plain = await startHelper({ titleElement });
  plain.cc.setTitle("Groceries");
  assert.equal(plain.browser.win.document.title, "Groceries");
  assert.equal(titleElement.textContent, "Groceries");

  const shellTitle = { textContent: "" };
  const shell = await startHelper({ titleElement: shellTitle, ua: DESKTOP_UA + " clawchat/1.9.0 ccshell/1" });
  shell.cc.setTitle("Groceries");
  assert.equal(shell.browser.win.document.title, "Groceries");
  assert.equal(shellTitle.textContent, "", "the shell draws the title natively");
});

test("miniapp helper detects the ClawChat shell from the user agent and reports the capsule", () => {
  const plain = loadHelper(fakeBrowser());
  assert.equal(plain.isInClawChatShell(), false);
  assert.equal(plain.isInClawChat(), false);
  assert.equal(plain.capsuleRect(), null);

  const oldShell = loadHelper(fakeBrowser({ ua: DESKTOP_UA + " clawchat/1.9.0" }));
  assert.equal(oldShell.isInClawChat(), true);
  assert.equal(oldShell.isInClawChatShell(), false);

  const phone = loadHelper(fakeBrowser({ ua: PHONE_UA + " clawchat/1.9.0 ccshell/1" }));
  assert.equal(phone.isInClawChatShell(), true);
  assert.deepEqual({ ...phone.capsuleRect() }, { top: 6, left: 306, width: 87, height: 32, right: 393, bottom: 38 });

  const desktopRtl = loadHelper(fakeBrowser({ ua: DESKTOP_UA + " clawchat/1.9.0 ccshell/1", lang: "ar" }));
  assert.deepEqual({ ...desktopRtl.capsuleRect() }, { top: 6, left: 12, width: 76, height: 27, right: 88, bottom: 33 });
});

test("miniapp helper host actions return false outside ClawChat and only accept relative share paths", async () => {
  const outside = await startHelper();
  assert.equal(outside.cc.share({ path: "/#/note/1" }), false);
  assert.equal(outside.cc.close(), false);

  const inside = await startHelper({ ua: PHONE_UA + " clawchat/1.9.0 ccshell/1" });
  assert.equal(inside.cc.share({ path: "https://evil.example/" }), false);
  assert.equal(inside.cc.share({ path: "//evil.example/" }), false);
  assert.equal(inside.cc.openChat({ draft: "hi" }), false, "no owner_agent_id in the manifest");
  assert.equal(inside.cc.share({ path: "/#/note/1", title: "A & B" }), true);
  assert.equal(inside.browser.win.location.href, "clawchat://liveware/share?path=%2F%23%2Fnote%2F1&title=A%20%26%20B");
  assert.equal(inside.cc.close(), true);
  assert.equal(inside.browser.win.location.href, "clawchat://liveware/close");
});

test("miniapp helper rejects share paths that a URL parser could turn into another host", async () => {
  const { cc, browser } = await startHelper({ ua: PHONE_UA + " clawchat/1.9.0 ccshell/1" });
  browser.win.location.href = "unchanged";
  for (const path of ["/\t/evil.example", "/\n/evil.example", "/\\evil.example", "javascript:alert(1)",
    "/ /evil.example", "x/y", "", null]) {
    assert.equal(cc.share({ path }), false, JSON.stringify(path));
  }
  assert.equal(browser.win.location.href, "unchanged");
});

test("miniapp helper openChat targets the manifest owner agent with an encoded draft", async () => {
  const { cc, browser } = await startHelper({
    ua: PHONE_UA + " clawchat/1.9.0 ccshell/1",
    manifest: { ...EXAMPLE_MANIFEST, owner_agent_id: "agt_example" },
  });
  assert.equal(cc.openChat({ draft: "hi there?" }), true);
  assert.equal(browser.win.location.href, "clawchat://u/agt_example?chat=1&draft=hi%20there%3F");
});

test("miniapp helper tolerates malformed percent-encoding in routes", async () => {
  const { last, cc } = await startHelper({ hash: "#/note/100%?q=%E0%A4" });
  assert.deepEqual(last(), { route: "/note/100%", query: { q: "%E0%A4" }, kind: "launch", depth: 1 });
  assert.equal(cc.pageWindow().navigationBarTitleText, "Note");
});

test("miniapp helper pageWindow merges the global window with the page override", async () => {
  const { cc } = await startHelper();
  const w = cc.pageWindow("/note/5");
  assert.equal(w.navigationBarTitleText, "Note");
  assert.equal(w.navigationBarBackgroundColor, EXAMPLE_MANIFEST.window.navigationBarBackgroundColor);
  assert.equal(cc.pageWindow("/tags").navigationBarTitleText, EXAMPLE_MANIFEST.window.navigationBarTitleText);
});

test("miniapp helper serializes calls made while a history jump is in flight", async () => {
  const { browser, cc, last } = await startHelper();
  cc.navigateTo("/note/1");
  cc.navigateTo("/note/2");
  cc.switchTab("/tags");
  cc.switchTab("/about"); // second tap before the first unwind finished
  await tick();
  await tick();
  assert.deepEqual(last(), { route: "/about", query: {}, kind: "switchTab", depth: 1 });
  assert.equal(browser.index(), 0);

  cc.navigateTo("/note/3");
  assert.equal(cc.navigateBack(1), true);
  assert.equal(cc.navigateBack(1), true); // double tap: queued, then nothing left to pop
  cc.navigateTo("/note/4"); // queued behind the back navigation
  await tick();
  await tick();
  assert.equal(browser.index(), 1);
  assert.deepEqual(last(), { route: "/note/4", query: {}, kind: "navigateTo", depth: 2 });
  assert.deepEqual(browser.entries(), ["#/about", "#/note/4"]);
});

test("miniapp helper keeps the page depth across a reload", async () => {
  const first = await startHelper();
  first.cc.navigateTo("/note/1");
  first.cc.navigateTo("/note/2");
  // Reload: same history entries and state, a fresh helper instance.
  const again = await startHelper({ browser: first.browser });
  assert.deepEqual(again.last(), { route: "/note/2", query: {}, kind: "launch", depth: 3 });
});

test("miniapp helper redirects a host fragment change that would exceed the stack cap", async () => {
  const { browser, cc, last } = await startHelper();
  for (let i = 1; i < 10; i += 1) cc.navigateTo("/note/" + i);
  browser.hostNavigate("#/note/77");
  await tick();
  assert.deepEqual(last(), { route: "/note/77", query: {}, kind: "redirectTo", depth: 10 });
  assert.equal(browser.index(), 9);
  browser.win.history.go(1); // forward onto the abandoned host entry is undone
  await tick();
  await tick();
  assert.equal(browser.index(), 9);
  assert.equal(cc.depth(), 10);
});

test("miniapp helper loads the manifest from the fallback path when the well-known one fails", async () => {
  const browser = fakeBrowser();
  const asked = [];
  browser.win.fetch = (url) => {
    asked.push(url);
    if (url === "/clawchat-miniapp.json") return Promise.resolve({ ok: true, json: () => Promise.resolve(EXAMPLE_MANIFEST) });
    return Promise.resolve({ ok: false, json: () => Promise.reject(new Error("unused")) });
  };
  const cc = loadHelper(browser);
  const routes = [];
  const m = await cc.init({ onRoute: (route) => routes.push(route) });
  assert.deepEqual(asked, ["/.well-known/clawchat-miniapp.json", "/clawchat-miniapp.json"]);
  assert.equal(m.entry, "/notes");
  assert.deepEqual(routes, ["/notes"]);
});

test("miniapp helper turns visibilitychange into onShow / onHide", async () => {
  const { browser, cc } = await startHelper();
  const calls = [];
  const off = cc.onHide(() => calls.push("hide"));
  cc.onShow(() => calls.push("show"));
  browser.setVisibility("hidden");
  browser.setVisibility("visible");
  off();
  browser.setVisibility("hidden");
  assert.deepEqual(calls, ["hide", "show"]);
});

test("miniapp helper is a small file whose version matches the template entry", () => {
  assert.ok(Buffer.byteLength(HELPER_SOURCE) <= 10 * 1024, "helper must stay under 10 KB");
  const meta = JSON.parse(fs.readFileSync(path.join(TEMPLATE, "liveware.json"), "utf8"));
  const browser = fakeBrowser();
  assert.equal(loadHelper(browser).version, meta.version);
  assert.equal(browser.win.ClawChatMiniapp.version, meta.version);
});

test("example mini app manifest follows the manifest rules", () => {
  const m = EXAMPLE_MANIFEST;
  assert.equal(m.manifest_version, 1);
  for (const key of ["name", "version", "entry"]) assert.equal(typeof m[key], "string");
  assert.match(m.version, /^\d+\.\d+\.\d+$/);
  const routes = m.pages.map((p) => p.route);
  assert.ok(routes.includes(m.entry));
  assert.ok(m.tabBar.list.length >= 2 && m.tabBar.list.length <= 5);
  for (const tab of m.tabBar.list) assert.ok(routes.includes(tab.route), `${tab.route} must be a page`);
  const colors = [m.tabBar.color, m.tabBar.selectedColor, m.tabBar.backgroundColor,
    m.window.navigationBarBackgroundColor, m.window.backgroundColor, m.window.dark.navigationBarBackgroundColor];
  for (const c of colors) assert.match(c, /^#[0-9A-F]{6}$/i);
});

test("miniapp-template is listed for both targets in the generated manifest", () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(ROOT, "livewares/manifest.json"), "utf8"));
  const meta = JSON.parse(fs.readFileSync(path.join(TEMPLATE, "liveware.json"), "utf8"));
  for (const target of ["openclaw", "hermes"]) {
    const entry = manifest.livewares[target]["miniapp-template"];
    assert.equal(entry.version, meta.version);
    const files = entry.files.map((f) => f.path);
    for (const f of ["miniapp-template/clawchat-miniapp.js", "miniapp-template/example/web/clawchat-miniapp.json",
      "miniapp-template/README.md"]) {
      assert.ok(files.includes(f), `${target} must ship ${f}`);
    }
    assert.ok(!files.some((f) => f.includes("/web/public/") || f.includes("__pycache__")), "no generated files");
  }
});

// ---- Mini app example page script (example/web/assets-src/app.js) ----

const EXAMPLE_APP = fs.readFileSync(path.join(TEMPLATE, "example/web/assets-src/app.js"), "utf8");

class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.listeners = {};
    this.textContent = "";
    this.hidden = false;
    this.value = "";
  }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  removeAttribute(k) { delete this.attributes[k]; }
  appendChild(c) { this.children.push(c); return c; }
  replaceChildren(...nodes) { this.children = nodes; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  dispatch(type, ev = {}) { (this.listeners[type] || []).forEach((fn) => fn({ preventDefault() {}, ...ev })); }
}

const textOf = (node) => node.textContent + node.children.map(textOf).join(" ");

// Loads the helper and the example app into one fake page whose API requests stay
// pending until the test settles them.
async function startExampleApp() {
  const browser = fakeBrowser();
  const { win } = browser;
  const ids = {};
  for (const id of ["view", "navbar", "nav-back", "tabbar", "nav-title"]) ids[id] = new FakeElement("div");
  Object.assign(win.document, {
    getElementById: (id) => ids[id],
    createElement: (tag) => new FakeElement(tag),
    body: { classList: { toggle() {} } },
  });
  const requests = [];
  win.fetch = (url, options = {}) => {
    if (url.endsWith("clawchat-miniapp.json")) {
      return Promise.resolve({ ok: true, json: () => Promise.resolve(EXAMPLE_MANIFEST) });
    }
    return new Promise((resolve, reject) => {
      requests.push({
        url,
        method: options.method || "GET",
        ok: (body) => resolve({ ok: true, json: () => Promise.resolve(body) }),
        fail: () => reject(new Error("network down")),
      });
    });
  };
  vm.runInNewContext(HELPER_SOURCE, win);
  vm.runInNewContext(EXAMPLE_APP, win);
  for (let i = 0; i < 5; i += 1) await tick();
  const settle = async () => { for (let i = 0; i < 5; i += 1) await tick(); };
  return { win, view: ids.view, requests, settle };
}

test("example app ignores a list response that arrives after the user switched tabs", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  assert.equal(requests[0].url, "/api/notes");
  win.cc.switchTab("/about");
  assert.equal(win.document.title, "About");
  requests[0].ok({ notes: [{ id: "1", title: "Stale note", tag: "" }] });
  await settle();
  assert.equal(win.document.title, "About");
  assert.match(textOf(view), /Helper/);
  assert.doesNotMatch(textOf(view), /Stale note/);
});

test("example app ignores a failed request from a route the user already left", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  win.cc.switchTab("/about");
  requests[0].fail();
  await settle();
  assert.doesNotMatch(textOf(view), /Could not load/);
  assert.equal(win.document.title, "About");
});

test("example app does not re-render the list when a note is created after leaving the page", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  requests[0].ok({ notes: [] });
  await settle();
  const form = view.children[0];
  form.children[0].value = "Milk";
  form.dispatch("submit");
  const post = requests.find((r) => r.method === "POST");
  assert.ok(post, "submitting the form posts the note");
  win.cc.switchTab("/about");
  post.ok({ id: "2", title: "Milk", body: "", tag: "" });
  await settle();
  assert.equal(win.document.title, "About");
  assert.match(textOf(view), /Helper/);
  assert.equal(requests.filter((r) => r.method === "GET").length, 1, "no list reload for a left page");
});

test("example app still renders responses for the current route", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  requests[0].ok({ notes: [{ id: "1", title: "Fresh note", tag: "start" }] });
  await settle();
  assert.equal(win.document.title, "Pocket Notes");
  assert.match(textOf(view), /Fresh note/);
});

test("example app drops an older list response after re-rendering in place for a new note", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  const form = view.children[0]; // rendered at once, before the first list response
  form.children[0].value = "Milk";
  form.dispatch("submit");
  requests.find((r) => r.method === "POST").ok({ id: "2", title: "Milk", body: "", tag: "" });
  await settle();
  const gets = requests.filter((r) => r.method === "GET");
  assert.equal(gets.length, 2, "the list reloads after the POST");
  gets[1].ok({ notes: [{ id: "2", title: "Milk", tag: "" }] });
  await settle();
  gets[0].ok({ notes: [] }); // the first, older list response arrives last
  await settle();
  assert.match(textOf(view), /Milk/);
  assert.equal(win.document.title, "Pocket Notes");
});

test("example app keeps the title of the page the user moved to when a note loads late", async () => {
  const { win, view, requests, settle } = await startExampleApp();
  requests[0].ok({ notes: [] });
  await settle();
  win.cc.navigateTo("/note/1");
  const note = requests.find((r) => r.url === "/api/notes/1");
  win.cc.switchTab("/tags");
  await settle();
  note.ok({ id: "1", title: "Late note", body: "", tag: "" });
  await settle();
  assert.equal(win.document.title, "Tags");
  assert.doesNotMatch(textOf(view), /Late note/);
});
