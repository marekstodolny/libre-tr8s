# agents/ — T3 preset lifecycle

Make targets (from `agents/agents.mk`, included by the root `Makefile`) that drive the sandboxed
T3 + OpenCode agent pipeline.

**`agents-up`, `agents-ui`, `agents-explore`, `agents-run` and `agents-smoke` launch the live
stack and/or spend DeepSeek money. They are run by hand by the owner; no test or automation
invokes them.**

## Offline targets (no daemon, no spend; covered by `agents/tests/test_agents_mk.sh`)

| Target | What it does |
|---|---|
| `agents-setup` | Create state dirs, copy `config.example.toml` if absent, render T3 `settings.json`, init `facts.db`, run the block test, check `t3`/`opencode`/`python3` |
| `agents-config-check` | Validate rendered settings: parses, `binaryPath` is the sandbox wrapper (realpath match) and executable, browser access and preview tunnel off, workflows on |
| `agents-blocktest` | Run the sandbox block test |
| `agents-status` | Loopback probe of `T3_PORT`; prints `down` when nothing runs |
| `facts-search` / `facts-leads` / `facts-digest` | Facts store passthroughs, flags via `ARGS=...` (`facts-leads` runs `lead list`) |

## Owner-run targets (launch / spend)

| Target | What it does |
|---|---|
| `agents-up` | `t3 serve` on loopback `T3_PORT`, no browser; refuses if the port is busy |
| `agents-down` / `agents-kill` | Stop / force-stop the daemon. `agents-kill` is blunt: it force-stops whatever listens on `T3_PORT`, not only a verified T3 process |
| `agents-ui` | Open the served T3 UI |
| `agents-explore` / `agents-run` / `agents-smoke` | Stubs: exit 1 until Plans 3 and 4 land |

## Guarantees and layout

- Tracking is always off: every `t3` call goes through `$(T3)` and carries
  `DO_NOT_TRACK=1 T3CODE_TELEMETRY_ENABLED=false OTEL_SDK_DISABLED=true`.
- Runtime state (T3 home, `facts.db`, `config.toml`) lives in `local/agents/` (gitignored);
  override with `AGENTS_HOME`.
- The worker OpenCode config (REA, deepseek provider) and the workflow queue arrive in Plans 3-4.
- `binaryPath` pointing at the sandbox wrapper (`agents/sandbox/opencode-worker`) is what keeps
  every worker contained.
