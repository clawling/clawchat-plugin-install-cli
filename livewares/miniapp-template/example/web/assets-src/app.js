(function () {
  "use strict";
  var cc = window.cc;
  var view = document.getElementById("view");
  var navbar = document.getElementById("navbar");
  var back = document.getElementById("nav-back");
  var tabbar = document.getElementById("tabbar");
  var inShell = cc.isInClawChatShell();
  var renderId = 0; // bumped on every route; late async results for older routes are dropped

  // Wrap an async callback so it only runs while the route that started it is current.
  function live(fn) {
    var id = renderId;
    return function (value) {
      if (id === renderId) return fn(value);
    };
  }

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "text") node.textContent = attrs[k];
      else if (k === "onclick") node.addEventListener("click", attrs[k]);
      else node.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) { node.appendChild(c); });
    return node;
  }

  function api(path, options) {
    return fetch(path, options).then(function (res) {
      return res.json().then(function (body) {
        if (!res.ok) throw new Error(body.error || "request_failed");
        return body;
      });
    });
  }

  function show(nodes) {
    view.replaceChildren.apply(view, nodes);
  }

  function failed(err) {
    show([el("p", { class: "error", text: "Could not load (" + err.message + "). Pull to refresh or try again." })]);
  }

  function notesPage() {
    renderId += 1; // also re-rendered in place after a POST: drop older list responses
    cc.setTitle("Pocket Notes");
    var input = el("input", { name: "title", placeholder: "New note title", required: "required", maxlength: "80" });
    var form = el("form", { class: "form" }, [input, el("button", { type: "submit", text: "Add note" })]);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      api("/api/notes", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: input.value }) })
        // Async callback: re-render in place. Only call cc.navigateTo synchronously inside a
        // tap handler; after a timer or network reply use cc.redirectTo.
        .then(live(function () { notesPage(); }))
        .catch(live(failed));
    });
    show([form, el("p", { class: "empty", text: "Loading…" })]);
    api("/api/notes").then(live(function (data) {
      var list = data.notes.map(function (n) {
        return el("button", { class: "card", type: "button",
          onclick: function () { cc.navigateTo("/note/" + encodeURIComponent(n.id)); } },
          [el("strong", { text: n.title }), el("br"), el("small", { text: n.tag || "no tag" })]);
      });
      show([form].concat(list.length ? list : [el("p", { class: "empty", text: "No notes yet. Add one above." })]));
    })).catch(live(failed));
  }

  function notePage(id) {
    cc.setTitle(cc.pageWindow().navigationBarTitleText || "Note");
    api("/api/notes/" + encodeURIComponent(id)).then(live(function (note) {
      cc.setTitle(note.title);
      var nodes = [el("h2", { text: note.title }), el("p", { text: note.body || "Empty note." })];
      if (cc.isInClawChat()) {
        nodes.push(el("button", { class: "action", type: "button", text: "Share",
          onclick: function () { cc.share({ path: "/#/note/" + encodeURIComponent(id), title: note.title }); } }));
      }
      show(nodes);
    })).catch(live(failed));
  }

  function tagsPage() {
    cc.setTitle("Tags");
    api("/api/notes").then(live(function (data) {
      var tags = {};
      data.notes.forEach(function (n) { if (n.tag) tags[n.tag] = (tags[n.tag] || 0) + 1; });
      var names = Object.keys(tags).sort();
      show(names.length ? names.map(function (t) {
        return el("p", { class: "card", text: t + " · " + tags[t] });
      }) : [el("p", { class: "empty", text: "No tags yet." })]);
    })).catch(live(failed));
  }

  function aboutPage() {
    cc.setTitle("About");
    var m = cc.manifest() || {};
    var nodes = [el("p", { text: (m.name || "Pocket Notes") + " " + (m.version || "") }),
      el("p", { class: "empty", text: "Helper " + cc.version + (inShell ? " · ClawChat shell" : " · browser") })];
    if (cc.isInClawChat()) {
      nodes.push(el("button", { class: "action", type: "button", text: "Close", onclick: function () { cc.close(); } }));
    }
    show(nodes);
  }

  var tabsBuilt = false;

  function renderBars(path, info) {
    if (inShell) return;
    if (!tabsBuilt) { tabsBuilt = true; buildTabbar(); }
    navbar.hidden = false;
    back.hidden = info.depth <= 1;
    tabbar.hidden = !info.isTab;
    Array.prototype.forEach.call(tabbar.children, function (a) {
      if (a.dataset.route === path) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
  }

  function buildTabbar() {
    var m = cc.manifest();
    var list = (m && m.tabBar && m.tabBar.list) || [];
    list.forEach(function (t) {
      var a = el("a", { href: "#" + t.route, text: t.text });
      a.dataset.route = t.route;
      a.addEventListener("click", function (ev) { ev.preventDefault(); cc.switchTab(t.route); });
      tabbar.appendChild(a);
    });
  }

  document.body.classList.toggle("in-shell", inShell);
  back.addEventListener("click", function () { cc.navigateBack(1); });

  cc.init({
    titleElement: document.getElementById("nav-title"),
    onRoute: function (path, query, kind, info) {
      renderId += 1;
      renderBars(path, info);
      if (path === "/notes") return notesPage();
      if (path === "/tags") return tagsPage();
      if (path === "/about") return aboutPage();
      if (info.page && info.page.route === "/note/:id") return notePage(info.params.id);
      cc.redirectTo("/notes");
    },
  });
})();
