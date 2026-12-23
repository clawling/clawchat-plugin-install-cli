# Development

How to set up the workspace, run tests, and iterate locally.

## Prerequisites

- Node.js 18 or newer (`package.json:engines`).
- `pnpm` 9 — declared via `packageManager` in the root `package.json`. The
  easiest way to get it is `corepack enable && corepack prepare pnpm@9.0.0 --activate`.
- For end-to-end test of the bootstrap script: a POSIX shell.
- For exercising the real install flow: a local `openclaw` or `hermes` CLI.

## First-time setup

```bash
pnpm install
```

This installs dependencies for both workspace packages and links
`packages/core` into `packages/cli` via the workspace protocol.

## Common commands

Run these from the repo root unless noted.

| Command | What it does |
|---------|--------------|
| `pnpm build` | `pnpm -r build` — `tsdown` produces `dist/index.cjs` and `dist/index.d.cts` for each package |
| `pnpm typecheck` | `pnpm -r typecheck` — `tsc --noEmit` with the shared strict settings in `tsconfig.base.json` |
| `pnpm test` | `pnpm -r test` — Vitest in each package, then the atomic-write gate, then `node --test` for sync-skills, build-livewares-manifest, the mini app example page scripts (`miniapp-example`), skill-frontmatter, release-guard and check-atomic-writes, then `python3 -B -m unittest discover -s scripts/miniapp_template_tests` for the mini app template builder and server (requires Python >= 3.9, standard library only) |
| `pnpm clean` | Remove `dist/` from each package |
| `pnpm skills:manifest` | `node scripts/build-skills-manifest.mjs` — regenerate `skills/manifest.json` from the `SKILL.md` tree after editing a skill |
| `pnpm skills:check` | `node scripts/build-skills-manifest.mjs --check` — manual pre-release check that fails when the committed manifest is stale |
| `pnpm skills:sync` | `node scripts/sync-skills.mjs` — copy the skills tree + manifest into the sibling plugin repos (`--hermes` / `--openclaw` override the default sibling paths) |
| `pnpm livewares:manifest` | `node scripts/build-livewares-manifest.mjs` — regenerate `livewares/manifest.json` after editing the Liveware Sample app or the mini app template |
| `pnpm livewares:check` | `node scripts/build-livewares-manifest.mjs --check` — manual pre-release check that fails when that manifest is stale |
| `pnpm test:scripts` | `node --test scripts/sync-skills.test.mjs` — only the sync script's tests; the other script suites require `pnpm test` |
| `pnpm release:dry` | `pnpm --filter @clawling/clawchat-plugin-install-cli release:dry` — typecheck + test + build + `npm pack --dry-run` |
| `pnpm release:promote <X.Y.Z>` | Verify the annotated, pushed `cli-vX.Y.Z` tag is on remote `main`, then promote that final version to npm `latest`; `--dry-run` only prints the npm command |

The `skills:*` and `livewares:*` scripts maintain the two runtime hosting
subsystems — the `skills/` markdown tree and the `livewares/` tree (Liveware
Sample app and mini app template) — that this repo serves to the two agent adapters. Both manifests are generated:
never hand-edit `skills/manifest.json` or `livewares/manifest.json`. See the
"Skills hosting subsystem" and "Livewares hosting subsystem" sections of
[`architecture.md`](architecture.md) and [`../skills/README.md`](../skills/README.md)
for the full workflow.

Run `pnpm skills:check` and `pnpm livewares:check` manually before releasing
changes to these trees. Neither check runs as part of `pnpm test`.

Filter examples for working on a single package:

```bash
pnpm --filter @clawling/clawchat-plugin-install-cli test
pnpm --filter @clawling/clawchat-plugin-install-core typecheck
```

## State files (G11 gate)

Use `writeFileAtomicSync(resolveWriteTarget(file), text)` from `packages/core/src/fs/atomic-write.ts` for runtime state/config writes.
The destination directory must already exist; the helper preserves mode and symlinks as [documented](architecture.md#files-this-flow-writes).
`node scripts/check-atomic-writes.mjs` scans source writes; `pnpm test` runs this gate too.
Standalone single-file apps keep inline helpers and register their internal operations.
For exempt logs or development outputs, add `file`, a specific line `match`, exact `count`, and concrete `reason` to `scripts/atomic-write-allowlist.json`.
Every matching line needs exactly one entry; stale counts and entries fail the gate.
Verify gate changes with `node --test scripts/check-atomic-writes.test.mjs`.

## How the CLI bundles `core`

`packages/cli/tsdown.config.ts` aliases `@clawling/clawchat-plugin-install-core` to
`../core/src/index.ts` and lists it under `deps.alwaysBundle`. This means:

- During development, the CLI imports `core` source directly (no `core` build
  is required for tests or typecheck).
- During build, `core` is inlined into the CLI bundle — the published tarball
  has no runtime dependency on `core`.

The matching Vitest alias lives in `packages/cli/vitest.config.ts`.

## Testing changes against a local plugin build

The CLI shells out to `openclaw plugins …` or `hermes plugins …` with the
package spec from `packages/core/src/config.ts`:

- `OPENCLAW_PLUGIN_SPEC = "@clawling/clawchat-plugin-openclaw"`
- `OPENCLAW_NPM_SOURCE_PREFIX = "npm:"` selects npm for `plugins install`,
  including forced updates. OpenClaw 2026.11.5+ only checks ClawHub for
  unprefixed install specs. `plugins update` uses the unprefixed spec to find
  the tracked install.
- `HERMES_PLUGIN_SPEC   = "clawling/clawchat-plugin-hermes-agent"`
- `HERMES_PLUGIN_NAME   = "clawchat"` (the installed-plugin identifier)

To iterate against an unreleased sibling plugin:

1. Build or stage the sibling plugin so the host plugin manager can install
   it from a local source (for OpenClaw, this is typically a packed tarball
   or `file:` ref; for Hermes, a local clone path or fork).
2. To try a different remote package, temporarily patch
   `packages/core/src/config.ts`. For a local OpenClaw source, temporarily pass
   the local spec in place of the prefixed argument in `openClawInstallArgs`.
   The CLI has no environment variable override for package specs.
3. Build this CLI with `pnpm --filter @clawling/clawchat-plugin-install-cli build`.
4. Invoke it with `node packages/cli/dist/index.cjs install --target <target>`.

The repository contains end-to-end coverage for the bootstrap script in
`packages/cli/tests/install-script.test.ts`. The tests stand up a temporary
`PATH` with mock `openclaw`, `hermes`, and `npx` executables, so they do not
need a real host CLI.

## Environment variables observed at runtime

- `HERMES_HOME` — the Hermes root. `resolveHermesHomeRoot`
  (`packages/core/src/hermes-home.ts`) uses it when set, and otherwise falls back
  to the **platform-native** default: `~/.hermes` on POSIX,
  `%LOCALAPPDATA%\hermes` on Windows (`<home>\AppData\Local\hermes` when
  `LOCALAPPDATA` is unset). Both the Hermes base-URL writer
  (`baseurl/write-hermes.ts`) and the auth reader (`auth/hermes.ts`) resolve
  their `.env` path this way; the auth reader probes `$HERMES_HOME/.env` first
  and then the platform default.
- `LOCALAPPDATA` / `USERPROFILE` / `HOME` — consumed by that same platform
  resolution. `installers/openclaw.ts` additionally reads `HOME` (falling back to
  `USERPROFILE`) to decide whether a configured
  `/home/node/.openclaw/workspace` is a stale container leftover.
- `HTTPS_PROXY` / `https_proxy` / `HTTP_PROXY` / `http_proxy` / `ALL_PROXY` /
  `all_proxy` — when any is set, the Hermes flow fetches `plugin.yaml` with
  `curl` instead of Node's `fetch`, which does not honour these on Node 18–23
  (`isProxyConfigured` in `packages/core/src/installers/hermes.ts`).
- `CLAWCHAT_TOKEN`, `CLAWCHAT_REFRESH_TOKEN`, `CLAWCHAT_BASE_URL`,
  `CLAWCHAT_USER_ID` — read out of the Hermes `.env` file by the auth helper (these
  are file keys, not process env vars that the CLI itself reads).
- The installers also *set* one variable on a child process:
  `GIT_TERMINAL_PROMPT=0` for the CLI-owned `git clone` in the Hermes ref flow, so
  git can never block on a credential prompt.

Every path above takes an injectable override (`homeDir`, `env`, `platform`) so
both layouts are testable without touching the real environment.

## PR review status (`codex-review`)

A pull request head gets a `codex-review` commit status from
`.github/workflows/codex-review-status.yml` (logic and tests in
`.github/scripts/`; run `python3 -m unittest discover -s .github/scripts -v`
from the repository root):

- **success**: GitHub Codex completed on that head with no unresolved blocking
  threads;
- **failure**: completed with unresolved P0/P1, P4-P9 or unreadable badges;
- **pending**: waiting, running, reviewing an old head, or summary/thread data
  incomplete;
- **error**: read failure, head moved during reading, or status write failure.

It runs only for pull request comments that mention `@codex` or come from the
Codex bot (`chatgpt-codex-connector[bot]`, which edits its summary comment
when a review starts and ends), and on `workflow_dispatch`; a push alone does
not run it, to save Actions minutes. A new head therefore carries no
`codex-review` status until the next such comment (unless that exact SHA
already got one on another pull request), so the ruleset keeps the pull
request unmergeable until Codex has reviewed that head — after pushing,
comment `@codex review` as usual.

The workflow and script always run from `main` and never check out pull
request code, so a change to either takes effect only after it is merged. The
root package is private and `.github/` is not part of any published package.
Whether `main` requires the status is set in the repository ruleset
(`main: PR only`). GitHub has no trigger for resolving a review thread: after
resolving, comment on the pull request (for example `@codex review`) or run
the workflow by hand with the PR number to recompute.

## Style

- TypeScript ESM, strict mode (`tsconfig.base.json`); no separate linter.
  Match the surrounding file's quoting, trailing-comma, and indentation
  style.
- Tests use Vitest with descriptive `describe`/`it` names that read like
  English sentences (`"updates and enables during update even when installed
  plugin is current"`).
- Conventional Commits with a package scope, for example
  `fix(core): align Hermes update command semantics`.
