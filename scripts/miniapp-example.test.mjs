// Executes the mini app template's example page scripts
// (livewares/miniapp-template/example/miniapp/) against a mocked `cc` API, the
// way the ClawChat runtime loads them: CommonJS-style modules with `Page`,
// `require` and `cc` as globals and no DOM.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PKG = path.join(ROOT, "livewares/miniapp-template/example/miniapp");

const flush = async () => {
  for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
};

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function fakeCc({ request, storage = {} } = {}) {
  const store = new Map(Object.entries(storage));
  const calls = { toasts: [], navigate: [], share: [], titles: [], storageRemoved: [] };
  const cc = {
    request: request || (() => Promise.reject({ code: "offline" })),
    storage: {
      get: async (k) => (store.has(k) ? store.get(k) : null),
      set: async (k, v) => {
        store.set(k, v);
      },
      remove: async (k) => {
        calls.storageRemoved.push(k);
        store.delete(k);
      },
    },
    showToast: (o) => {
      calls.toasts.push(o.title);
      return Promise.resolve();
    },
    showModal: () => Promise.resolve({ confirm: true }),
    navigateTo: (o) => {
      calls.navigate.push(o.url);
      return Promise.resolve();
    },
    navigateBack: () => Promise.resolve(),
    switchTab: () => Promise.resolve(),
    setNavigationBarTitle: (o) => {
      calls.titles.push(o.title);
      return Promise.resolve();
    },
    share: (o) => {
      calls.share.push(o);
      return Promise.resolve();
    },
    openChat: () => Promise.resolve(),
    getSystemInfo: () => ({
      lang: "en",
      theme: "light",
      platform: "ios",
      safeArea: { top: 0, right: 0, bottom: 34, left: 0 },
      capsule: { top: 44, right: 12, width: 88, height: 32 },
      runtime: 1,
    }),
    getViewer: () => ({ userId: "user-1" }),
  };
  return { cc, store, calls };
}

// Loads a package module like the runtime: module scope with `require`,
// `module`, `exports`, `cc` and `Page` provided; require() resolves
// package-relative paths.
function loadModule(rel, cc, Page, cache = new Map()) {
  const file = path.join(PKG, rel);
  if (cache.has(file)) return cache.get(file).exports;
  const module = { exports: {} };
  cache.set(file, module);
  const src = fs.readFileSync(file, "utf8");
  // eslint-disable-next-line no-new-func
  const fn = new Function("require", "module", "exports", "cc", "Page", src);
  const dir = path.posix.dirname(rel);
  const require = (p) => loadModule(path.posix.normalize(path.posix.join(dir, p)), cc, Page, cache);
  fn(require, module, module.exports, cc, Page);
  return module.exports;
}

function loadPage(name, cc) {
  let def = null;
  loadModule(`pages/${name}.js`, cc, (d) => {
    def = d;
  });
  assert.ok(def, `pages/${name}.js must call Page()`);
  const inst = Object.create(def);
  inst.data = JSON.parse(JSON.stringify(def.data || {}));
  inst.setData = (patch) => {
    for (const [k, v] of Object.entries(patch)) inst.data[k] = v;
  };
  return inst;
}

const ok = (data) => Promise.resolve({ status: 200, data });

test("parseTagsInput keeps tags named like Object.prototype members", () => {
  const api = loadModule("lib/api.js", fakeCc().cc, () => {});
  assert.deepEqual(
    api.parseTagsInput("constructor, toString, home, home, , __proto__"),
    ["constructor", "toString", "home", "__proto__"],
  );
  const many = Array.from({ length: 12 }, (_, i) => `t${i}`).join(",");
  assert.equal(api.parseTagsInput(many).length, 8);
});

test("notes page restores the unsent draft from cc.storage", async () => {
  const { cc } = fakeCc({
    request: () => ok({ notes: [] }),
    storage: { draft_note: { title: "Half", body: "written", tags: "a" } },
  });
  const page = loadPage("notes", cc);
  page.onLoad({});
  await flush();
  assert.equal(page.data.draftTitle, "Half");
  assert.equal(page.data.draftBody, "written");
  assert.equal(page.data.draftTags, "a");
});

test("notes page keeps a draft edited while the save is in flight", async () => {
  const pending = deferred();
  const sent = [];
  const { cc, store, calls } = fakeCc({
    request: (o) => {
      if (o.method === "POST") {
        assert.equal(o.data, undefined);
        assert.equal(o.header, undefined);
        sent.push(o.body);
        return pending.promise;
      }
      return ok({ notes: [] });
    },
  });
  const page = loadPage("notes", cc);
  page.onLoad({});
  page.onTitleInput({ detail: { value: "First" } });
  page.onCreate();
  page.onTitleInput({ detail: { value: "Second" } });
  await flush();
  pending.resolve({ status: 201, data: { id: "n1" } });
  await flush();
  assert.equal(sent[0].title, "First");
  assert.equal(page.data.draftTitle, "Second");
  assert.equal(page.data.saving, false);
  assert.deepEqual(store.get("draft_note"), { title: "Second", body: "", tags: "" });
  assert.ok(!calls.storageRemoved.includes("draft_note"));
});

test("notes page clears the draft after a save when nothing changed meanwhile", async () => {
  const { cc, store } = fakeCc({
    request: (o) => (o.method === "POST" ? ok({ id: "n1" }) : ok({ notes: [] })),
  });
  const page = loadPage("notes", cc);
  page.onLoad({});
  page.onTitleInput({ detail: { value: "Only" } });
  page.onTagsInput({ detail: { value: "x, y" } });
  page.onCreate();
  await flush();
  assert.equal(page.data.draftTitle, "");
  assert.equal(page.data.draftTags, "");
  assert.ok(!store.has("draft_note"));
});

test("notes page keeps the draft and shows a toast when the save fails", async () => {
  const { cc, store, calls } = fakeCc({
    request: (o) => (o.method === "POST" ? Promise.reject({ code: "offline" }) : ok({ notes: [] })),
  });
  const page = loadPage("notes", cc);
  page.onLoad({});
  page.onTitleInput({ detail: { value: "Keep me" } });
  page.onCreate();
  await flush();
  assert.equal(page.data.draftTitle, "Keep me");
  assert.equal(page.data.saving, false);
  assert.deepEqual(store.get("draft_note"), { title: "Keep me", body: "", tags: "" });
  assert.equal(calls.toasts.at(-1), "You appear to be offline.");
});

test("notes page ignores a list response that a newer load superseded", async () => {
  const first = deferred();
  const second = deferred();
  const queue = [first, second];
  const { cc } = fakeCc({ request: () => queue.shift().promise });
  const page = loadPage("notes", cc);
  page.onLoad({});
  page.loadNotes("");
  page.loadNotes("work");
  second.resolve({ status: 200, data: { notes: [{ id: "new" }] } });
  await flush();
  first.resolve({ status: 200, data: { notes: [{ id: "old" }] } });
  await flush();
  assert.deepEqual(page.data.notes.map((n) => n.id), ["new"]);
});

test("notes page shows an error with retry when the list request fails", async () => {
  const { cc } = fakeCc({ request: () => Promise.reject({ code: "timeout" }) });
  const page = loadPage("notes", cc);
  page.onLoad({});
  page.loadNotes("");
  await flush();
  assert.equal(page.data.loading, false);
  assert.equal(page.data.error, "The request timed out.");
});

test("note page sets navigation bar title directly and shares a route path without #", async () => {
  const { cc, calls } = fakeCc({
    request: () => ok({ id: "abc", title: "Groceries", body: "milk", tags: ["home"] }),
  });
  const page = loadPage("note", cc);
  page.onLoad({ id: "abc" });
  await flush();
  assert.equal(page.data.note.title, "Groceries");
  assert.deepEqual(calls.titles, ["Groceries"]);
  page.onShare();
  await flush();
  assert.deepEqual(calls.share[0], { path: "/note/abc", title: "Groceries" });
  assert.equal("desc" in calls.share[0], false);
  const noteSrc = fs.readFileSync(path.join(PKG, "pages", "note.js"), "utf8");
  assert.doesNotMatch(noteSrc, /typeof\s+cc\.setNavigationBarTitle/);
});

test("note page updates a note with cc.request body and refreshes the title", async () => {
  const sent = [];
  const { cc, calls } = fakeCc({
    request: (o) => {
      if (o.method === "PUT") {
        assert.equal(o.data, undefined);
        assert.equal(o.header, undefined);
        sent.push(o.body);
        return ok({ id: "abc", title: o.body.title, body: o.body.body, tags: o.body.tags });
      }
      return ok({ id: "abc", title: "Old", body: "body", tags: [] });
    },
  });
  const page = loadPage("note", cc);
  page.onLoad({ id: "abc" });
  await flush();
  page.onStartEdit();
  page.onTitleInput({ detail: { value: "Updated" } });
  page.onSaveEdit();
  await flush();
  assert.deepEqual(sent, [{ title: "Updated", body: "body", tags: [] }]);
  assert.deepEqual(calls.titles, ["Old", "Updated"]);
});

test("about page reads runtime info from cc.getSystemInfo without nonexistent version fields", () => {
  const { cc } = fakeCc();
  const page = loadPage("about", cc);
  page.onShow();
  assert.equal(page.data.version, "1.0.0");
  assert.equal(page.data.runtime, "1");
  assert.equal(page.data.platform, "ios");
  assert.equal(page.data.theme, "light");
  assert.equal(page.data.lang, "en");
  assert.equal(page.data.userId, "user-1");
  const aboutSrc = fs.readFileSync(path.join(PKG, "pages", "about.js"), "utf8");
  assert.doesNotMatch(aboutSrc, /info\.(appVersion|version)\b/);
});

test("example page scripts use no DOM or network globals", () => {
  const banned = /\b(document|window|fetch|XMLHttpRequest|WebSocket|localStorage)\b/;
  for (const dir of ["pages", "lib"]) {
    for (const f of fs.readdirSync(path.join(PKG, dir)).filter((n) => n.endsWith(".js"))) {
      const src = fs.readFileSync(path.join(PKG, dir, f), "utf8").replace(/\/\/.*$/gm, "");
      assert.doesNotMatch(src, banned, `${dir}/${f}`);
    }
  }
  if (fs.existsSync(path.join(PKG, "app.js"))) {
    assert.doesNotMatch(fs.readFileSync(path.join(PKG, "app.js"), "utf8"), banned);
  }
});
