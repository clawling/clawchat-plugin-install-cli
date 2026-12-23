# ClawChat Mini App Template

Starter template and quick reference for building a ClawChat mini app in **package mode**
(manifest v2).

A ClawChat mini app ships as a deterministic zip code package (`app.json`, `pages/*`, `lib/*`,
`assets/*`) plus a small JSON manifest (`manifest_version: 2`). The ClawChat client fetches the
manifest, downloads the zip once, verifies its `sha256`, caches the bundle locally, and runs your
pages inside its built-in runtime. Your server only serves the manifest, the immutable package and
icon blobs, a fallback page for clients that cannot run packages, and your `/api/*` backend.

**Which clients run packages:** ClawChat 1.0.49 or later on Android and iOS, and 1.0.50 or later on
macOS 14+. The feature is rolling out gradually, so it also depends on the viewer's account.
Windows, macOS 13 and earlier, older versions, and accounts without mini apps open your root page
(`/`) as a normal web Liveware, so always keep `fallback.html` (or a real web version) working.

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
| `example/web/fallback.html` | Self-contained 6-language fallback page shown by clients that cannot run packages. |
| `example/.gitignore` | Ignores generated `dist/`, runtime `data/`, and `__pycache__/`. |

`example/miniapp.meta.json` omits `owner_agent_id` by default. Add `"owner_agent_id": "<your agent id>"`
only if you want the manifest to declare the owning agent (must match the registering agent when
`cc.openChat` is called, or the client rejects with `forbidden`).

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
        "text_i18n": { "zh": "笔记", "zh-Hant": "筆記", "en": "Notes", "ja": "メモ", "ko": "노트", "es": "Notas" },
        "icon": "assets/tab-notes.png",
        "selectedIcon": "assets/tab-notes-on.png"
      }
    ]
  }
}
```

Unknown keys in `app.json` are ignored for forward compatibility. Any violation of the rules below
fails package installation in the ClawChat client (and fails `build_miniapp.py`).

| Field | Req | Type and constraints |
| --- | --- | --- |
| `pages` | Yes | Non-empty `string[]`. Every `<p>` must have both `pages/<p>.js` and `pages/<p>.tpl` in the package (`pages/<p>.css` and `pages/<p>.json` are optional). `build_miniapp.py` also enforces unique names matching `^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$`. |
| `entry` | No | Initial page name; must be listed in `pages`. Defaults to `pages[0]`. |
| `routes` | No | `Array<{ match, page }>`, max **50** entries. `match` must start with `#/`, length <= 200 chars, no `?`, no whitespace, no empty segments (`#/` itself is rejected); parameter segments must match `^:[A-Za-z_][A-Za-z0-9_]*$` with no duplicate param names within the same route; `page` must be in `pages`. Matched in declaration order (first match wins); captured `:param` values override same-name query params. |
| `window` | No | Object with optional `navigationBarTitleText` (`string`), `navigationBarBackgroundColor` (`#RRGGBB`), `backgroundColor` (`#RRGGBB`), `navigationBarTextStyle` (`"black"` \| `"white"`), `navigationStyle` (`"default"` \| `"custom"`), and `dark` (same keys, no nested `dark`). |
| `pages/<name>.json` | No | Optional per-page override file with the exact same schema as `window` (including non-nested `dark`). Invalid JSON or invalid fields in any `pages/*.json` fail the whole package. Runtime merge order: `app.window` -> `page.json` -> (in dark mode) `app.window.dark` -> `page.json.dark`. |
| `tabBar` | No | Object with optional `color`, `selectedColor`, `backgroundColor` (`#RRGGBB`), optional `dark` (those three colors only, no nested `dark`), and required `list` of **2 to 5** items. |
| `tabBar.list[]` | Yes (with `tabBar`) | `page` (unique, must be in `pages`), `text` (non-blank string, <= 16 UTF-16 code units), optional `text_i18n` (map of language tag, hyphenated like `zh-Hant`, -> non-blank string <= 16 UTF-16 units), optional `icon` and `selectedIcon` (package paths under `assets/`, no `\`, `.`, `..`, or empty segments, file must exist in package; 81x81 PNG recommended). |

### Builder error vs client truncation

`build_miniapp.py` is intentionally strict so silent truncation never reaches users:

- **Length limits (`manifest.name` > 64, `manifest.changelog` > 300, their `*_i18n` values, and `tabBar.list[].text` / `text_i18n` > 16 UTF-16 units):** the ClawChat client truncates overlong values, whereas `build_miniapp.py` fails the build with an error.
- **Language keys in every `*_i18n` map:** use hyphens (`zh-Hant`). The client never matches `zh_Hant`
  and shows another language instead; `build_miniapp.py` fails the build on an underscore.
- **Page names and semver pre-release numbers:** `build_miniapp.py` rejects duplicate or non-`[A-Za-z0-9_/-]` `pages` entries and caps numeric semver pre-release identifiers at 9 digits; the client requires non-empty `pages` with matching `.js`/`.tpl` files and caps major/minor/patch at 9 digits.

## Templates, styles, and runtime model

### Template syntax (`.tpl`)

- **Interpolation (`{{expr}}`):** supports property/index paths (`a.b[0]`), literals, `!`, `&&`, `||`, `?:`, comparisons, `+ - * / %`, `.length`, and array literals. **No function calls.** Access to `__proto__`, `constructor`, and `prototype` is blocked.
- **Control flow:**
  - `if="{{...}}"` / `elif="{{...}}"` / `else` on adjacent sibling elements.
  - `for="{{list}}"` (or `for="list"` — accepts arrays, positive integers <= 10000, or objects), with `for-item` (default `item`), `for-index` (default `index`), and `key` (property name or `*this`). On the same element, `for` evaluates before `if`.
  - `<block>` groups elements without adding a wrapper node.
  - `<include src="..."/>` expands another template at compile time (max nesting depth 8).
- **Events and attributes:**
  - Binding syntax: `^(bind|catch|capture-bind|capture-catch):?(.+)$` (colon optional, e.g. `bindtap`, `catch:tap`). `capture-bind` / `capture-catch` are accepted but run in the bubbling phase, exactly like `bind` / `catch`.
  - Supported events: `tap`, `longpress` / `longtap` (500 ms), `input`, `change`, `confirm` (Enter), `focus`, `blur`, `scroll`, `swipe`, `outsidetap`.
  - Event object passed to handlers: `{ type, timeStamp, detail, dataset, currentTarget, target }`.
  - `data-*` attributes are camelCased onto `e.dataset` (for example `data-note-id` -> `e.dataset.noteId`). Input value arrives on `e.detail.value`.
  - Also supported: `hover-class`, `play`, `toggle-play`, `swipe-play-left`, `swipe-play-right`.
- **Allowed components and tags:**
  - Mini app components: `view`, `text`, `image`, `button`, `input` (`type` restricted to `text`, `number`, `search`, `tel`, `email`, `password`, `range`, `url`, `digit` — no `file`), `textarea`, `switch`, `scroll-view`, `icon`, `progress`, `audio-progress`, `audio-time`, `lyrics`.
  - Passive HTML structure tags (`div`, `span`, `p`, `h1`–`h6`, `ul`, `li`, `table`, etc.) and inline SVG elements.
  - **Forbidden:** `script`, `iframe`, `a`, `form`, `object`, `embed`, `style`, `link`, `on*` attributes, and external `href`. Unknown tags downgrade to `div`.
  - `<image src="...">`: only package paths under `assets/...` or same-origin `/...` paths.

### Styles (`.css`), `rpx`, safe area, and capsule variables

- **Scoping:** `app.css` is scoped to `.cc-app`; `pages/<name>.css` is scoped to `.cc-p-<name>`. `:root`, `html`, `body`, and `page` are rewritten to that scope root.
- **At-rules:** `@media`, `@supports`, `@container`, `@layer`, `@keyframes`, and `@font-face` are supported. `@import`, `@charset`, and `@namespace` are dropped.
- **`url(...)`:** only `#id`, same-origin `/...`, package `assets/...`, and `data:image/...` or `data:font/...` are allowed; all other URLs are cleared.
- **Responsive units:** `rpx` is supported on a 750-unit design width.
- **Theme:** `data-theme="light"` or `data-theme="dark"` is set on the root elements alongside `@media (prefers-color-scheme: dark)`.
- **Safe area and custom header:**
  - `env(safe-area-inset-*)` maps to `--cc-safe-top|right|bottom|left`. In package mode `--cc-safe-top` is `0px`; `--cc-safe-bottom` is `0px` on tab pages (the native tab bar owns the bottom safe area) and equals the system bottom safe area on non-tab pages.
  - When `"navigationStyle": "custom"`, the shell draws only the top-right capsule; position your header with `--cc-capsule-top`, `--cc-capsule-right`, `--cc-capsule-width`, and `--cc-capsule-height`. `--cc-capsule-top` already includes the top status-bar safe area.

### Worker sandbox and lifecycle

Page and app scripts run in a sandboxed Worker with **no DOM**. These globals are removed or
blocked: `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `importScripts`, `indexedDB`,
`caches`, `Worker`, `SharedWorker`, `WebTransport`, `BroadcastChannel`, `WebAssembly`,
`RTCPeerConnection`, `Request`, `Response`, `Headers`, and `FileReaderSync`. The page CSP also
enforces `connect-src 'none'; frame-src 'none'`. All network traffic must go through `cc.request`.

- `App({ globalData, data, onLaunch(opts), onShow(opts), onHide(), onRouteChange({ route, query, isTab, depth }) })` — when an optional `app.tpl` exists, `this.setData` drives the app-level overlay.
- `Page({ data, onLoad(query), onShow(), onReady(), onHide(), onUnload(), onPageScroll(detail), ...handlers })`.
- `this.setData(patch, cb?)` — supports dot and index paths (e.g. `"items[0].done"`), filters `__proto__` / `constructor` / `prototype`, and invokes `cb` after rendering.
- `require(path)` — CommonJS module loader supporting relative paths, optional `.js` / `.json` / `/index.js`. JSON can be imported only from `lib/` and `i18n/`; elsewhere `require` throws `module not found`.
- `getApp()` and `getCurrentPages()` — access the app instance and current page stack.

## `cc.*` API summary

`cc` is frozen. Every async method returns a Promise. Methods that take an options object also
accept optional `success`, `fail`, and `complete` callbacks in it; `cc.storage.*` and `cc.audio.*`
take positional arguments and are Promise-only.

| API | Signature and return | Error codes | Limits and behaviour |
| --- | --- | --- | --- |
| `cc.request` | `({ path, method?, query?, body? }) -> Promise<{ status, data }>` | `bad_args`, `offline`, `timeout`, `too_large`, `http_<status>` (carries `status`, `data`) | Same host only (`path` starts with single `/`, no `\`, no 3xx redirects); methods `GET`, `POST`, `PUT`, `PATCH`, `DELETE`; 15 s timeout; 4 MB max response; no custom `header` option; `body` is JSON-encoded for non-GET; JSON responses auto-parsed; auth via `Cookie` (never `Authorization`); still works while pooled in background. |
| `cc.navigateTo` | `({ url }) -> Promise<{}>` | `is_tab`, `stack_full`, `no_page`, `cancelled`, `page_failed` | Pushes a non-tab page (e.g. `"note?id=1"`); max stack depth **10**. |
| `cc.redirectTo` | `({ url }) -> Promise<{}>` | `is_tab`, `no_page`, `cancelled`, `page_failed` | Replaces the top page; cannot target a tab page. |
| `cc.navigateBack` | `({ delta? }) -> Promise<{}>` | `at_root` | `delta` defaults to `1`; keeps at least 1 root page. |
| `cc.reLaunch` | `({ url }) -> Promise<{}>` | `no_page`, `cancelled`, `page_failed` | Clears the stack and opens the target (may be a tab page). |
| `cc.switchTab` | `({ url \| page }) -> Promise<{}>` | `not_tab`, `no_page`, `cancelled`, `page_failed` | Switches to a page declared in `tabBar.list`. |
| `cc.pageScrollTo` | `({ scrollTop?, duration? }) -> Promise<{}>` | — | Scrolls the current top page; `duration === 0` is instant, otherwise smooth. |
| `cc.setNavigationBarTitle` | `({ title }) -> Promise<{}>` | `bad_args` | Built into `runtime: 1` (call directly, no feature check needed); `title` must be a string, trimmed and truncated to 64 UTF-16 units. |
| `cc.showToast` | `({ title }) -> Promise<null>` | — | `title` truncated to 60 chars; empty string or non-foreground calls are ignored silently. |
| `cc.showModal` | `({ title?, content?, confirmText?, cancelText?, showCancel? }) -> Promise<{ confirm, cancel }>` | — | `title` <= 60, `content` <= 500, button labels <= 8, `showCancel` defaults to `true`; resolves `{ confirm: false, cancel: true }` when not foreground. |
| `cc.showActionSheet` | `({ itemList }) -> Promise<{ tapIndex }>` | `bad_args`, `cancel` | Non-empty `itemList`, up to 6 items (each <= 30 chars); rejects `cancel` on cancel or when not foreground. |
| `cc.openChat` | `({ draft? }) -> Promise<null>` | `unsupported`, `forbidden`, `cancel`, `failed` | `draft` <= 2000 chars; targets only the registering `owner_agent_id` (missing owner or backgrounded -> `unsupported`; manifest `owner_agent_id` mismatch -> `forbidden`); shows native confirmation; **prefills only, never auto-sends**. |
| `cc.share` | `({ path, title? }) -> Promise<null>` | `bad_args`, `unsupported`, `cancel` | `path` <= 500 chars, trimmed, must match `^/[A-Za-z0-9._~%/-]*$` (starts with `/`, **no `#`**, no `..` / `//` / `.`), and must be `/` or match `app.json` `routes`. Sends bare link `https://<host>/?cc=mp#<path>` (`title` <= 60 is **not** inserted into the chat message; no `desc`). Cancelling does not reject; calling again while a share is still open rejects `cancel`; backgrounded -> `unsupported`. |
| `cc.close` | `() -> Promise<null>` | — | Leaves via the same path as the capsule close button (`appHide`, stays pooled); silent `null` in background. |
| `cc.setClipboardData` | `({ text }) -> Promise<null>` | `unsupported` | `text` <= 20000 chars; backgrounded -> `unsupported`. |
| `cc.getSystemInfo` | `() -> Object` (sync) | — | Returns `{ origin, lang, theme, platform, safeArea: { top, right, bottom, left }, capsule: { top, right, width, height }, runtime }` (no `appVersion` or `version`). `platform` is `"android"`, `"iOS"`, or `"macos"`. |
| `cc.getViewer` | `() -> { userId }` (sync) | — | Returns the signed-in account's `userId`. |
| `cc.storage` | `get(key) -> Promise<any>`, `set(key, val) -> Promise<null>`, `remove(key) -> Promise<null>` | `too_large`, `storage_failed` | Isolated per **account x host**; key truncated to 200 chars; total serialized JSON UTF-8 <= **1 MiB**; fails closed with `storage_failed` when signed out; works while pooled in background. |
| `cc.audio.*` | `setQueue(list, opts?)`, `play()`, `pause()`, `seek(time)`, `stop()`, `getState()`, `on(ev, fn)`, `off(ev, fn)` | `needs_gesture`, `unknown_api` | `cc.audio.play()` always rejects `needs_gesture`; playback must start from a real user gesture: a tap on a `play` / `toggle-play` element or a touch swipe on a `swipe-play-*` element. |

**Common host/session errors (any host API):** `gone` (session was evicted), `not_ready`,
`unknown_api`, `failed`. When pooled in the background or not foreground, `cc.openChat`,
`cc.share`, and `cc.setClipboardData` reject with `unsupported`.

**Navigation errors:** `cancelled` means a later navigation replaced this one before its page was
ready; `page_failed` means the target page threw while loading or rendering.

### On macOS

Every `cc.*` call above works in the macOS window, with these differences:

- `cc.close` closes the window instead of keeping the app pooled, so do not rely on `onHide` to save
  state. `cc.storage` persists across windows.
- A window that is open but not focused still counts as active: dialogs, `cc.openChat`, `cc.share`,
  and `cc.setClipboardData` keep working. Calls after the window closed can reject with
  `host_unavailable`.
- `cc.showModal` and `cc.showActionSheet` are native sheets; an action sheet with all 6 items has no
  Cancel button, so make one of the six a cancel item or list fewer.
- `safeArea` is all zeros, and the swipe attributes (`swipe-play-left`, `swipe-play-right`,
  `bindswipe`) react to touch only. Always offer a tap alternative.

## Package and manifest limits

### Manifest v2 (`/.well-known/clawchat-miniapp.json`, fallback `/clawchat-miniapp.json`)

The ClawChat client fetches the manifest with `?cb=<ms>-<seq>`, caps the body at **64 KB**, does
not follow 3xx redirects, and ignores unknown top-level keys. If any required field is missing or
invalid, the manifest is rejected, cached snapshots/packages are cleared, and the app opens as a
normal web Liveware page (`fallback.html`).

| Field | Req | Type | Constraints |
| --- | --- | --- | --- |
| `manifest_version` | Yes | int | Strict integer `2` (`1`, strings, and floats are rejected). |
| `name` | Yes | string | Non-blank; <= 64 UTF-16 units (builder errors; client truncates). |
| `name_i18n` | No | map | Non-blank lang keys and non-blank values <= 64 UTF-16 units. |
| `icon` | No | string | Same-origin absolute path starting with `/`, not `//`, no scheme/authority, `\`, `.`, or `..` segments. |
| `version` | Yes | string | Semver 2.0 `MAJOR.MINOR.PATCH[-pre][+build]`, <= 64 chars, major/minor/patch <= 9 digits, no leading `v` or leading zeros. |
| `changelog` | No | string | Non-blank; <= 300 UTF-16 units (builder errors; client truncates). |
| `changelog_i18n` | No | map | Non-blank lang keys and non-blank values <= 300 UTF-16 units. |
| `owner_agent_id` | No | string | Non-empty string when present; checked against the registering agent on `cc.openChat`. |
| `runtime` | Yes | int | Strict integer >= 1. Currently **`1`**. If `manifest.runtime` is higher than the client's local runtime, the client opens the app as a normal Liveware page (`fallback.html`) and prompts to update ClawChat once per account x host x runtime. |
| `package` | Yes | string | <= 512 chars, `^(/[A-Za-z0-9._~-]+)+$`, no `.` or `..` segments, **last segment must equal `sha256`**. |
| `sha256` | Yes | string | `^[0-9a-f]{64}$` (64-char lowercase hex of the zip bytes). |
| `size` | Yes | int | Strict integer `1 .. 5,242,880` (5 MiB), exact byte length of the zip. |

### Package zip rules

- **Size and counts:** compressed zip <= **5,242,880 bytes (5 MiB)**; unpacked total <= **20 MiB** (20,971,520 bytes); <= **300** files (<= 1000 central-directory entries).
- **Zip structure:** single disk, no zip64, no leading or trailing junk bytes, Store (0) or Deflate (8) only, no overlapping entry data, no encryption, no symlinks or non-regular files.
- **Paths:** relative `/`-separated paths using **printable ASCII only (`0x20–0x7E`)**; **case-insensitively unique**; no leading `/`, empty segments, `.`, `..`, `\`, `:`, or control characters.
- **Required files:** `app.json`, plus `pages/<p>.js` and `pages/<p>.tpl` for every `<p>` in `app.json.pages`.
- **Allowed extensions and MIME types:**
  - Outside `assets/`: `.js`, `.json`, `.tpl`, `.css`, `.txt` (must be valid UTF-8).
  - Inside `assets/`:

| Extension | MIME type | Extension | MIME type |
| --- | --- | --- | --- |
| `.png` | `image/png` | `.mp3` | `audio/mpeg` |
| `.jpg`, `.jpeg` | `image/jpeg` | `.m4a` | `audio/mp4` |
| `.gif` | `image/gif` | `.woff2` | `font/woff2` |
| `.webp` | `image/webp` | `.woff` | `font/woff` |
| `.svg` | `image/svg+xml` | `.ttf` | `font/ttf` |

Dotfiles and unsupported extensions are warned and excluded by `build_miniapp.py` (if present in a
hand-built zip, the client still path-checks and counts them, then ignores them on unpack).

## Build, serve, and register

Copy `miniapp-template/example` into your app directory, validate, build, and run the server:

```bash
cp -r miniapp-template/example ~/apps/pocket-notes
cd ~/apps/pocket-notes
python3 tools/build_miniapp.py --check
python3 tools/build_miniapp.py
python3 server.py --host 127.0.0.1 --port 8787
```

### Builder flags and packaging guarantees

`python3 tools/build_miniapp.py [--check] [--rollback] [--src DIR] [--meta FILE] [--dist DIR]`

- `--check`: validates and builds the zip in memory; writes nothing.
- `--rollback`: reverts `dist/clawchat-miniapp.json` to the previous live release (mutually exclusive with `--check`).
- `--src DIR`, `--meta FILE`, `--dist DIR`: override default `miniapp/`, `miniapp.meta.json`, and `dist/` paths.
- **Deterministic zip:** entries sorted by UTF-8 path bytes, timestamp `1980-01-01 00:00:00`, fixed mode `0100644`, `ZIP_DEFLATED` level 9, empty extra/comment. `sha256`, `size`, and `package` (`/miniapp/pkg/<sha256>`) are computed directly from the zip bytes.
- **Retention:** keeps the newest **3** live releases' packages and icons, pruning older orphaned blobs.
- **Version monotonicity:** `version` must be strictly greater in Semver 2.0 precedence than **every** prior release in `dist/releases.json`, including rolled-back versions. Rebuilding with identical package bytes and metadata is a no-op (`already current`).

Expose the local HTTP server through the Liveware tunnel (use `tunnel bind`, not static hosting)
and register the public URL with `?cc=mp`:

```bash
liveware tunnel bind <appId> http://127.0.0.1:8787
```

Then register `https://<host>/?cc=mp` as your app URL. The platform proxy injects `X-User-Id` on
`/api/*` requests and may strip `Content-Length` (sending chunked bodies), which `server.py`
handles automatically.

## Releasing a new version

1. Edit files under `miniapp/`, raise `version` in `miniapp.meta.json` (strictly greater in
   Semver 2.0 precedence than every prior release, including rolled-back ones), and update
   `changelog` / `changelog_i18n`.
2. Run `python3 tools/build_miniapp.py`. It holds an exclusive lock on `dist/`, writes
   `dist/pkg/<sha256>` (and optional `dist/icon/<12hex>`), then `dist/releases.json`, then
   `dist/clawchat-miniapp.json` atomically, and retains the newest 3 live releases. Any change to
   the package or metadata requires a new version; an unchanged rebuild is a no-op that also
   repairs a half-written `dist/`.
3. Never edit `dist/` by hand. `server.py` reads `dist/` on every request, so new releases go live
   immediately without restarting.
4. **Keep `/api/*` backward compatible with the previous package:** older cached packages may still
   be running on users' devices until they update.
5. **Never put secrets or user data inside the package zip:** package blobs are cached and served
   as static bundles without per-user customization.

## Rollback

To revert the live manifest to the previous live release (requires at least 2 live releases whose
previous package is still in `dist/pkg/`):

```bash
python3 tools/build_miniapp.py --rollback
```

The rolled-back version stays recorded in `dist/releases.json` so future releases must still bump
past it. Builds and rollbacks hold a file lock on `dist/` (and refuse to write without one). If a
run is interrupted after writing `dist/releases.json` and before writing the manifest, running the
same command again reconciles the manifest first and stops there so a retried rollback never steps
back twice.

## Offline behaviour

Because the zip is cached locally on the device, pages and `cc.storage` continue to open offline
while `cc.request` fails with `offline` or `timeout`. Handle request rejections with a clear error
state and a Retry button, and persist unsent drafts in `cc.storage` as demonstrated in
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

Full guide: https://agent-connection.clawling.com/use/liveware-miniapp.md
