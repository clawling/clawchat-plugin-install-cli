/*! clawchat-miniapp.js — ClawChat mini app helper. MIT. No dependencies, ES2017. */
(function (root) {
  "use strict";
  var VERSION = "1.0.0";
  var MAX_DEPTH = 10;
  var MANIFEST_PATHS = ["/.well-known/clawchat-miniapp.json", "/clawchat-miniapp.json"];
  var CAPSULE = {
    mobile: { top: 6, side: 7, width: 87, height: 32 },
    desktop: { top: 6, side: 12, width: 76, height: 27 },
  };

  function create(win) {
    var doc = win.document;
    var hist = win.history;
    var ua = function () { return (win.navigator && win.navigator.userAgent) || ""; };
    var opts = {};
    var manifest = null;
    var depth = 1;
    var pending = null; // { route, kind } while history.go() unwinds to the bottom
    var skipPops = 0;
    var listeners = { show: [], hide: [] };

    function parse(hash) {
      var h = String(hash || "").replace(/^#/, "");
      if (h.charAt(0) !== "/") return null;
      var i = h.indexOf("?");
      var path = i < 0 ? h : h.slice(0, i);
      var query = {};
      if (i >= 0) {
        h.slice(i + 1).split("&").forEach(function (pair) {
          if (!pair) return;
          var j = pair.indexOf("=");
          var k = j < 0 ? pair : pair.slice(0, j);
          var v = j < 0 ? "" : pair.slice(j + 1);
          try { query[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " ")); } catch (e) { /* skip bad pair */ }
        });
      }
      return { path: path, query: query, full: h };
    }

    function normalize(route) {
      var r = parse(route);
      if (!r) throw new TypeError("cc: route must start with '/'");
      return r.full;
    }

    function match(path) {
      var pages = (manifest && manifest.pages) || [];
      for (var i = 0; i < pages.length; i++) {
        var a = String(pages[i].route || "").split("/");
        var b = path.split("/");
        if (a.length !== b.length) continue;
        var params = {};
        var ok = a.every(function (seg, k) {
          if (seg.charAt(0) === ":" && b[k]) { params[seg.slice(1)] = decodeURIComponent(b[k]); return true; }
          return seg === b[k];
        });
        if (ok) return { page: pages[i], params: params };
      }
      return null;
    }

    function isTab(path) {
      var list = (manifest && manifest.tabBar && manifest.tabBar.list) || [];
      return list.some(function (t) { return t.route === path; });
    }

    function entry() {
      return (manifest && typeof manifest.entry === "string" && manifest.entry) || "/";
    }

    function current() {
      return parse(win.location.hash) || parse("#" + entry());
    }

    function write(method, route) {
      hist[method]({ ccDepth: depth }, "", "#" + route);
    }

    function emit(kind) {
      var r = current();
      var m = match(r.path);
      if (typeof opts.onRoute === "function") {
        opts.onRoute(r.path, r.query, kind, {
          depth: depth,
          isTab: isTab(r.path),
          params: m ? m.params : {},
          page: m ? m.page : null,
        });
      }
    }

    function toBottom(route, kind) {
      if (depth > 1) {
        pending = { route: route, kind: kind };
        hist.go(-(depth - 1));
        return;
      }
      depth = 1;
      write("replaceState", route);
      emit(kind);
    }

    // The host changed the fragment (tab bar, home button, warm instance, shared link):
    // the browser added an entry without our state.
    function external() {
      var r = current();
      depth += 1;
      if (r.path === entry()) return toBottom(r.full, "reLaunch");
      if (isTab(r.path)) return toBottom(r.full, "switchTab");
      if (depth > MAX_DEPTH) {
        depth -= 1;
        pending = { route: r.full, kind: "redirectTo" };
        hist.go(-1);
        return;
      }
      write("replaceState", r.full);
      emit("navigateTo");
    }

    function onPop(ev) {
      if (skipPops > 0) { skipPops -= 1; return; }
      var st = ev && ev.state;
      var d = st && typeof st.ccDepth === "number" ? st.ccDepth : 0;
      if (pending) {
        if (!d) return;
        var p = pending;
        pending = null;
        depth = d;
        write("replaceState", p.route);
        emit(p.kind);
        return;
      }
      if (!d) return external();
      if (d > depth) {
        // Forward navigation is not offered by the shell; undo it.
        skipPops = 1;
        hist.go(depth - d);
        return;
      }
      depth = d;
      emit("navigateBack");
    }

    function onHashChange() {
      var st = hist.state;
      if (pending || (st && typeof st.ccDepth === "number")) return;
      external();
    }

    function loadManifest(url) {
      var urls = url ? [url] : MANIFEST_PATHS.slice();
      if (typeof win.fetch !== "function") return Promise.resolve(null);
      var next = function () {
        var u = urls.shift();
        if (!u) return null;
        return win.fetch(u, { cache: "no-store", credentials: "same-origin" })
          .then(function (res) { return res.ok ? res.json() : next(); })
          .catch(function () { return next(); });
      };
      return Promise.resolve(next());
    }

    function deepLink(url) {
      if (!cc.isInClawChat()) return false;
      (win.top || win).location.href = url;
      return true;
    }

    function relativePath(p) {
      return typeof p === "string" && /^[/#]/.test(p) && !/^\/\/|[\\]|^[^#?]*:/.test(p);
    }

    var cc = {
      version: VERSION,
      init: function (options) {
        opts = options || {};
        var started = function (m) {
          manifest = m && typeof m === "object" ? m : null;
          var st = hist.state;
          if (st && typeof st.ccDepth === "number") {
            depth = st.ccDepth;
          } else {
            depth = 1;
            write("replaceState", current().full);
          }
          win.addEventListener("popstate", onPop);
          win.addEventListener("hashchange", onHashChange);
          doc.addEventListener("visibilitychange", function () {
            var fns = doc.visibilityState === "hidden" ? listeners.hide : listeners.show;
            fns.slice().forEach(function (fn) { fn(); });
          });
          emit("launch");
          return manifest;
        };
        if (opts.manifest) return Promise.resolve(started(opts.manifest));
        return loadManifest(opts.manifestUrl).then(started);
      },
      manifest: function () { return manifest; },
      route: function () { return current(); },
      depth: function () { return depth; },
      isTab: isTab,
      pageWindow: function (path) {
        var base = (manifest && manifest.window) || {};
        var m = match(path || current().path);
        var own = (m && m.page.window) || {};
        var out = {};
        Object.keys(base).forEach(function (k) { out[k] = base[k]; });
        Object.keys(own).forEach(function (k) { out[k] = own[k]; });
        return out;
      },
      navigateTo: function (route) {
        var r = normalize(route);
        if (depth >= MAX_DEPTH) return cc.redirectTo(r);
        depth += 1;
        write("pushState", r);
        emit("navigateTo");
      },
      redirectTo: function (route) {
        write("replaceState", normalize(route));
        emit("redirectTo");
      },
      switchTab: function (route) { toBottom(normalize(route), "switchTab"); },
      reLaunch: function (route) { toBottom(normalize(route || entry()), "reLaunch"); },
      navigateBack: function (n) {
        var steps = Math.min(Math.max(1, n | 0), depth - 1);
        if (steps < 1) return false;
        hist.go(-steps);
        return true;
      },
      setTitle: function (text) {
        var t = String(text == null ? "" : text);
        doc.title = t;
        if (!cc.isInClawChatShell() && opts.titleElement) opts.titleElement.textContent = t;
      },
      isInClawChatShell: function () { return /\bccshell\/\d+/.test(ua()); },
      isInClawChat: function () { return /\bclawchat\/\d+/i.test(ua()); },
      capsuleRect: function () {
        if (!cc.isInClawChatShell()) return null;
        var g = /Android|iPhone|iPad|iPod|Mobile/.test(ua()) ? CAPSULE.mobile : CAPSULE.desktop;
        var el = doc.documentElement;
        var rtl = (el && (el.dir || "").toLowerCase() === "rtl") || /^ar\b/i.test((el && el.lang) || "");
        var w = win.innerWidth || 0;
        var left = rtl ? g.side : w - g.side - g.width;
        return { top: g.top, left: left, width: g.width, height: g.height, right: left + g.width, bottom: g.top + g.height };
      },
      share: function (o) {
        o = o || {};
        if (!relativePath(o.path)) return false;
        var q = "path=" + encodeURIComponent(o.path);
        if (o.title) q += "&title=" + encodeURIComponent(o.title);
        if (o.desc) q += "&desc=" + encodeURIComponent(o.desc);
        return deepLink("clawchat://liveware/share?" + q);
      },
      openChat: function (o) {
        var id = manifest && manifest.owner_agent_id;
        if (typeof id !== "string" || !id) return false;
        var draft = (o && o.draft) || "";
        return deepLink("clawchat://u/" + encodeURIComponent(id) + "?chat=1&draft=" + encodeURIComponent(draft));
      },
      close: function () { return deepLink("clawchat://liveware/close"); },
      onShow: function (fn) { return on("show", fn); },
      onHide: function (fn) { return on("hide", fn); },
    };

    function on(name, fn) {
      listeners[name].push(fn);
      return function () {
        var i = listeners[name].indexOf(fn);
        if (i >= 0) listeners[name].splice(i, 1);
      };
    }

    return cc;
  }

  root.ClawChatMiniapp = { create: create, version: VERSION };
  if (root.document && root.history) root.cc = create(root);
})(typeof window !== "undefined" ? window : this);
