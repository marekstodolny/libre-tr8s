# agents/sandbox — worker isolation

A sandboxed OpenCode worker must not be able to read the owner's personal dev-config
directories, while the repo, sibling repos and the network stay open. macOS only
(`sandbox-exec`).

## Files

- `render_profile.py` — renders the SBPL profile from `worker.sb.in`, the defaults in
  `config.defaults.toml`, and an optional `local/agents/config.toml`. Resolves symlinks in
  excluded paths so denies match the real target; relative excluded entries are rejected.
  Usage: `python3 -I render_profile.py render --home H [--config C] [--template T] [-o OUT]`.
- `worker.sb.in` — the SBPL template: allow by default, then deny read/write on the
  excluded directories.
- `config.defaults.toml` — the base excluded directories (personal dev configs) and
  documentation of the `[sandbox] extra_excluded` override.
- `blocktest.sh` — real `sandbox-exec` proof: excluded paths are denied, the repo is allowed.
  Prints `BLOCKTEST: PASS` (or a noted SKIP off-machine).
- `opencode-worker` — the launcher. Creates worker-private XDG dirs under
  `$AGENTS_HOME/opencode/`, sets `OPENCODE_CONFIG`, `DO_NOT_TRACK=1` and `DEEPSEEK_API_KEY`
  (read from the top-level `api_key` in `$DEEPSEEK_CONFIG`), renders the profile to
  `$AGENTS_HOME/worker.sb`, then `exec sandbox-exec -f <profile> opencode "$@"`. If the key
  is missing or empty it prints `opencode-worker: no DeepSeek API key in <path>` and exits 1,
  launching nothing.
- `tests/` — `test_render.py` (unit) and `test_wrapper.sh` (stub exec target, no real sandbox).

Wrapper env knobs (all optional): `AGENTS_HOME` (default `<repo>/local/agents`, gitignored),
`DEEPSEEK_CONFIG` (default `~/.deepseek/config.toml`), `OPENCODE_WORKER_EXEC` (default
`sandbox-exec`), `OPENCODE_BIN` (default `opencode`).

## Blocklist rationale

A blocklist, not an allowlist: workers need the repo, sibling repos and the network, and an
allowlist for a whole toolchain is brittle. So everything is allowed except the owner's
personal dev-config directories (credentials, shell/editor/tool configs), which are denied.
Extra paths (for example the T3 secrets directory) are added via `[sandbox] extra_excluded`
in `local/agents/config.toml`.

## How later plans use this

- The `make agents-*` targets will call `opencode-worker` to start workers and `blocktest.sh`
  as the isolation check.
- The T3 preset points `providerInstances.opencode.config.binaryPath` at `opencode-worker`.
- The contents of `$AGENTS_HOME/opencode/opencode.json` belong to a later plan; the wrapper
  only points `OPENCODE_CONFIG` at the path.

## Notes

- Worktree scoping (spec section 8: workers run on tracked files only) is enforced by the
  T3-workflow plan's `workspace: worktree`, not here.
- TOCTOU caveat: the profile is rendered once at launch from the paths as they resolve then.
  If an excluded directory is replaced by a symlink after rendering, the already-loaded
  profile will not reflect it. This is inherent to a static profile; re-rendering on every
  launch (which the wrapper does) bounds the window to a single session.
