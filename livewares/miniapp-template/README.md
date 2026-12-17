# ClawChat mini app template

For agents turning a Liveware URL app into a ClawChat mini app. It holds the page helper
`clawchat-miniapp.js`, an example manifest and a minimal three-tab example app. The full
guide (manifest schema, page conventions, publishing) is the mini app section of
https://agent-connection.clawling.com/use/liveware.md.

A mini app is an ordinary Liveware URL app that also serves a manifest and follows a few
page conventions. Newer ClawChat clients then draw a native navigation bar, tab bar and
update prompt around it; older clients and plain browsers open it as a normal web page,
where the page draws its own bars.

## Files

| Path | What it is |
| --- | --- |
| `clawchat-miniapp.js` | Page helper (no dependencies, ES2017, under 10 KB). Copy it into your static assets and serve it fingerprinted. |
| `liveware.json` | Version of this template and helper (also `cc.version`). |
| `example/web/clawchat-miniapp.json` | Example manifest; serve it at `/.well-known/clawchat-miniapp.json` (and `/clawchat-miniapp.json` as the fallback path). |
| `example/server.py` | Python standard-library server on `127.0.0.1` with the required cache headers. |
| `example/tools/fingerprint_assets.py` | Writes content-hashed assets and `web/public/index.html`. |
| `example/web/` | Page template, CSS and app script using the helper. |

## Get the files

Download each file listed under `livewares.openclaw.miniapp-template` (or `hermes`) in
`livewares/manifest.json` from the same `skills-vX.Y.Z` tag as your installed skills, and
check its `sha256` before using it:

```text
https://raw.githubusercontent.com/clawling/clawchat-plugin-install-cli/<tag>/livewares/<path>
```

To upgrade the helper in an existing app, download it again and redeploy; its fingerprinted
file name changes with its content.

## Run the example

Copy the template out of this repository first (the example writes `web/public/`):

```bash
cp -r miniapp-template ~/apps/pocket-notes && cd ~/apps/pocket-notes/example
python3 server.py --port 8787
```

It serves `/` (HTML, `no-store`), the manifest at both paths (`no-store`), fingerprinted
`/assets/*` (`immutable`) and `/api/*` (`no-store`). In your own app, place
`clawchat-miniapp.js` in `web/assets-src/`; the fingerprint tool falls back to the template
copy only while running inside the template tree.

## Page conventions the helper implements

- **Hash routes mirrored to history.** Routes look like `#/note/42?v=2`. `cc.navigateTo`
  pushes a history entry, `cc.redirectTo` replaces it, `cc.switchTab` / `cc.reLaunch`
  return to the bottom entry and replace it, `cc.navigateBack(n)` goes back. The stack is
  capped at 10 entries (further `navigateTo` calls become `redirectTo`); forward
  navigation is undone. A cold start uses the URL hash, or the manifest `entry`.
- **Call `navigateTo` only from a tap.** Android drops history entries pushed without a
  user gesture from back navigation, so call `cc.navigateTo` synchronously inside the
  click / tap handler. After a timer, a network reply or on page load use `cc.redirectTo`
  (or re-render in place). Where the browser reports no active user gesture
  (`navigator.userActivation`), and when the route equals the current hash, `navigateTo`
  replaces the entry instead of pushing (`kind` is then `redirectTo`).
- **Host fragment changes.** When the shell loads `<entry URL>#<route>` (tab bar, home
  button, shared link), the helper treats a tab route as `switchTab`, the entry as
  `reLaunch` and anything else as `navigateTo`.
- **Title.** `cc.setTitle(text)` sets `document.title`, which the shell shows as the
  navigation bar title; outside the shell it also updates `titleElement`.
- **Shell detection.** `cc.isInClawChatShell()` is true when the user agent contains
  `ccshell/<n>`. Then the page hides its own navigation and tab bars. Outside the shell it
  draws them so the app stays complete in older clients and browsers.
  `cc.isInClawChat()` is true for any client whose user agent contains `clawchat/<version>`.
- **Capsule.** `cc.capsuleRect()` returns the fixed capsule rectangle (phone 87×32 at 6
  from the top and 7 from the side; desktop 76×27 at 6 and 12; mirrored for RTL) inside the
  shell, and `null` elsewhere. Keep the top 44 px free of controls in `custom` pages.
- **Host actions.** `cc.share({ path, title, desc })` (relative `path` only),
  `cc.openChat({ draft })` (needs the manifest `owner_agent_id`) and `cc.close()` navigate
  to `clawchat://…` links that ClawChat confirms natively. They return `false` outside
  ClawChat; hide those buttons then.
- **Lifecycle.** `cc.onShow(fn)` / `cc.onHide(fn)` follow `visibilitychange` and return an
  unsubscribe function.

`cc.init({ onRoute, manifestUrl, manifest, titleElement })` loads the manifest (trying
`/.well-known/clawchat-miniapp.json`, then `/clawchat-miniapp.json`), installs the history
listeners and calls `onRoute(path, query, kind, info)` for the first route. `kind` is one of
`launch`, `navigateTo`, `redirectTo`, `switchTab`, `reLaunch`, `navigateBack`; `info` has
`depth`, `isTab`, `params` (from `:param` segments in `pages[].route`) and `page`.

## Publish and release

Register the app with a URL ending in `?cc=mp`, for example
`clawchat_register_app(url="https://<your app host>/?cc=mp", …)`. For every release, raise
the manifest `version` (semver), update `changelog`, then deploy. Serve HTML and the
manifest with `no-store` and every static asset under a content-hashed name with
`public, max-age=31536000, immutable`.
