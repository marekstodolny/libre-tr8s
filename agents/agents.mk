# Agent pipeline: T3 preset lifecycle, facts passthroughs, sandbox block test.
# Included from the root Makefile. Runtime state lives under $(AGENTS_HOME) (gitignored).
# Offline targets never start T3 or contact a provider; owner-run targets launch/spend.
AGENTS_HOME ?= $(CURDIR)/local/agents
# T3CODE_HOME must live OUTSIDE the repo: T3 disables "threads without a project"
# (which the queue needs) when its home is inside a git working tree. Overridable.
T3_HOME     ?= $(HOME)/.local/state/libre-tr8s-agents/t3
T3_PORT     ?= 3791
NO_TRACK    := DO_NOT_TRACK=1 T3CODE_TELEMETRY_ENABLED=false OTEL_SDK_DISABLED=true
# Daily DeepSeek spend cap (from roles.toml) and dispatch batch size, handed to the
# queue workflows as env. facts.py stays policy-free: it reads neither roles.toml nor
# these; the cap reaches `facts lead claim --daily-cap`. Both owner-overridable.
AGENTS_DAILY_CAP ?= $(shell python3 -I -c 'import tomllib; print(tomllib.load(open("agents/roles.toml","rb"))["defaults"]["daily_spend_cap_usd"])' 2>/dev/null || echo 10)
# Hard pre-flight floor (USD): dispatch claims nothing while the live DeepSeek balance is
# below this. Checked by agents/bin/check-balance; the queue reads AGENTS_MIN_BALANCE.
AGENTS_MIN_BALANCE ?= $(shell python3 -I -c 'import tomllib; print(tomllib.load(open("agents/roles.toml","rb"))["defaults"]["min_balance_usd"])' 2>/dev/null || echo 1.0)
DISPATCH_BATCH   ?= 3
# Default message count for `agents-thread` (show a thread's latest N messages).
MESSAGES         ?= 5
# T3CODE_WORKFLOWS is ignored by the server — workflows load from $(T3_HOME)/workflows
# (agents-setup symlinks queue.ts there). T3_PROJECT (the repo's T3 project id, written
# by agents-setup to $(T3_HOME)/project-id) is read by the queue so the explorer's agent
# step has a project to cut its worktree from.
T3          := $(NO_TRACK) T3CODE_HOME=$(T3_HOME) FACTS_DB=$(AGENTS_HOME)/facts.db AGENTS_DAILY_CAP=$(AGENTS_DAILY_CAP) AGENTS_MIN_BALANCE=$(AGENTS_MIN_BALANCE) DISPATCH_BATCH=$(DISPATCH_BATCH) T3_PROJECT=$$(cat $(T3_HOME)/project-id 2>/dev/null) t3
WORKER_MODEL ?= deepseek/deepseek-flash
WRAPPER     := $(CURDIR)/agents/sandbox/opencode-worker
FACTS       := python3 -I agents/facts/facts.py --db $(AGENTS_HOME)/facts.db

.PHONY: agents-setup agents-config-check agents-blocktest agents-status \
        facts-search facts-leads facts-digest \
        agents-up agents-down agents-kill agents-ui \
        agents-runs agents-threads agents-thread agents-prune-worktrees \
        agents-explore agents-run agents-smoke agents-queue-check \
        agents-graduate agents-graduate-candidates agents-eval-check

define AGENTS_CONFIG_CHECK_PY
import json, os, sys
p = sys.argv[1]
try:
    d = json.load(open(p))
except Exception as e:
    sys.exit("config-check: cannot parse %s: %s" % (p, e))
bins = []
def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "binaryPath":
                bins.append(v)
            else:
                walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)
walk(d)
errs = []
if not bins:
    errs.append("no binaryPath found")
for b in bins:
    if not (os.path.isfile(b) and os.access(b, os.X_OK)):
        errs.append("binaryPath not an executable file: %s" % b)
    elif os.path.realpath(b) != os.path.realpath(sys.argv[2]):
        errs.append("binaryPath is not the sandbox wrapper: %s" % b)
for k in ("enableAgentBrowserAccess", "enablePreviewTunnel"):
    if d.get(k) is not False:
        errs.append("%s must be false" % k)
if d.get("workflowsEnabled") is not True:
    errs.append("workflowsEnabled must be true")
if errs:
    sys.exit("config-check FAILED:\n  " + "\n  ".join(errs))
print("config-check OK:", p)
endef
export AGENTS_CONFIG_CHECK_PY

define AGENTS_WORKER_CHECK_PY
import json, re, sys
p = sys.argv[1]
try:
    d = json.load(open(p))
except Exception as e:
    sys.exit("worker-config-check: cannot parse %s: %s" % (p, e))
errs = []
def get(o, *ks):
    for k in ks:
        o = o.get(k) if isinstance(o, dict) else None
    return o
r = get(d, "mcp", "servers", "rea")
if not isinstance(r, dict):
    errs.append("mcp.servers.rea missing")
else:
    if r.get("type") != "local":
        errs.append("rea.type must be local")
    c = r.get("command")
    if not (isinstance(c, list) and c and all(isinstance(x, str) for x in c)):
        errs.append("rea.command must be a non-empty list of strings")
    if r.get("disabled") is not False:
        errs.append("rea.disabled must be false")
m = d.get("model")
if not (isinstance(m, str) and m):
    errs.append("model must be a non-empty string")
ins = d.get("instructions")
if not isinstance(ins, list):
    errs.append("instructions must be a list")
else:
    for i in ins:
        if not isinstance(i, str) or i.startswith(("/", "~")) or ".." in i:
            errs.append("instruction not worktree-relative: %r" % (i,))
keyshape = re.compile(r"[A-Za-z0-9+_=-]{32,}")
def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("apiKey", "api_key"):
                errs.append("embedded %s key" % k)
            walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)
    elif isinstance(o, str):
        if re.search(r"\bsk-[A-Za-z0-9_-]{16,}", o):
            errs.append("string value contains an sk- token")
        elif keyshape.fullmatch(o):
            errs.append("string value looks like an embedded secret (any path-free 32+ char token, incl. a long hyphenated flag or package name, trips this by design)")
walk(d)
if errs:
    sys.exit("worker-config-check FAILED:\n  " + "\n  ".join(errs))
print("worker-config-check OK:", p)
endef
export AGENTS_WORKER_CHECK_PY

## agents-setup: create state (repo-local + external T3 home), render T3 + worker OpenCode settings, register the T3 project, init facts DB, run block test (offline)
agents-setup:
	@for c in t3 opencode python3; do command -v $$c >/dev/null 2>&1 || { echo "missing prerequisite: $$c" >&2; exit 1; }; done
	mkdir -p $(AGENTS_HOME) $(T3_HOME)/userdata $(T3_HOME)/workflows
	@[ -f $(AGENTS_HOME)/config.toml ] || cp agents/config.example.toml $(AGENTS_HOME)/config.toml
	python3 -I agents/render_t3_settings.py render --wrapper $(WRAPPER) --merge -o $(T3_HOME)/userdata/settings.json
	ln -sf $(CURDIR)/agents/workflows/queue.ts $(T3_HOME)/workflows/queue.ts
	python3 -I agents/bin/ensure-t3-project --home $(T3_HOME) --repo $(CURDIR) --out $(T3_HOME)/project-id
	mkdir -p $(AGENTS_HOME)/opencode
	python3 -I agents/render_opencode_config.py render --config $(AGENTS_HOME)/config.toml --model $(WORKER_MODEL) -o $(AGENTS_HOME)/opencode/opencode.json
	$(FACTS) lint >/dev/null
	sh agents/sandbox/blocktest.sh
	@echo "agents-setup OK (AGENTS_HOME=$(AGENTS_HOME) T3_HOME=$(T3_HOME))"

## agents-config-check: verify rendered T3 settings (binaryPath executable, browser/tunnel off, workflows on)
agents-config-check:
	@python3 -I -c "$$AGENTS_CONFIG_CHECK_PY" $(T3_HOME)/userdata/settings.json $(WRAPPER)
	@python3 -I -c "$$AGENTS_WORKER_CHECK_PY" $(AGENTS_HOME)/opencode/opencode.json

## agents-blocktest: prove the sandbox wrapper blocks credential access
agents-blocktest:
	sh agents/sandbox/blocktest.sh

## agents-status: report whether a T3 daemon answers on loopback T3_PORT (starts nothing)
agents-status:
	@if nc -z 127.0.0.1 $(T3_PORT) >/dev/null 2>&1; then echo "up (127.0.0.1:$(T3_PORT))"; else echo "down"; fi

## facts-search: search facts (ARGS="query ...")
facts-search:
	$(FACTS) search $(ARGS)

## facts-leads: list leads (ARGS="--status proposed")
facts-leads:
	$(FACTS) lead list $(ARGS)

## facts-digest: digest of a task (ARGS="--task ID")
facts-digest:
	$(FACTS) digest $(ARGS)

## agents-up: OWNER-RUN. Start the T3 daemon on loopback T3_PORT (refuses if port busy)
agents-up: agents-config-check
	@if nc -z 127.0.0.1 $(T3_PORT) >/dev/null 2>&1; then echo "agents-up: port $(T3_PORT) already in use; refusing to start" >&2; exit 1; fi
	@mkdir -p $(T3_HOME)
	@echo "starting T3 on 127.0.0.1:$(T3_PORT) (Ctrl-C or 'make agents-down' to stop)"
	@echo $$$$ > $(T3_HOME)/t3.pid; exec env $(T3) serve --host 127.0.0.1 --port $(T3_PORT) --no-browser $(CURDIR)

## agents-down: OWNER-RUN. Stop the T3 daemon (SIGTERM)
agents-down:
	@if [ -f $(T3_HOME)/t3.pid ]; then kill `cat $(T3_HOME)/t3.pid` 2>/dev/null && echo stopped || echo "not running"; rm -f $(T3_HOME)/t3.pid; else echo "no pidfile; nothing to stop"; fi

## agents-kill: OWNER-RUN. Force-stop the T3 daemon (SIGKILL pidfile, then whatever listens on T3_PORT)
agents-kill:
	@[ -f $(T3_HOME)/t3.pid ] && kill -9 `cat $(T3_HOME)/t3.pid` 2>/dev/null; rm -f $(T3_HOME)/t3.pid; \
	p=`lsof -ti tcp:$(T3_PORT) -sTCP:LISTEN 2>/dev/null`; [ -z "$$p" ] || kill -9 $$p; echo "kill done"

## agents-ui: OWNER-RUN. Open the served T3 UI in a browser
agents-ui:
	open http://127.0.0.1:$(T3_PORT)/

## agents-runs: list workflow runs (dispatch + explore-lead) and their status (queries the daemon)
agents-runs:
	$(T3) workflow list

## agents-threads: list agent threads ("explore-lead: explore") and their status (queries the daemon)
agents-threads:
	$(T3) thread list

## agents-thread: show one thread's latest messages (THREAD=workflow:<hash> [MESSAGES=5]); queries the daemon
agents-thread:
	@[ -n "$(THREAD)" ] || { echo "set THREAD=workflow:<hash> (see 'make agents-threads')" >&2; exit 2; }
	$(T3) thread show $(THREAD) --messages $(MESSAGES)

## agents-prune-worktrees: remove stale explorer worktrees + their t3/* branches (run when the serve is idle; findings live in facts.db, not the worktrees)
agents-prune-worktrees:
	@for wt in $$(git worktree list --porcelain | awk '/^worktree /{print $$2}' | grep "$(T3_HOME)/worktrees/"); do git worktree remove --force "$$wt" && echo "removed $$wt"; done
	@git worktree prune; b=$$(git branch --list 't3/*' | sed 's/^[* ]*//'); [ -z "$$b" ] || git branch -D $$b >/dev/null 2>&1; echo "worktrees now: $$(git worktree list | wc -l | tr -d ' ')"

## agents-explore: OWNER-RUN. Trigger the dispatch workflow now (claims ready leads; the 5-min tick also runs it)
# dispatch's payload is a Tick ({scheduledAt}); a manual start must supply one.
agents-explore: agents-config-check
	$(T3) workflow start dispatch --key explore-$$(date +%s) --input '{"scheduledAt":"'$$(date -u +%Y-%m-%dT%H:%M:%S.000Z)'"}'

## agents-run: queue a one-off explorer task as a ready lead (ARGS="--title ... [--why ...] [--test ...] [--priority N]")
agents-run:
	FACTS_DB=$(AGENTS_HOME)/facts.db agents/bin/run-task $(ARGS)

## agents-smoke: OWNER-RUN. Seed the known-answer eval territories against the live stack (score afterwards with run_eval.py score)
agents-smoke:
	python3 agents/eval/run_eval.py run --db $(AGENTS_HOME)/eval.db --port $(T3_PORT)

## agents-eval-check: OFFLINE. Validate the eval cases + scorer and run the eval unit tests
agents-eval-check:
	python3 agents/eval/run_eval.py check
	python3 -I -m unittest discover -s agents/eval/tests

## agents-graduate: promote a registered scratch tool into src/analysis/ (TOOL=name); refuses unless candidate+test+guard pass, never commits
agents-graduate:
	python3 agents/bin/graduate $(TOOL) --db $(AGENTS_HOME)/facts.db

## agents-graduate-candidates: manager dashboard -- which reused scratch tools are ready to promote (review each, then agents-graduate TOOL=name)
agents-graduate-candidates:
	python3 agents/bin/graduate --list --db $(AGENTS_HOME)/facts.db

## agents-queue-check: OFFLINE. Validate the queue workflows + run-task without the live stack
agents-queue-check:
	sh agents/tests/test_queue_offline.sh
