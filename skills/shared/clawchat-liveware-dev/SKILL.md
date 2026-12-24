---
name: clawchat-liveware-dev
version: 1.2.1
description: Use when building or modifying an app intended to run behind ClawChat Liveware. Covers distinctive web-mode apps with native HTML, CSS, JavaScript, a lightweight Python backend, content-hashed static assets, and HTTP cache headers, plus package-mode ClawChat mini apps built as a deterministic zip package with manifest v2 for ClawChat's built-in runtime. Use clawchat-liveware separately for app creation, binding, access policy, inspection, and removal.
---

# ClawChat Liveware Development

Build a small, self-contained web service that runs in a constrained agent environment and
is ready to expose through Liveware. Favor source code the agent can run directly over a
toolchain it must install or compile.

## Hard constraints

- Build the frontend with semantic HTML, CSS, and browser-native JavaScript. For a new app,
  create no `package.json`, `node_modules`, JSX, TSX, TypeScript compiler, bundler, or npm
  build step. Use Web APIs and ES modules only when plain JavaScript needs modularity.
- Prefer a Python 3 backend. Start with the standard library; add a small Python framework
  only when the requested behavior clearly needs it and the dependency is already available
  or can be installed without introducing a frontend toolchain.
- Listen on `127.0.0.1`, not a public interface. Liveware owns public exposure.
- Give every externally served JavaScript, CSS, image, font, and other static asset a
  content hash in its filename. A query string alone is not a content fingerprint.
- Fingerprinted assets are long-lived and immutable. HTML and API responses are always
  revalidated or non-cacheable so clients discover new asset filenames and fresh data.
- Do not end a URL in a static-file suffix (`.json`, `.html`, `.js`, `.css`, `.svg`, and so
  on) if its content can change or only signed-in viewers may see it. The public edge caches
  by suffix and may ignore `Cache-Control: no-store`, so viewers can keep getting an old
  copy, and someone who is not signed in can be served the cached one. Use a suffixless path
  (for example `/api/notes` instead of `/notes.json`, and `/` instead of `/index.html`),
  still send `Cache-Control: no-store`, and reserve static suffixes for public,
  content-hashed assets (except fixed protocol paths like `/.well-known/clawchat-miniapp.json`,
  which carry no private content).
- Keep creation and publishing separate. Finish and verify the local service here, then use
  the `clawchat-liveware` skill for Liveware app creation, binding, permissions, and removal.

## Workflow

1. **Ground the brief.** Identify one concrete subject, its audience, and the page's single
   primary job. If the user left one of these open, choose it from available context and state
   the assumption. Inventory the required pages, API operations, persisted data, and viewer
   identity needs. This step is complete when every screen and endpoint serves that primary
   job.

2. **Choose a visual direction before coding.** Produce a compact internal design plan:

   - four to six named color tokens with exact values;
   - deliberate display, body, and utility type roles using system fonts or bundled,
     fingerprinted font files;
   - a responsive layout concept, sketched as a small ASCII wireframe when layout is not
     obvious;
   - one memorable signature element grounded in the app's subject.

   Spend visual boldness on that signature element and keep the rest disciplined. Revise any
   choice that could be pasted unchanged into an unrelated product. Structural labels,
   numbering, motion, and decoration must communicate something real. Write controls from the
   user's perspective with stable, active labels: an action called “Save” produces a “Saved”
   result. Empty and error states say what happened and what the user can do next.

3. **Design the no-build file layout.** Prefer this shape unless the existing app has an
   equally simple convention:

   ```text
   app/
     server.py
     tools/fingerprint_assets.py
     web/index.template.html
     web/assets-src/app.css
     web/assets-src/app.js
     web/public/index.html             # generated entry document
     web/public/assets/                 # generated fingerprinted files
     web/public/asset-manifest.json     # generated source-to-output mapping
   ```

   Keep authored and generated files separate. Prefer one CSS file and one JavaScript file per
   page so hashing stays transparent. If multiple native modules are necessary, fingerprint
   leaf modules first, rewrite their import specifiers, and then fingerprint importers.

   This `web/assets-src/` + `web/public/` layout applies to **web-mode** Liveware apps. For a
   **package-mode mini app**, use the mini app template's `miniapp/` + `tools/build_miniapp.py`
   + `dist/` layout described below instead.

4. **Implement the Python service.** Use explicit routes for HTML, assets, health, and APIs.
   Resolve filesystem paths against the static root and reject traversal. Set correct content
   types, UTF-8 encode text, constrain request body sizes, validate JSON shapes, escape
   untrusted values rendered into HTML, and return structured JSON errors. State-changing
   operations accept only their intended HTTP methods.

   For viewer-aware behavior, read `X-User-Id` or `X-Clawchat-User-Id` on the server. Treat the
   value as identity only for traffic arriving through the Liveware tunnel; never copy it from
   browser input or expose privileged operations on a client-asserted id.

5. **Implement the native frontend.** Use DOM APIs, `fetch`, events, forms, CSS custom
   properties, and progressive enhancement. Keep state and rendering small and explicit.
   Handle loading, empty, success, and failure states. Use semantic controls, visible keyboard
   focus, sufficient contrast, usable touch targets, mobile layouts, and
   `prefers-reduced-motion`. Avoid remote CDN scripts; vendor a truly necessary dependency as
   a fingerprinted static file and record why it is needed.

6. **Fingerprint every static asset.** The Python preparation script must:

   - hash the final served bytes with SHA-256 and place at least 12 hexadecimal characters in
     the filename, for example `app.8c7f2a91d4e6.js`;
   - preserve the extension so MIME detection remains correct;
   - write a deterministic `asset-manifest.json` mapping logical names to hashed paths;
   - rewrite CSS `url(...)`, HTML references, and JavaScript module imports to the hashed
     dependency names before hashing their parent files;
   - generate `index.html` from exact placeholders in `index.template.html`;
   - leave an existing hashed filename immutable: the same path must always serve the same
     bytes;
   - run before the server accepts requests, using Python only. It is asset preparation, not a
     frontend compilation step.

   Keep the public entry URL stable. Do not hash `index.html`; it must fetch or revalidate on
   every visit so it can point at the latest asset hashes. Retain previous hashed assets long
   enough for in-flight or previously loaded HTML to finish using them.

7. **Apply cache policy by response class.** Set headers on successes and errors, including
   `HEAD` and `OPTIONS` responses where supported:

   | Response | Required `Cache-Control` |
   | --- | --- |
   | Fingerprinted assets | `public, max-age=31536000, immutable` |
   | `index.html` and other HTML entry documents | `no-cache, max-age=0, must-revalidate` |
   | `asset-manifest.json` | `no-cache, max-age=0, must-revalidate` |
   | Every `/api/` response | `no-store, no-cache, max-age=0, must-revalidate` |
   | Health and dynamic status responses | `no-store` |

   API responses also send `Pragma: no-cache` and `Expires: 0` for older intermediaries. A
   framework's default behavior does not count as verification; add middleware or a shared
   response helper so every API path, including validation and server errors, gets the policy.
   These headers do not replace the suffixless-URL rule: the public edge caches by
   static-file suffix and may ignore `Cache-Control: no-store`. Serve HTML entry documents
   from suffixless routes such as `/` rather than `/index.html`. Updating the public asset
   mapping in `asset-manifest.json` at build time is expected; never put data that changes at
   runtime or private content in it.

8. **Verify behavior and presentation.** At minimum:

   - run `python3 -m compileall` and the backend's focused tests;
   - start the service on loopback and require the health endpoint to succeed;
   - request HTML, every referenced asset, representative API successes, and API errors;
   - assert all served asset URLs contain the hash of their exact bytes;
   - change one source asset, prepare again, and assert its public filename changes while the
     generated HTML references the new name;
   - inspect headers and require immutable caching only on fingerprinted assets and no-store
     behavior on every API response;
   - verify that no dynamic or sign-in-protected endpoint URL ends in a static-file suffix
     (`.json`, `.html`, `.js`, `.css`, `.svg`, etc.);
   - test narrow mobile and desktop layouts, keyboard navigation, reduced motion, and empty and
     error states; use screenshots for visual critique when browser tooling is available;
   - confirm the project starts with Python alone and no npm or frontend compilation command.

The app is ready only when the cache-bust test, header checks, local service smoke test, and
visual/accessibility review all pass. Report the local URL, start command, persisted-data path,
and verification results before handing publishing to `clawchat-liveware`.

## Make it a mini app (optional)

Choose package mode when the user asks for a mini app, or when a new app naturally has multiple
pages and a native tab bar. Package mode ships a deterministic zip code bundle plus a manifest v2
JSON that the ClawChat client downloads, verifies by `sha256`, caches locally, and runs in its
built-in runtime. Packages run in ClawChat 1.0.49 or later on Android and iOS and 1.0.50 or later on
macOS 14+, and only for accounts that already have mini apps (gradual rollout). Windows, macOS 13
and earlier, older versions, and other accounts open the root URL and see `fallback.html`, so keep
that page working in every app.

1. **Get the template.** Download every file listed under `livewares.openclaw.miniapp-template`
   in `livewares/manifest.json` (`hermes` lists the same files) from the same `skills-vX.Y.Z`
   tag as these skills, at
   `https://raw.githubusercontent.com/clawling/clawchat-plugin-install-cli/<tag>/livewares/<path>`.
   Verify each file's `sha256` against the manifest and stop on any mismatch. Copy
   `miniapp-template/example/` as your starting project, and use `miniapp-template/README.md` as
   the full syntax, limits, and API quick reference (full guide:
   https://agent-connection.clawling.com/use/liveware-miniapp.md).

2. **Author the package (`miniapp/`).**
   - Declare `pages`, optional `entry`, `routes` (`#/path/:param` -> `page`), `window`, and
     `tabBar` (2–5 tabs with `assets/...` icons) in `miniapp/app.json`; put per-page window
     overrides in `miniapp/pages/<name>.json`. The ClawChat client draws the native navigation
     bar and tab bar for you.
   - Write each page with WXML-like `.tpl` templates (`{{expr}}`, `if`/`elif`/`else`, `for`,
     `bindtap`, `data-*`) and `App()` / `Page()` logic in `.js` (`this.setData`, `require`,
     `getApp`, `getCurrentPages`).
   - Page scripts run inside a sandboxed Worker with **no DOM** and **no `fetch`, `XHR`, or
     `WebSocket`**. Send all API calls through `cc.request` and navigate only with
     `cc.navigateTo`, `cc.redirectTo`, `cc.navigateBack`, `cc.reLaunch`, and `cc.switchTab`.
   - Common `cc.*` APIs: `cc.request`, `cc.navigateTo` / `switchTab` / `navigateBack`,
     `cc.setNavigationBarTitle`, `cc.storage.get/set/remove`, `cc.showToast`, `cc.showModal`,
     `cc.showActionSheet`, `cc.share`, `cc.openChat`, `cc.close`, `cc.setClipboardData`,
     `cc.getSystemInfo`, and `cc.getViewer`.
   - Avoid the six most common mistakes:
     - `cc.request` sends payloads in `body` (not `data`), accepts optional `query`, does not
       accept custom `header`, and resolves `{ status, data }`.
     - `cc.share({ path, title })` requires `path` starting with `/` (**no `#`**) that is `/`
       or matches `app.json` `routes`; `title` does not appear in the sent chat message.
     - `cc.openChat({ draft })` only prefills a chat with the registering `owner_agent_id`
       after user confirmation — it never auto-sends.
     - `cc.storage` is isolated per account x host (1 MiB total) and fails closed when signed
       out.
     - Every path inside `miniapp/` must use printable ASCII only (`0x20–0x7E`) and be
       case-insensitively unique.
     - Keys in `name_i18n`, `changelog_i18n`, and `text_i18n` use hyphens (`zh-Hant`, not
       `zh_Hant`); the client never matches an underscore.

3. **Build and serve locally.** Validate first, then build `dist/`, and run the bundled Python
   HTTP server (do **not** use static hosting for mini apps; serve `dist/`, `fallback.html`,
   and `/api/*` through `server.py`):

   ```bash
   python3 tools/build_miniapp.py --check
   python3 tools/build_miniapp.py
   python3 server.py --host 127.0.0.1 --port 8787
   ```

4. **Publish with `clawchat-liveware`.** Bind the tunnel to `http://127.0.0.1:8787` and
   register the public URL with `?cc=mp` appended, for example `https://<app host>/?cc=mp`.

   In `miniapp.meta.json`, keep `runtime` at `1` (the current runtime; a higher value makes
   current clients fall back to the web page), and either omit `owner_agent_id` or set it to
   this agent's own id — any other value makes `cc.openChat` fail with `forbidden`.

5. **Release and roll back.** For each update, raise `version` in `miniapp.meta.json` (strictly
   greater in Semver 2.0 than every prior release, including rolled-back ones), update
   `changelog`, and re-run `python3 tools/build_miniapp.py`. The builder writes a new
   content-hashed package and updates `dist/clawchat-miniapp.json` atomically; `server.py`
   serves it without restarting. Tell the user in chat what changed. To revert to the previous
   live release, run `python3 tools/build_miniapp.py --rollback`.

6. **Keep the mini app cache-header contract.**

   | Path | Required `Cache-Control` (and extra headers) |
   | --- | --- |
   | `/.well-known/clawchat-miniapp.json`, `/clawchat-miniapp.json` | `no-store, private` (ignore `?cb=...` query) |
   | `/miniapp/pkg/<sha256>`, `/miniapp/icon-<12hex>` | `private, max-age=31536000, immutable` |
   | `/`, `/index.html` (fallback page) | `no-store` |
   | `/api/*` | `no-store, private`, `Pragma: no-cache`, `Expires: 0` |

   `/.well-known/clawchat-miniapp.json` is a fixed protocol path and an explicit exception
   to the no-suffix rule: the ClawChat client requests it with `?cb=`, and it must never
   contain private or user-specific content. Serve the fallback page from `/` (not
   `/index.html`) for viewer links, and keep dynamic or private endpoints on suffixless
   `/api/*` paths.

7. **Security, compatibility, and offline behaviour.** Never put secrets or user data inside
   the package zip or the manifest: an edge cache may keep those immutable bytes and serve
   them without checking who asks. Per-user data belongs behind `/api/*` only. Keep `/api/*` backward
   compatible with the previous package while clients upgrade. Offline, the ClawChat client
   still opens the locally cached package and `cc.storage`, while `cc.request` fails with
   `offline` or `timeout` — show a retryable error state and keep unsent drafts in `cc.storage`.
   See `miniapp-template/README.md` for the full schema, component, style, and error-code tables.

## Implementation cautions

- Calculate hashes from final output bytes, after dependency URLs are rewritten. Hashing source
  bytes and then changing them produces a lying filename.
- Avoid putting user-specific or secret data in static files: immutable public caches may retain
  those bytes for a year.
- Do not let an API path fall through to the static-file handler; a mistaken immutable header on
  dynamic JSON can leak stale or user-specific data.
- Keep generated assets deterministic. Timestamps, random ids, absolute paths, and host-specific
  line endings create needless new hashes.
- A service restart may regenerate identical filenames for identical bytes. That is correct and
  preserves cache efficiency.
