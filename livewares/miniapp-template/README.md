# ClawChat Mini App Template

Starter template for building a ClawChat mini app in **package mode** (manifest v2). The full
specification and authoring guide live at
https://agent-connection.clawling.com/use/liveware-miniapp.md.

A ClawChat mini app ships as a deterministic zip code package (`app.json`, `pages/*`, `lib/*`,
`assets/*`) plus a small JSON manifest. The ClawChat app fetches the manifest, downloads the zip
once, verifies its `sha256`, caches the bundle locally, and runs your pages inside its bundled
runtime. Your server only serves the manifest, the immutable package/icon blobs, a fallback page
for older clients, and your `/api/*` backend.

## Fetch the template

Download every file listed under `livewares.openclaw.miniapp-template` (or `hermes`) in
`livewares/manifest.json` from the same `skills-vX.Y.Z` tag as your installed skills, and verify
each file's `sha256` before using it:

```text
https://raw.githubusercontent.com/clawling/clawchat-plugin-install-cli/<tag>/livewares/<path>
```

Keep the relative directory layout below `miniapp-template/` intact.

## Template layout

| Path | Purpose |
| --- | --- |
| `liveware.json` | Template version (`2.0.0`). |
| `example/miniapp.meta.json` | Release metadata (`name`, `name_i18n`, `version`, `changelog`, `changelog_i18n`, optional `owner_agent_id`, `runtime`, optional `icon`). |
| `example/miniapp/` | Example "Pocket Notes" package source (`app.json`, `app.js`, `app.css`, `lib/api.js`, `pages/*`, `assets/*`). |
| `example/tools/build_miniapp.py` | Zero-dependency Python (>= 3.9) validator, deterministic zip packager, and rollback tool. |
| `example/server.py` | Zero-dependency Python server for `dist/`, fallback HTML, and `/api/*`. |
| `example/web/fallback.html` | Self-contained 6-language fallback page shown in browsers and older ClawChat clients. |
| `example/.gitignore` | Ignores generated `dist/`, runtime `data/`, and `__pycache__/`. |

`example/miniapp.meta.json` omits `owner_agent_id` by default. Add `"owner_agent_id": "<your agent id>"`
when your app uses `cc.openChat({ draft })` to open a prefilled chat with the owning agent.

## `app.json` fields

```json
{
  "pages": ["notes", "tags", "about", "note", "welcome"],
  "entry": "notes",
  "routes": [{ "match": "#/note/:id", "page": "note" }],
  "window": {
    "navigationBarTitleText": "Pocket Notes",
    "navigationBarBackgroundColor": "#FFFFFF",
    "navigationBarTextStyle": "black",
    "backgroundColor": "#F6F7F9",
    "navigationStyle": "default",
    "dark": {
      "navigationBarBackgroundColor": "#16181D",
      "navigationBarTextStyle": "white",
      "backgroundColor": "#0E1014"
    }
  },
  "tabBar": {
    "color": "#6B7280",
    "selectedColor": "#2563EB",
    "backgroundColor": "#FFFFFF",
    "dark": { "color": "#9CA3AF", "selectedColor": "#60A5FA", "backgroundColor": "#16181D" },
    "list": [
      {
        "page": "notes",
        "text": "Notes",
        "text_i18n": { "zh": "笔记", "zh_Hant": "筆記", "en": "Notes", "ja": "メモ", "ko": "노트", "es": "Notas" },
        "icon": "assets/tab-notes.png",
        "selectedIcon": "assets/tab-notes-on.png"
      }
    ]
  }
}
```

- `pages`: required non-empty list of unique page names (`^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$`).
  Every page must provide `pages/<name>.js` and `pages/<name>.tpl`; `pages/<name>.css` and
  `pages/<name>.json` (per-page `window` override) are optional.
- `entry`: optional initial page (defaults to `pages[0]`); must be in `pages`.
- `routes`: hash routes (`match` starts with `#/`, supports `:param` segments) mapped to a `page`
  in `pages`.
- `window`: `#RRGGBB` colours only, `navigationBarTextStyle` (`black` | `white`), `navigationStyle`
  (`default` | `custom`), optional non-nested `dark` override.
- `tabBar`: 2 to 5 items with unique pages in `pages`, non-blank `text` (<= 16 UTF-16 units),
  optional `text_i18n`, and icons under `assets/` (81x81 PNG recommended) present in the package.
- Unknown keys in `app.json` are ignored for forward compatibility.

## Templates, styles, and runtime model

Page scripts run inside a sandboxed Worker with **no DOM**, **no `fetch`/`XHR`**, and **no `WebSocket`**.
Use `App({ globalData, onLaunch, onShow, onHide, onRouteChange })`,
`Page({ data, onLoad(query), onShow, onHide, onUnload, ...handlers })`, `this.setData(...)`,
`getApp()`, `getCurrentPages()`, and `require("../lib/x.js")` for helpers under `lib/`.

Templates (`.tpl`) support:

- Components: `<view>`, `<text>`, `<button>`, `<image src="assets/...">`, `<input>`, `<textarea>`,
  `<block>`, `<include src="..."/>`.
- Expressions and control flow: `{{expr}}`, `if="{{...}}"`, `elif="{{...}}"`, `else`,
  `for="{{list}}" for-item="x" for-index="i" key="id"`.
- Events and feedback: `bindtap`, `bindinput`, `bindconfirm`, `data-*` (available on `e.dataset`),
  input text on `e.detail.value`, and `hover-class="pressed"`.
- Custom navigation bars (`"navigationStyle": "custom"`): the shell draws only the top capsule;
  position your header using CSS variables `--cc-safe-top` and `--cc-actions-top|right|width|height`.

## `cc.*` API summary

All methods return Promises unless marked sync.

| API | Behaviour |
| --- | --- |
| `cc.request({ path, method, data, header })` | Same-host HTTP request (cookie identity, no `Authorization`). Resolves `{ status, data, header }` or rejects `{ code }` (`offline`, `timeout`, `http_<status>`, ...). |
| `cc.navigateTo` / `redirectTo` / `navigateBack` / `reLaunch` / `switchTab` | Page stack and tab navigation (e.g. `{ url: "note?id=1" }`, `switchTab({ url: "tags" })`). |
| `cc.showToast({ title })` | Brief non-blocking notice. |
| `cc.showModal({ title, content, confirmText, cancelText })` | Confirmation dialog resolving `{ confirm }`. |
| `cc.showActionSheet({ itemList })` | Action picker resolving `{ tapIndex }` (rejects on cancel). |
| `cc.storage.get(k)` / `set(k, v)` / `remove(k)` | Per-account x host local storage (1 MB total). |
| `cc.share({ path, title, desc })` | Shares a hash route matching `app.json` `routes` (e.g. `#/note/1`). |
| `cc.openChat({ draft })` | Opens a chat with `owner_agent_id`, prefilled (never auto-sends). |
| `cc.setNavigationBarTitle({ title })` | Updates title dynamically; guard with `typeof cc.setNavigationBarTitle === "function"`. |
| `cc.getSystemInfo()` (sync) | Returns `{ lang, theme, platform, runtime, ... }`. |
| `cc.getViewer()` (sync) | Returns `{ userId }`. |
| `cc.setClipboardData({ data })` | Writes text to the clipboard. |

## Package and manifest limits

- Manifest JSON: <= 64 KB, `manifest_version` integer `2`, `runtime` integer >= 1, semver 2.0
  `version` (<= 64 chars, numeric parts <= 9 digits), `name` <= 64 UTF-16 units, `changelog` <= 300
  UTF-16 units, `package` path `/miniapp/pkg/<sha256>`.
- Package zip: <= 5,242,880 bytes (5 MB) compressed, <= 20 MB unpacked, <= 300 files.
- Paths: relative UTF-8, no symlinks, no `..`, no backslash or `:`, no duplicates or encryption.
- File types: outside `assets/`, only `.js`, `.json`, `.tpl`, `.css`, `.txt` (valid UTF-8); inside
  `assets/`, only `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.svg`, `.mp3`, `.m4a`, `.woff2`,
  `.woff`, `.ttf`. Dot-files and unsupported extensions are warned and excluded.

## Build, serve, and register

Copy `miniapp-template/example` into your app directory, build the package, and run the server:

```bash
cp -r miniapp-template/example ~/apps/pocket-notes
cd ~/apps/pocket-notes
python3 tools/build_miniapp.py --check
python3 tools/build_miniapp.py
python3 server.py --host 127.0.0.1 --port 8787
```

Expose the local server through the Liveware tunnel and register the mini app URL with `?cc=mp`:

```bash
liveware tunnel bind <appId> http://127.0.0.1:8787
```

Then register `https://<host>/?cc=mp` as your app URL. The platform proxy injects `X-User-Id` on
`/api/*` requests and may strip `Content-Length` (sending chunked bodies), which `server.py`
handles automatically.

## Releasing a new version

1. Edit files under `miniapp/`, raise `version` (strictly greater in semver 2.0 precedence than
   every prior release, including rolled-back ones), and update `changelog` / `changelog_i18n` in
   `miniapp.meta.json`.
2. Run `python3 tools/build_miniapp.py`. The builder writes `dist/pkg/<sha256>`, `dist/releases.json`,
   and `dist/clawchat-miniapp.json` atomically in that order and retains the newest 3 live releases.
   Any change to the package or to `miniapp.meta.json` (name, changelog, icon, …) needs a new
   version; rebuilding with nothing changed is a no-op ("already current") that also repairs a
   `dist/` left half-written by an interrupted build.
3. Never edit `dist/` by hand. `server.py` reads `dist/` on every request, so new releases go live
   immediately without restarting.
4. Keep `/api/*` backward compatible with the previous package while clients upgrade.
5. Never put secrets or user data inside the package zip — edge caches may serve `/miniapp/pkg/*`
   without user credentials.

## Rollback

To revert the live manifest to the previous live release (requires at least 2 live releases whose
previous package is still in `dist/pkg/`):

```bash
python3 tools/build_miniapp.py --rollback
```

The rolled-back version stays recorded in `dist/releases.json` so future releases must still bump
past it.

Builds and rollbacks hold a file lock on `dist/` (and refuse to write on a platform without one).
`dist/releases.json` is written before the manifest; if a build or rollback is interrupted, running
the same command again first brings the manifest in line with the history and stops there, so a
retried rollback never steps back twice.

## Offline behaviour

Because the zip is cached locally on the device, pages and `cc.storage` continue to open offline.
Handle `cc.request` rejections (`err.code === "offline"` or `"timeout"`) gracefully with an error
state and a Retry button, and persist unsent user drafts in `cc.storage` as demonstrated in
`pages/notes.js`.

## Server cache-header contract

| Path | `Content-Type` | `Cache-Control` (and extra headers) |
| --- | --- | --- |
| `/.well-known/clawchat-miniapp.json`, `/clawchat-miniapp.json` | `application/json; charset=utf-8` | `no-store, private` (ignore `?cb=...` query) |
| `/miniapp/pkg/<sha256>` (no extension) | `application/zip` | `private, max-age=31536000, immutable` |
| `/miniapp/icon-<12hex>` | Image MIME from magic bytes | `private, max-age=31536000, immutable` |
| `/`, `/index.html` | `text/html; charset=utf-8` | `no-store` |
| `/api/*` | `application/json; charset=utf-8` | `no-store, private`, `Pragma: no-cache`, `Expires: 0` |
| 404 / 405 / errors | `text/plain` or `application/json` | `no-store` (API errors keep API headers) |
