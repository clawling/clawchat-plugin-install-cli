/*! clawchat-miniapp.js · ClawChat mini app helper · MIT */
(function (root) {
  "use strict";
  var VERSION = "1.0.0";
  var MAX_DEPTH = 10;
  var MANIFEST_PATHS = ["/.well-known/clawchat-miniapp.json", "/clawchat-miniapp.json"];
  var CAPSULE = { mobile: [6, 7, 87, 32], desktop: [6, 12, 76, 27] }; // top, side, width, height

  function dec(s) {
    try { return decodeURIComponent(s); } catch (e) { return s; }
  }

  function create(win) {
    var doc = win.document;
    var hist = win.history;
    var ua = function () { return (win.navigator && win.navigator.userAgent) || ""; };
    var opts = {};
    var manifest = null;
    var depth = 1;
    var busy = false; // go() in flight
    var queue = []; // calls while busy
    var pending = null; // after go()
    var skipPops = 0;
    var listeners = { show: [], hide: [] };

    function parse(hash) {
      var h = String(hash || "").replace(/^#/, "");
      if (h.charAt(0) !== "/") return null;
      var i = h.indexOf("?");
      var query = {};
      if (i >= 0) {
        h.slice(i + 1).split("&").forEach(function (pair) {
          if (!pair) return;
          var j = pair.indexOf("=");
          var k = j < 0 ? pair : pair.slice(0, j);
          query[dec(k)] = j < 0 ? "" : dec(pair.slice(j + 1).replace(/\+/g, " "));
        });
      }
      return { path: i < 0 ? h : h.slice(0, i), query: query, full: h };
    }

    function normalize(route) {
      var r = parse(route);
      if (!r) throw new TypeError("cc: route must start with '/'");
      return r.full;
    }

    function match(path) {
      var pages = (manifest && manifest.pages) || [];
      var b = path.split("/");
      for (var i = 0; i < pages.length; i++) {
        var a = String(pages[i].route || "").split("/");
        var params = {};
        var ok = a.length === b.length && a.every(function (seg, k) {
          if (seg.charAt(0) === ":" && b[k]) { params[seg.slice(1)] = dec(b[k]); return true; }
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

    function go(n) {
      busy = true;
      hist.go(n);
    }

    function idle(fn) {
      if (busy) queue.push(fn);
      else fn();
    }

    function emit(kind) {
      var r = current();
      var m = match(r.path);
      if (typeof opts.onRoute === "function") {
        opts.onRoute(r.path, r.query, kind, {
          depth: depth, isTab: isTab(r.path), params: m ? m.params : {}, page: m ? m.page : null,
        });
      }
    }

    function toBottom(route, kind) {
      if (depth > 1) {
        pending = { route: route, kind: kind };
        return go(-(depth - 1));
      }
      write("replaceState", route);
      emit(kind);
    }

    // Host changed the hash: mark the entry so forward onto it is undone.
    function external() {
      var r = current();
      depth += 1;
      write("replaceState", r.full);
      if (r.path === entry()) return toBottom(r.full, "reLaunch");
      if (isTab(r.path)) return toBottom(r.full, "switchTab");
      if (depth > MAX_DEPTH) {
        depth -= 1;
        pending = { route: r.full, kind: "redirectTo" };
        return go(-1);
      }
      emit("navigateTo");
    }

    function onPop(ev) {
      busy = false;
      var st = ev && ev.state;
      var d = st && typeof st.ccDepth === "number" ? st.ccDepth : 0;
      if (skipPops > 0) {
        skipPops -= 1;
      } else if (pending && d) {
        depth = d;
        if (pending.kind !== "redirectTo" && d > 1) {
          go(-(d - 1));
        } else {
          var p = pending;
          pending = null;
          write("replaceState", p.route);
          emit(p.kind);
        }
      } else {
        pending = null;
        if (!d) external();
        else if (d > depth) {
          skipPops = 1;
          go(depth - d);
        } else {
          depth = d;
          emit("navigateBack");
        }
      }
      while (!busy && queue.length) queue.shift()();
    }

    function onHashChange() {
      var st = hist.state;
      if (busy || (st && typeof st.ccDepth === "number")) return;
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

    // Same-host path: no scheme, //, \, spaces or controls.
    function relativePath(p) {
      return typeof p === "string" && /^[/#]/.test(p) && !/^\/\/|[\x00-\x20\x7f\\]|^[^#?]*:/.test(p);
    }

    var cc = {
      version: VERSION,
      init: function (options) {
        opts = options || {};
        var started = function (m) {
          manifest = m && typeof m === "object" ? m : null;
          var st = hist.state;
          if (st && typeof st.ccDepth === "number") depth = st.ccDepth;
          else write("replaceState", current().full);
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
        var out = {};
        var m = match(path || current().path);
        [(manifest && manifest.window) || {}, (m && m.page.window) || {}].forEach(function (w) {
          Object.keys(w).forEach(function (k) { out[k] = w[k]; });
        });
        return out;
      },
      navigateTo: function (route) {
        var r = normalize(route);
        var act = win.navigator && win.navigator.userActivation;
        // No push without a user gesture (Android skips such entries) or for the same hash.
        var push = !(act && !act.isActive) && r !== current().full;
        idle(function () {
          if (!push || depth >= MAX_DEPTH) {
            write("replaceState", r);
            return emit("redirectTo");
          }
          depth += 1;
          write("pushState", r);
          emit("navigateTo");
        });
      },
      redirectTo: function (route) {
        var r = normalize(route);
        idle(function () {
          write("replaceState", r);
          emit("redirectTo");
        });
      },
      switchTab: function (route) {
        var r = normalize(route);
        idle(function () { toBottom(r, "switchTab"); });
      },
      reLaunch: function (route) {
        var r = normalize(route || entry());
        idle(function () { toBottom(r, "reLaunch"); });
      },
      navigateBack: function (n) {
        if (!busy && depth <= 1) return false;
        idle(function () {
          var k = Math.min(Math.max(1, n | 0), depth - 1);
          if (k > 0) go(-k);
        });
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
        var g = CAPSULE[/Android|iP(hone|ad|od)|Mobile/.test(ua()) ? "mobile" : "desktop"];
        var el = doc.documentElement || {};
        var rtl = (el.dir || "").toLowerCase() === "rtl" || /^ar\b/i.test(el.lang || "");
        var left = rtl ? g[1] : (win.innerWidth || 0) - g[1] - g[2];
        return { top: g[0], left: left, width: g[2], height: g[3], right: left + g[2], bottom: g[0] + g[3] };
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
