# Architecture

This document describes how `@clawling/clawchat-plugin-install-cli` is organized
and how it installs the two ClawChat plugins. Source paths are repo-relative.

## Workspace topology

The repository is a pnpm-workspaces monorepo. The root `package.json` is
private and only orchestrates the workspace; the published artifact lives in
`packages/cli`.

```
.                                  package: @clawling/clawchat-plugin-install (private)
├── package.json                   workspace root; scripts: build, test, typecheck, clean,
│                                  skills:manifest/check/sync, livewares:manifest/check,
│                                  test:scripts, release:dry
├── pnpm-workspace.yaml            packages: ["packages/*"]
├── tsconfig.base.json             shared strict TS settings
├── packages/
│   ├── cli/                       package: @clawling/clawchat-plugin-install-cli (published)
│   │   ├── package.json           bin: { "clawchat": "dist/index.cjs" }
│   │   ├── tsdown.config.ts       bundles `core` into the CLI via alias
│   │   └── src/{index.ts, cli.ts, io.ts}
│   └── core/                      package: @clawling/clawchat-plugin-install-core (workspace-internal)
│       ├── package.json           no publishConfig; consumed only by `cli`
│       └── src/...
├── skills/                        canonical agent skill markdown + generated manifest
├── livewares/                     canonical Liveware Sample app + generated manifest
└── scripts/                       bootstrap, R2 upload, and manifest/sync helpers
                                   (none of them part of the npm package)
```

Only `packages/cli` is published to npm. `packages/core` is consumed via the
workspace protocol during development and inlined into the CLI bundle at build
time — see the alias in `packages/cli/tsdown.config.ts` and the
`alwaysBundle: ["@clawling/clawchat-plugin-install-core"]` entry. The CLI tarball
therefore ships a single `dist/index.cjs` with no runtime dependency on
`core`. Vitest mirrors the same alias in `packages/cli/vitest.config.ts`.

The published CLI has **zero runtime dependencies**: `packages/cli/package.json`
declares no `dependencies` at all, and its only `devDependency`,
[`cac`](https://www.npmjs.com/package/cac), is bundled into `dist/index.cjs`
along with `core` (both are listed in `deps.alwaysBundle` in
`packages/cli/tsdown.config.ts`). `npx` therefore fetches a single tarball and
resolves nothing else.

## Command surface

The CLI exposes exactly two commands, both defined in
`packages/cli/src/cli.ts`:

| Command | Flags |
|---------|-------|
| `clawchat install` | `--target <openclaw\|hermes>`, `--force`, `--apibaseurl <url>`, `--wsbaseurl <url>`, `--mediabaseurl <url>`, `--activate <code>`, `--profile <name>`, `--install-timeout <seconds>` |
| `clawchat update`  | `--target <openclaw\|hermes>`, `--force`, `--apibaseurl <url>`, `--wsbaseurl <url>`, `--mediabaseurl <url>`, `--profile <name>`, `--install-timeout <seconds>` |

Both commands require `--target`. The allowed values are defined in
`packages/core/src/config.ts` (`TARGETS = ["openclaw", "hermes"]`); any other
value exits non-zero with `--target must be one of: openclaw, hermes`.

Flag semantics:

- `--force` — reinstall/repair even when the installed version is already current.
  For Hermes it never overrides the host's plugin security scan (see
  [Hermes host security scan](#hermes-host-security-scan)).
- `--apibaseurl` / `--wsbaseurl` / `--mediabaseurl` — override the backend
  endpoints written for the plugin. A bare `host:port` is normalized assuming TLS
  (`--wsbaseurl` → `wss://host:port/ws`, the two HTTP ones → `https://host:port`)
  via `normalizeWsUrl` / `normalizeHttpUrl`; pass a full `ws://`/`http://` URL to
  opt out. Both commands accept all three. **The write order differs per target**
  (see the flows below): Hermes writes the `.env` values *before* touching the
  host, OpenClaw writes them *after* the plugin is installed.
- `--activate <code>` — **`install` only, Hermes only.** After a successful
  Hermes install the CLI runs `hermes clawchat activate <code>` once
  (`activateHermesAfterInstall` in `packages/core/src/installers/hermes.ts`,
  bounded by `HERMES_ACTIVATE_TIMEOUT_MS`), so install + activation is a single
  deterministic call. The code is single-use; the result reports `+ activated`.
- `--profile <name>` — **Hermes only.** Prefixes every delegated `hermes` call
  with `-p <name>` (`withHermesProfileArgs`) and points the base-URL write at
  that profile's home, `<HERMES_HOME-or-platform-default>/profiles/<name>`
  (`resolveHermesProfileHome` in
  `packages/core/src/installers/hermes-profile.ts`). Registered on both commands.
  Omit it — or pass `default` — to target the Hermes root itself.
- `--install-timeout <seconds>` — **Hermes only**, both commands. Wall-clock cap
  on the canonical remote `hermes plugins install` step (including `--force`
  reinstalls); other steps keep their own budgets. Resolved by
  `resolveHermesInstallTimeoutMs` in `packages/core/src/installers/hermes.ts`:
  the flag, then `CLAWCHAT_INSTALL_TIMEOUT_SECONDS`, then the default 120 s.
  Integers from 1 to 3600 only; anything else is a `VALIDATION` error, never a
  silent default. On expiry the child is killed (SIGKILL) and the `TIMEOUT`
  error names the limit and how to raise it.
- The optional `host@ref` suffix on `--target` (e.g. `openclaw@dev`,
  `hermes@<giturl#branch>`) is parsed by `parseTarget`; `ref` selects the npm
  dist-tag/version or the git ref to install. Works on both commands.

The CLI appends `CLAWCHAT_REPORT: <reason>` after an install/update summary on
stdout, or after the existing failure message on stderr. Success reports
`plugin_installed` and, when activated, `plugin_activated`, followed by
`plugin_awaiting_restart` for Hermes: the gateway must restart to establish the
ClawChat connection after activation (see
[step 4 of the install guide](../install.md#4-restart-the-agent---the-user-must-do-this)).
A Hermes activation
failure reports `plugin_installed` on stdout and an activation failure category
on stderr, preserving the original error code and message. The bootstrap scripts
also report missing host/npx prerequisites; help and usage output carry no report.
The whitelist and formatter live in `packages/core/src/progress-report.ts`;
report lines never carry raw error text, paths, pairing codes or credentials.
OpenClaw refusals report `host_too_old`, `prerelease_refused` or `legacy_config`;
typed errors and raw host refusal text use the same classification, before
generic subprocess failures. `host_missing` matches only a missing `hermes` /
`openclaw` executable; missing git, repos or plugins are `host_error`. Explicit
subprocess transport errors are `network`. Certificate verification failures
are `tls` before any metadata marker; marked metadata transport failures are
`metadata`. Parsing/version-format `METADATA` errors are `other`.
Enable reasons include `deps_failed`, `deps_network`, `deps_tls`, `deps_timeout`
for agents checking enablement; the CLI does not emit them. Activation recognizes
the plugin's connect-code validation refusals as `code_rejected`, and transport
failures without an HTTP status as `network` (or `timeout` when timed out);
transport failures with a status remain `other`.
These additive lines are enabled by default so agents can identify stages and
failures; the CLI and scripts make no reporting network requests and retain
existing install behavior and exit codes. Agents check Hermes enablement separately.

## Install flow per target

### OpenClaw

`installOpenClawPlugin` and `updateOpenClawPlugin` in
`packages/core/src/installers/openclaw.ts` select a compatible plugin and prepare
the local workspace before delegating to OpenClaw. They do no remote pre-check
or installed-version detection.

First, `openclaw-host.ts` captures `openclaw --version`, accepting the first
calendar version in plain output or `OpenClaw <version> (<commit>)`. Numeric
suffixes such as `-1` are stable corrections; other suffixes such as `-beta.4`
sort below their base release. The newest-first `OPENCLAW_PLUGIN_HOST_COMPAT`
table in `packages/core/src/config.ts` selects the spec:

- Host >=2026.8.1: use the unpinned package spec (latest).
- Host >=2026.5.4 and <2026.8.1: pin `@2026.10.9-2`, the last plugin declaring
  the lower minimum, and report that upgrading OpenClaw gets the latest plugin.
- Older host: stop with `PRECONDITION` ("too old") before any other host command
  or config write; advise upgrading with `npm install -g openclaw@latest` or
  the host's updater (such as `openclaw update`), then rerunning the same command.

A failed or unparseable version probe reports that the version could not be
read and keeps the unpinned path. Explicit `--target openclaw@<ref>` skips this
probe and selection. When a plugin release raises `openclaw.install.minHostVersion`,
update the table and pin the last release declaring the previous minimum.

Before install or update, the CLI reads
`openclaw config get agents.defaults.workspace`. If a host process has
inherited the container default `/home/node/.openclaw/workspace`, it resets
`agents.defaults.workspace` to `~/.openclaw/workspace`, so non-container
installs do not fail on the missing container path. The CLI does not run
`openclaw setup`; if the target OpenClaw install is not initialized, the
OpenClaw plugin manager remains responsible for reporting that state.

| CLI call | Subprocess |
|----------|------------|
| `install --target openclaw` | `openclaw plugins install npm:@clawling/clawchat-plugin-openclaw --force --dangerously-force-unsafe-install` |
| `install --target openclaw --force` | same as above (`--force` is already unconditional on install) |
| `update --target openclaw` | `openclaw plugins update @clawling/clawchat-plugin-openclaw --dangerously-force-unsafe-install` |
| `update --target openclaw --force` | `openclaw plugins install npm:@clawling/clawchat-plugin-openclaw --force --dangerously-force-unsafe-install` |

Each command uses the selected pin or explicit ref when present. `npm:` selects
npm even on hosts that only search ClawHub for unprefixed install specs.
`plugins update` uses the unprefixed spec to find the tracked install.
All rows add `--accept-capabilities` when the host advertises it.
See [capability consent](#capability-consent-and-the-non-clawhub-source-gate).

Known `SUBPROCESS` refusals from delegated install/update calls become actionable
errors: prerelease refusal → `PRERELEASE_REFUSED` (retain the host line, advise
checking the host version and upgrading, or explicitly selecting the compatible
pin on the older supported range); a host minimum-version refusal →
`PRECONDITION` ("too old", with upgrade advice); legacy-key detection or
`Config invalid` with `doctor --fix` → `LEGACY_CONFIG`. The latter strips ANSI
and lists at most ten plausible key paths from the legacy-key section, never
config contents or values; without keys it points to `openclaw config validate`.
The owner must back up the config, run `openclaw doctor --fix` (or edit the keys
as validation describes), then rerun the installer. The CLI never runs doctor
or migrates those host schema keys automatically. Unrelated failures retain
their original error object. These host schema refusals are separate from the
plugin-id migration after a successful install described below.

#### Files this flow writes

Both `install` and `update` may rewrite the user's OpenClaw config
(resolved by `getOpenClawConfigPath`, which mirrors the host's own order:
`OPENCLAW_CONFIG_PATH` → `<OPENCLAW_STATE_DIR>/openclaw.json` →
`~/.openclaw/openclaw.json`):

- **Legacy-id migration.** After the delegated `openclaw plugins …` call, the CLI
  runs `applyLegacyOpenClawConfigMigration`
  (`packages/core/src/installers/openclaw-config-migration.ts`), which rewrites
  the config when it still references the pre-rename `openclaw-clawchat` id —
  moving the channel block, `plugins.allow` gate, entries, and tools onto
  `clawchat-plugin-openclaw` so an upgrade from the old plugin is
  non-destructive. It is a no-op write-wise when no legacy id is present (zero
  changes ⇒ no file write), and a failure is non-fatal: it is reported as a
  warning and the install continues.
- **Base URLs.** When any of `--apibaseurl` / `--wsbaseurl` / `--mediabaseurl` is
  passed, `writeOpenClawBaseUrls` upserts them under
  `channels.clawchat-plugin-openclaw.*`. Only a missing file or whitespace-only
  contents start an empty config. Read failures, invalid JSON and non-object
  JSON raise `PRECONDITION` without writing, preserving the user's config.
- **QClaw load path.** Last, `ensureQClawPluginLoadPath`
  (`packages/core/src/installers/openclaw-qclaw.ts`) asks the host which config
  it reads (`openclaw config file`, falling back to `getOpenClawConfigPath`). Only
  when that is QClaw's (`~/.qclaw/openclaw.json`; `C:\Users\<user>\.qclaw\` on
  Windows) does it act: QClaw's engine never discovers a managed npm install —
  its `plugins.load.paths` lists only QClaw's bundled `config/extensions` and no
  installed-plugin index is written, so the gateway reports `plugin not found`.
  The step finds the package the host just installed
  (`<state dir>/npm/projects/clawling-clawchat-plugin-openclaw-<hash>[__openclaw-generation__…]/node_modules/@clawling/clawchat-plugin-openclaw`,
  newest generation wins) and appends it to `plugins.load.paths`: idempotent,
  other entries kept, an entry for an older generation of the same package
  replaced. A config that is not plain JSON, or a `load.paths` that is not a
  list, is left untouched. Any failure is a warning that prints the manual step.
  `openclaw doctor --fix` may drop the entry as stale; rerunning the installer
  restores it. On stock OpenClaw this step writes nothing.

All three config writes use `packages/core/src/fs/atomic-write.ts`: resolve
symlinks, exclusively create a random temp beside the target, fchmod to its
existing mode (new: `0600`), write, fsync, close, rename, then directory fsync
except on Windows. Only directory-sync `EINVAL` / `ENOTSUP` / `EOPNOTSUPP` /
`EISDIR` are tolerated. Pre-rename failure preserves the original. Cleanup
removes only this attempt's temp, preserving the original error even if removal
fails and leaves a temp. Directory-sync failure can surface after replacement.

The first two happen **after** the plugin install, and in that order: the channel id is
not registered until install completes, so writing `channels.<id>.*` earlier
makes `openclaw plugins install`'s own config validation fail with "unknown
channel id" on hosts that validate strictly. The migration runs first so the
base URLs land on the migrated key. Also note `repairStaleOpenClawWorkspace` may
run `openclaw config set agents.defaults.workspace` before the install, as
described above.

#### Capability consent and the non-ClawHub source gate

OpenClaw 2026.8 added two gates handled by the delegated commands.

- **Capability consent.** Without `--accept-capabilities`, `plugins install` fails with
  `Plugin "clawchat-plugin-openclaw" requires capability consent`. Versions 2026.6.x
  and 2026.7.x reject the flag (`OpenClaw does not recognize option "--accept-capabilities"`).
  The CLI adds it when the host's `plugins install --help` advertises it. On probe
  failure it uses the pre-2026.8 command line.
- **Non-ClawHub source.** `--force` confirms the npm source on 2026.8+.
  Without it the host cancels (`Install cancelled; rerun with --force after
  reviewing the source`). On older hosts it only allows replacement.
  All `plugins install` calls pass `--force`. `plugins update` has no source gate.

Verified against OpenClaw 2026.6.34, 2026.7.1, and 2026.8.2.

In `packages/core/src/config.ts`, `OPENCLAW_PLUGIN_SPEC` holds the package name
and `OPENCLAW_NPM_SOURCE_PREFIX` holds `npm:`. OpenClaw 2026.11.5+ searches
ClawHub only for unprefixed install specs. The explicit npm source works back
to 2026.5.4. `plugins update` resolves the source from the tracked install
matched by the unprefixed spec. Both subcommands support and receive
`--dangerously-force-unsafe-install` (`OPENCLAW_UNSAFE_INSTALL_FLAG`).

#### Why the flag, and how it behaves per OpenClaw version

`@clawling/clawchat-plugin-openclaw` is not in OpenClaw's official trusted
plugin catalog, so it is treated as a third-party ("unsafe") install. The flag's
effect depends on the host OpenClaw version:

- **Older OpenClaw** (with built-in install-time dangerous-code scanning):
  `--dangerously-force-unsafe-install` bypasses that scan so the install is not
  blocked. This is the case the flag exists for here.
- **Newer OpenClaw** (scanning removed): the flag is a **deprecated no-op** — it
  still parses (prints a deprecation warning) but does nothing, because installs
  are allowed by default. Operator-owned gating moved to the
  `security.installPolicy` config (an opt-in exec hook the operator configures to
  allow/block installs; see OpenClaw's own docs). The install CLI cannot and does
  not touch that operator policy.

Net effect: passing the flag is **safe on both** — it unblocks older hosts and is
a harmless warning on newer ones. We do not switch to `security.installPolicy`
because that is a global operator-owned security control, not something a plugin
installer should set on the user's behalf.

### Hermes

`installHermesPlugin` and `updateHermesPlugin` in
`packages/core/src/installers/hermes.ts` are stateful. Before anything else,
both write the base-URL overrides (when passed) into
`<profile home>/.env` via `writeHermesBaseUrls` — **before** the host is
touched, the opposite of the OpenClaw order. That `.env` also holds the
plugin's tokens, so the write uses the same
[atomic config replacement](#files-this-flow-writes) as OpenClaw, including
mode preservation and filesystem symlink resolution. An existing `.env` that
cannot be read aborts the write. The remaining steps are:

1. Fetch `plugin.yaml` from
   `https://raw.githubusercontent.com/clawling/clawchat-plugin-hermes-agent/main/plugin.yaml`
   (constant `HERMES_PLUGIN_YAML_URL`) with Node's own `fetch` (20s per-attempt
   cap, two retries after 2s and 4s; 4xx is not retried). Injectable via
   `InstallerOptions.fetchFn`.
   A fetch failure whose `cause.code` is a known Node TLS verification code
   (e.g. `UNABLE_TO_GET_ISSUER_CERT_LOCALLY`) is reported as
   `certificate verify failed (<code>)`, so it classifies as `tls`; the raw
   cause text is never copied into the error.
   Preferred over `curl`, which is absent on Windows builds older than 10/1803 —
   **except** when a proxy env var (`HTTPS_PROXY`, `http_proxy`, `ALL_PROXY`, …)
   is set, which uses `curl -fsL --max-time 20 --retry 2 --retry-delay 2`
   (5s connect cap, 75s subprocess backstop). Only curl exits 5 (proxy DNS),
   6 (host DNS), 7 (connect), 28 (timeout), 35 (TLS handshake), 52 (empty reply),
   55 (send), and 56 (receive) qualify as transport failures. Other exits,
   including 22 (HTTP error), 60 (certificate verification), 3 (bad URL),
   23 (write), and 47 (redirect limit), stop the install, as do spawn failures
   and errors without a parseable exit code. undici ignores proxy vars;
   `NODE_USE_ENV_PROXY` needs Node 24+, so on a locked-down network `fetch`
   would lose egress entirely rather than merely skip the proxy.
2. Parse the artifact `version` and the optional `requires.hermes` range
   (only `>=X.Y[.Z[.W]]` is supported — see `assertVersionSatisfiesRange` in
   `packages/core/src/installers/metadata.ts`).
3. Run `hermes --version`, reject excluded scan releases (below), and assert it satisfies the range.
4. Parse `hermes plugins list` for an existing `clawchat` row.

If metadata transport fails (`TIMEOUT` / `HTTP_ERROR` from fetch, or one of
the curl transport exits above / the subprocess runner's `TIMEOUT`), still run
`hermes --version` to confirm the host exists and `hermes plugins list`.
Automatically fall back only where the normal branch would call
`installCanonical`: a missing plugin on `install` / `update --force`, or an
installed plugin with `--force`. Progress explains the fallback to
`hermes plugins install clawling/clawchat-plugin-hermes-agent --enable` and
that CLI version / host compatibility checks from metadata are skipped; the
scan-version exclusion still applies when the host version is parseable. The result has
`version: undefined` and a fallback `detail`. The host still validates and scans;
the scan gate below is unchanged. This availability fallback is enabled by
default because GitHub raw can be unreachable while the host's git clone works.
HTTP 4xx (on the curl path, any HTTP error) and malformed metadata never fall
back. All other branches rethrow
the original metadata transport error (WeakSet marker, same code/message),
including installed plugins without `--force` and missing plugins on plain
`update`; metadata is required for their normal update/skip decisions.

`install` then branches on `force` and on whether the plugin is already
installed. The four result statuses are:

| Status | Meaning |
|--------|---------|
| `installed` | plugin was missing; freshly installed (check enablement separately) |
| `updated`   | plugin was present and a newer version (or `--force` reinstall) was applied |
| `updated` (`detail: "enabled existing plugin"`) | plugin was installed but disabled; we only re-enabled |
| `skipped`   | installed version is equal to or newer than remote; nothing changed |

`update` is *not* symmetric with `install`. Specifically:

- `update` with no existing plugin throws a `PRECONDITION` error pointing
  the user to `install`, unless `--force` is set.
- `update` against a current installed plugin still delegates to
  `hermes plugins update clawchat` followed by `hermes plugins enable clawchat`
  every time; it does **not** return `skipped`. See the test
  `updates and enables during update even when installed plugin is current`
  in `packages/core/tests/installers/hermes.test.ts`.
- `update --force` (and `install --force` on an installed plugin) reinstalls
  from `HERMES_PLUGIN_SPEC` (the GitHub source `clawling/clawchat-plugin-hermes-agent`,
  not the bare plugin name `clawchat` / `HERMES_PLUGIN_NAME`) through
  `installViaHost`: first `hermes plugins install <spec> --enable`, and only if
  the host answers "already exists" a second
  `hermes plugins install <spec> --force --enable`. See the next section for why.
- If `hermes plugins update` is refused because the plugin is **pinned** (installed
  at a fixed commit, e.g. by name from the Hermes plugin catalog), the error gets
  a hint (`appendHermesPinnedUpdateHint`): neither `plugins update` nor a
  `--force` reinstall moves a pin; `hermes plugins remove clawchat` followed by
  a fresh `install --target hermes` does.
- If the non-force update fails because of dirty checkout / fast-forward /
  untracked files, the error is rewritten with the hint to retry with
  `--force` (`appendHermesForceRepairHint` in
  `packages/core/src/installers/hermes.ts`).
- An EBUSY / read-only failure while Hermes rewrites `$HERMES_HOME/config.yaml`
  is rewritten with a deployment-level hint
  (`appendHermesConfigBusyHint`) — that file must be writable, not a read-only
  bind mount.

#### Hermes host security scan

Hermes support follows `plugin.yaml`'s minimum (currently v0.12.0), except
v0.20.3–v0.20.6: their `plugin_guard` `agent_config_mod` rule hard-refuses
ClawChat's AGENTS.md/docs, even with `--force`. `assertHermesHostSupported`
rejects >=0.20.3 and <0.21.0 with `PRECONDITION` ("too old", reported as
`host_too_old`) before listing/installing/updating, including metadata fallback
and before any `@ref` install (GitHub clone or raw spec); it advises the owner to upgrade to v0.21.6+
(`hermes update`). Unparseable output remains tolerated in metadata fallback
and the pre-clone exclusion check; the ref's post-clone host requirement check
still uses strict parsing, reusing the single version probe.

Hermes 0.20.3+ scans a community plugin tree after cloning it and before moving
it into place (`plugins.scan_on_install`, on by default). Verdicts: `safe`
installs; `caution` needs confirmation — an interactive yes, or the host's
`plugins install --force`; `dangerous` is always refused. The catch is that the
host's `--force` means two things at once: "overwrite an existing install" and
"accept a caution verdict". The CLI never gives the host a TTY, so without
`--force` a caution verdict is refused.

The installer therefore never passes the host's `--force` on a first attempt.
`installViaHost` (used by the canonical install, the ref/local-clone install and
the raw-spec ref install) runs:

1. `hermes plugins install <spec> --enable` — no `--force`. The host scans
   **before** it checks whether the plugin already exists (true for every
   scanning release), so:
   - a scan refusal surfaces here and becomes a `SCAN_BLOCKED` error;
   - "already exists" means the scan passed.
2. Only when a reinstall was asked for (`--force`, or any `@ref` install) and
   step 1 said "already exists": `hermes plugins install <spec> --force --enable`,
   which keeps the host's atomic swap. Uninstall + install would also avoid
   `--force` but leaves the agent with no plugin whenever the fresh install fails.

Residual window: for the canonical remote spec, step 2 re-clones, so a commit
pushed between the two clones would be scanned with `--force`. The ref path
reuses one local checkout for both steps, so it has no window.

Refusal detection (`isHermesScanRefusal`) is a conservative wording heuristic
over the host output: the literal `security scan blocked`, or `blocked` together
with `caution verdict` / `dangerous verdict`, after collapsing whitespace (rich
wraps at 80 columns when stdout is piped). The host prints this on **stdout**,
so the install call runs with `collectStdout` (`packages/core/src/installers/run.ts`):
stdout is piped, added to the error on failure, and written back to our stdout
on success. `captureCommand` also includes stdout in its failure message.

A `SCAN_BLOCKED` error says that the host's security scan refused the plugin,
that nothing was installed or replaced, that it needs the owner's review and must
not be retried automatically or forced, and then quotes the host output. For a
`dangerous` verdict it adds that the host never installs it, `--force` or not.
The CLI adds no flag to override the scan. Accepting a caution verdict is
the owner's call, made with the host's own CLI after reviewing the findings.

`hermes plugins update` rescans after `git pull` and on a `dangerous` verdict
disables the plugin but still exits 0. `runHermesUpdate` captures that output
and, when the host reports it disabled the plugin, raises `SCAN_BLOCKED`
**instead of** running its usual `hermes plugins enable clawchat`, which would
otherwise silently undo the host's decision.

The bootstrap scripts (`scripts/install-clawchat.{sh,ps1}`) retry a failed
update once with `--force`; with the above, that retry gets the same scan
verdict and fails the same way. It cannot get past the scan.

#### Network and filesystem access in the Hermes flow

Beyond the `plugin.yaml` GET, a **`--target hermes@<ref>` install reaches the
network itself**: `installViaLocalClone` creates a temporary directory under the
OS temp dir (`fs.mkdtempSync(os.tmpdir(), "clawchat-hermes-")`), runs
`git clone --depth 1 --single-branch --branch <branch> <cloneUrl>` into it
(bounded by `GIT_CLONE_TIMEOUT_MS` with two retries, `GIT_TERMINAL_PROMPT=0` so
git can never block on a credential prompt), reads `plugin.yaml` straight out of
the checkout for the host-compat guard, hands the checkout to
`hermes plugins install file://<dest> --enable` (plus the scan-clean `--force`
replace step described above when a copy is already installed), and removes the temp
tree in a `finally`. The CLI owns the clone precisely so the branch in a
`#branch` fragment is honoured and the network step stays under its own
timeout/retry budget instead of the host's fixed, no-retry clone. The canonical
(non-ref) install has no CLI-owned clone — the host clones the repo itself
during `hermes plugins install clawling/clawchat-plugin-hermes-agent`.

## Skills hosting subsystem

Beyond installing plugins, this repository is the **canonical host for the
ClawChat agent skill markdown** that the two adapters fetch at runtime. The npm
package does not ship these files; they are served straight from the GitHub raw
endpoint.

```
skills/
  manifest.json                  generated cross-language contract (do not hand-edit)
  shared/<id>/SKILL.md           skills identical across hosts (e.g. clawchat-orchestration)
  openclaw/<id>/SKILL.md         OpenClaw-specific variant (e.g. clawchat-core, clawchat-liveware)
  hermes/<id>/SKILL.md           Hermes-specific variant (e.g. clawchat-core, clawchat-liveware)
```

- **`skills/manifest.json`** is keyed `skills.<target>.<skillId>` and records each
  skill's `version` (read from the `SKILL.md` frontmatter), the raw file's
  `sha256` and `bytes`, and its repo-relative `path`. Adapters read it to decide
  whether a local copy is stale and verify a download's integrity before writing.
- **`scripts/build-skills-manifest.mjs`** generates (or, with `--check`, verifies)
  the manifest from the `SKILL.md` tree. It enforces that every file has a
  frontmatter `version: X.Y[.Z][-build]`. Run it via the npm scripts below; never
  hand-edit `manifest.json`.
- **`packages/core/src/skills/check-update.ts`** is the TypeScript reference
  implementation of the runtime contract: it builds the fetch URLs from
  `OFFICIAL_SKILLS_BASE` + a git `ref` (defaulting to `DEFAULT_SKILLS_REF`, which
  is pinned to an immutable `skills-vX.Y.Z` tag rather than the moving `main`;
  `packages/core/src/config.ts` holds the value for this package and every skills
  release moves it, see [`release.md`](release.md)), parses/validates
  the manifest (`parseSkillsManifest`), compares offered vs locally installed
  versions (`checkSkillUpdate`), and downloads+integrity-checks a single file
  (`fetchSkillMarkdown`, capped at `MAX_SKILL_BYTES`, exact `sha256` match
  required). It applies nothing itself — the consuming adapter owns the consent
  flow and the atomic overwrite. The Hermes (Python) adapter re-implements the
  same manifest read + semver compare. Each adapter documents its own end of the
  flow — the Hermes plugin repo's `docs/skill-updates.md` and the OpenClaw plugin
  repo's `docs/clawchat-plugin-openclaw.md` §"Conversational skill hot-update".

The relevant constants are all in `packages/core/src/config.ts`:
`OFFICIAL_SKILLS_BASE` (the GitHub raw base — `clawling` is public, so fetches
are unauthed), `DEFAULT_SKILLS_REF` (the pinned skills tag; both agent adapters
keep their own copy of this constant and all three move together), and
`MAX_SKILL_BYTES`.

| npm script | Command | Purpose |
|------------|---------|---------|
| `pnpm skills:manifest` | `node scripts/build-skills-manifest.mjs` | rewrite `skills/manifest.json` from the `SKILL.md` tree |
| `pnpm skills:check` | `node scripts/build-skills-manifest.mjs --check` | manual pre-release check: fail if the committed manifest is stale |
| `pnpm skills:sync` | `node scripts/sync-skills.mjs` | copy the tree + manifest into the sibling plugin repos (`--hermes` / `--openclaw` override the default sibling paths) |
| `pnpm test:scripts` | `node --test scripts/sync-skills.test.mjs` | only the sync script's tests; does not cover the other two script suites |
| `pnpm test` | per-package Vitest suites, atomic-write gate, then script suites | includes sync, manifest, frontmatter, release-guard and atomic-write tests; excludes `skills:check` and `livewares:check` |

See [`../skills/README.md`](../skills/README.md) for the release/versioning workflow.

## Livewares hosting subsystem

`livewares/` is the second tree this repository hosts for the adapters, and it
works exactly like `skills/`: static files served from GitHub raw, described by a
generated manifest the adapters verify before writing. It holds the **Liveware
Sample** — the small demo web app the plugins auto-install so a freshly paired
user has something to look at — and the mini app template, not markdown.

```
livewares/
  manifest.json                        generated contract (do not hand-edit)
  openclaw/liveware-sample/            the sample app's static files (FLAT — see below)
    liveware.json                      carries the sample's `version`
    index.html, app.js, server.mjs     the guide shell + its zero-dependency server
    tool-shopping-list.html            the three tool templates the shell can become
    tool-countdown.html                (agent copies one to <root>/tool/index.html to
    tool-habits.html                    personalize it; the copy is NOT in the manifest)
    state.json                         agent-owned after install (stage / tool / title)
  miniapp-template/                    mini app package builder + example server (own README.md)
```

- **Flat by contract.** Both adapters install the sample as a flat directory
  (`basename` of each manifest path) and treat any extra file in `app/` as a
  reason to reinstall, so every shipped file lives at the sample's root — no
  subdirectories. Everything the agent creates (`tool/index.html`, `data.json`)
  lives one level *above* the app dir, which the server resolves as
  `path.resolve(dir, "..")`.

- **One physical copy, two manifest targets.** The sample is host-agnostic (plain
  Node), so `scripts/build-livewares-manifest.mjs` maps both the `openclaw` and
  the `hermes` target at the same `openclaw/liveware-sample` directory (see its
  `LAYOUT` constant). Each adapter fetches under its own target key; there is no
  second copy to drift.
- **Mini app template** (`miniapp-template/`, may nest): ships the package-mode
  manifest v2 builder (`example/tools/build_miniapp.py`), example server
  (`example/server.py`), fallback page, and Pocket Notes example package. The
  plugins ignore it (they read only `liveware-sample`); `clawchat-liveware-dev`
  has agents fetch it.
- **`livewares/manifest.json`** is keyed `livewares.<target>.<sampleId>` and, unlike
  the skills manifest, records a **list of files** per sample — each with its
  repo-relative `path`, `sha256`, and `bytes` — plus the `version` read from the
  entry's `liveware.json`. Adapters compare `version` to decide whether to
  refresh and check each file's `sha256` before writing it.
- **`scripts/build-livewares-manifest.mjs`** generates it, or verifies it with
  `--check`. Never hand-edit `manifest.json`.
- The tree is served from the same `OFFICIAL_SKILLS_BASE` repo and pinned by the
  same `skills-vX.Y.Z` tag as the skills tree — both adapters share the
  `DEFAULT_SKILLS_REF` constant between their skill-update and liveware-sample
  modules, so a new tag must exist in **both** trees. There is no TypeScript
  reference implementation for livewares in `packages/core` (unlike
  `skills/check-update.ts`); the adapters implement the fetch themselves.
- Byte-exactness matters: `.gitattributes` pins LF on checkout so a Windows clone
  cannot invalidate the recorded hashes.
- **Dynamic tool endpoint.** The sample page loads tool HTML from
  `GET /tool-content` (`Cache-Control: no-store`). The route avoids a static
  suffix because the public edge caches by extension and may ignore `no-store`.
  `GET /tool.json` stays for older pages and 404 fallback during upgrades.

The `clawchat-liveware-sample` skill (per host, under `skills/`) is what teaches
the agent to operate this app; the two subsystems ship together.

`agent.mjs` saves credentials through symlinks with core's synchronous atomic
ordering/modes; import starts no main/network flow. Liveware uses that ordering
and umask-filtered `0666` temps. Only success yields 200/request broadcasts.
Local writes run one per file in order. Watchers defer pending writes and skip
failed `data.json`/`state.json` texts, even after rename, until a later local
success or different external JSON clears that record. At most 16 failed texts
are remembered per file; the oldest is evicted first, but never the text
currently on disk. If the file cannot be read, nothing is evicted (up to a hard
cap of 32, then the oldest goes). Matching PUT echoes are
muted for 500 ms. `events.jsonl` is disposable: appends/truncation are
best-effort; unreadable contents may be discarded.

| npm script | Command | Purpose |
|------------|---------|---------|
| `pnpm livewares:manifest` | `node scripts/build-livewares-manifest.mjs` | regenerate manifest |
| `pnpm livewares:check` | `node scripts/build-livewares-manifest.mjs --check` | fail if manifest is stale (pre-release) |

## Library API (currently unused by the CLI)

`packages/core/src/index.ts` re-exports an HTTP/auth/methods surface
(`callClawchatMethod`, `resolveTargetAuth`, `readHermesAuth`,
`readOpenClawAuth`, etc.) that the published CLI does not call. These
modules exist as a programmatic API for tests and potential downstream
consumers. They are covered by tests under `packages/core/tests/auth/` and
`packages/core/tests/methods/`. If you are touching them, treat the
exported names as a stable surface even though the CLI itself does not
depend on them.

## Security note: subprocess argument handling

`packages/core/src/installers/run.ts` defines `runCommand` and `captureCommand`,
the only paths that spawn subprocesses. What they guarantee is narrower than
"every argument is sanitized", and the difference matters:

- **Command names** are checked on every platform. `assertSafeCommandName`
  rejects anything matching `UNSAFE_COMMAND_NAME` (whitespace, shell
  metacharacters, quotes, `%`, `^`, control characters). Every command name in
  this package is a hardcoded constant (`git`, `hermes`, `openclaw`, `curl`), so
  nothing legitimate trips it.
- **Arguments on POSIX are passed through verbatim.** `spawnOptions` sets
  `shell: false` there, so `execvp` receives the argv array and no shell ever
  re-parses it — there is nothing to escape, and rejecting spaces or backslashes
  would only break legitimate paths. `prepareArgs` returns the array unchanged,
  by design (see its doc comment).
- **Arguments on Windows are quoted, not filtered out.** `shell: true` is
  unavoidable on win32 because `npm`/`npx` and the host CLIs installed through
  them are `.cmd` shims Node refuses to spawn directly. There `prepareArgs`
  rejects only what cannot be made safe inside a `cmd.exe` double-quoted argument
  (`WINDOWS_UNQUOTABLE` — `"`, `%`, control characters) and quotes everything
  else via `quoteWindowsArg`, so ordinary Windows paths (`C:\Users\Zhang San\…`,
  full of backslashes and spaces) keep working.

The property to rely on is therefore **"POSIX never involves a shell; Windows
quotes, and rejects the few characters it cannot quote"** — not "user input is
stripped of metacharacters before it reaches the installers". `CommandOptions.env`
is not validated at all and must only ever carry hardcoded constants.

`CommandOptions.secretArgs` marks zero-based credential indexes in original
argv. Transport is unchanged; command displays, timeout hints, spawn errors,
exit stdout/stderr and Windows argument rejection mask these values with
`<redacted>`. Such calls pipe stdout and redact successful forwarded/captured
output too. Hermes marks activation argument 2, shifting it for profile prefixes.
CLI stderr preserves constructed errors; output assertions verify redaction at
the source.

## Relationship to the sibling plugins

This CLI installs two plugins that live as sibling submodules of the
`clawchat-agent-plugin` aggregator repo:

- `clawchat-plugin-openclaw/` — the TypeScript OpenClaw plugin published as
  `@clawling/clawchat-plugin-openclaw`. See its `AGENTS.md` for the plugin
  surface.
- `clawchat-plugin-hermes-agent/` — the Python Hermes plugin installed via
  `clawling/clawchat-plugin-hermes-agent`. See its `README.md` for the plugin surface
  and supported activation flows.

The CLI does not depend on the source of those plugins; it only invokes the
host agent's plugin manager (`openclaw plugins …` or `hermes plugins …`)
with the right package spec.
