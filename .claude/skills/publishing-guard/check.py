#!/usr/bin/env python3
"""publishing-guard scanner for libre-tr8s.

Checks files for content the PUBLISHING-POLICY forbids, BEFORE it is committed/merged.

Modes:
  (no args)      scan files staged in git (the pre-commit case): reads the STAGED blob.
  <paths...>     scan the given files from the working tree.
  --all          scan every tracked + untracked file (CI / manual audit).

Findings have two severities:
  HARD    a clear policy violation -> exit code 2 (blocks the commit).
  REVIEW  gray-zone content a human must confirm is clean-room / minimal -> exit code 1,
          unless PUBLISHING_GUARD_ACK=1 is set (a conscious human override), then exit 0.

Clean scan -> exit 0.

This is a heuristic aid, not a lawyer. It cannot catch everything and it can false-positive.
HARD findings should essentially never be overridden; REVIEW findings need human judgment.
"""
from __future__ import annotations
import os, re, subprocess, sys

# ---- file types that must never be committed (firmware, update images, assets) ----
HARD_EXT = {
    ".bin", ".upd", ".img", ".svf", ".rom", ".fw",
    ".wav", ".aif", ".aiff", ".pcm", ".raw",        # sound samples / assets
    ".tr8s",                                          # Roland param file
}
HARD_NAME = [
    re.compile(r"TR8S_UP", re.I),
    re.compile(r"tr8s_sys", re.I),
    re.compile(r"tr8s_v\d", re.I),
    re.compile(r"init_param", re.I),
]
# text file types we expect in the repo (skip binary-size check for these)
TEXT_EXT = {
    ".md", ".txt", ".rst", ".py", ".rs", ".c", ".h", ".cpp", ".hpp", ".s", ".asm",
    ".toml", ".json", ".yml", ".yaml", ".sh", ".cfg", ".ini", ".ld", ".lock",
    ".gitignore", ".gitattributes", "", ".patch", ".diff",
}

# clean binary-diff formats (PUBLISHING-POLICY.md, "Clean binary diffs"): they
# carry ONLY the change, never a redistributable block of the original. Allowed
# by type, not by size — a bsdiff/xdelta/bps is never an "unexplained blob".
DIFF_EXT = {".bsdiff", ".xdelta", ".bps"}

# ---- decompiler / disassembler output signatures (do not republish Roland's code) ----
DECOMP_TOKENS = [
    re.compile(r"\bFUN_[0-9a-fA-F]{6,}\b"),
    re.compile(r"\bDAT_[0-9a-fA-F]{6,}\b"),
    re.compile(r"\b(LAB|UNK|SUB|loc|sub)_[0-9a-fA-F]{6,}\b"),
    re.compile(r"\bundefined[0-9]?\b"),
    re.compile(r"\b__(fastcall|thiscall|stdcall|cdecl)\b"),
    re.compile(r"\b[ui](Var|Stack)_[0-9a-fA-F]+\b"),
    re.compile(r"\(code \*\)"),
    re.compile(r"\bhalt_baddata\b"),
]
# a line that looks like raw objdump/disasm:  <addr>: <hex bytes> <mnemonic>
DISASM_LINE = re.compile(r"^\s*(0x)?[0-9a-fA-F]{5,}:?\s+([0-9a-fA-F]{2}\s?){2,}\s+[a-z][a-z0-9.]{1,8}\b")
# a line that is mostly raw hex bytes (possible original-code dump)
HEXBLOB_LINE = re.compile(r"^\s*([0-9a-fA-F]{2}[\s,]+){7,}[0-9a-fA-F]{2}\s*$")
# PEM / private key material
PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")

DECOMP_THRESHOLD = 8      # total decompiler-token hits in one file -> REVIEW
DISASM_RUN = 20           # a block of this many disasm-looking lines -> REVIEW
HEXBLOB_RUN = 8           # a run of this many raw-hex lines -> REVIEW
ARTIFACTS_ALLOWED = {"artifacts/MANIFEST", "artifacts/README.md"}
MAX_BINARY_BYTES = 2048   # an unexplained binary file larger than this -> HARD
# documentation images are allowed, but ONLY under docs/assets/ (scoped: a stray binary
# anywhere else is still HARD-blocked, and the firmware/sample HARD_EXT list above still
# fires even here, so a .wav/.bin can't ride in as an "image").
DOC_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
DOC_IMAGE_DIR = "docs/assets/"


def staged_paths() -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"],
        capture_output=True, text=True)
    return [p for p in out.stdout.split("\0") if p.strip()]


def _repo_root() -> str:
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return (r.stdout.strip() or os.getcwd()).replace("\\", "/")


ROOT = _repo_root()


def repo_rel(path: str) -> str:
    """Normalise to a repo-root-relative, forward-slash path (handles ./, absolute, backslashes)."""
    p = path.replace("\\", "/")
    if os.path.isabs(p):
        p = os.path.realpath(p).replace("\\", "/")
    if p.startswith(ROOT + "/"):
        p = p[len(ROOT) + 1:]
    return os.path.normpath(p).replace(os.sep, "/")


def read_staged(path: str) -> bytes | None:
    r = subprocess.run(["git", "show", f":{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def read_fs(path: str) -> bytes | None:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def is_binary(data: bytes) -> bool:
    if b"\x00" in data:
        return True
    try:
        data.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True


def longest_run(lines, pattern) -> int:
    best = run = 0
    for ln in lines:
        if pattern.search(ln):
            run += 1
            best = max(best, run)
        else:
            run = 0
    return best


def scan(path: str, data: bytes) -> list[tuple[str, str]]:
    """Return list of (severity, message)."""
    findings = []
    base = os.path.basename(path)
    _, ext = os.path.splitext(base.lower())

    # 0. artifacts/ holds BYO files; only the manifest and README may be tracked
    norm = repo_rel(path)
    if norm.startswith("artifacts/") and norm not in ARTIFACTS_ALLOWED:
        findings.append(("HARD", "artifacts/ may only contain MANIFEST and README.md — BYO files are never committed"))

    # 1. forbidden file types
    if ext in HARD_EXT:
        findings.append(("HARD", f"forbidden file type '{ext}' (firmware/asset) — never commit"))
    for rx in HARD_NAME:
        if rx.search(base):
            findings.append(("HARD", f"filename matches a manufacturer firmware pattern ({rx.pattern})"))

    # 2. binary blob that isn't an expected text/patch type
    if is_binary(data):
        allowed_doc_image = ext in DOC_IMAGE_EXT and norm.startswith(DOC_IMAGE_DIR)
        if (ext not in TEXT_EXT and ext not in DIFF_EXT
                and not allowed_doc_image and len(data) > MAX_BINARY_BYTES):
            findings.append(("HARD",
                f"binary file, {len(data)} bytes, unexpected type — may be firmware/sample/asset"))
        # binary patch files and docs/assets/ images are allowed; don't text-scan them
        return findings

    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()

    # 3. crypto key material
    if PEM.search(text):
        findings.append(("HARD", "contains a PRIVATE KEY block"))

    # 4. decompiler output
    hits = sum(len(rx.findall(text)) for rx in DECOMP_TOKENS)
    if hits >= DECOMP_THRESHOLD:
        findings.append(("REVIEW",
            f"{hits} decompiler-output tokens (FUN_/DAT_/undefined/…) — do not paste Roland's "
            f"decompiled code; describe behaviour in your own words"))

    # 5. large raw disassembly block
    drun = longest_run(lines, DISASM_LINE)
    if drun >= DISASM_RUN:
        findings.append(("REVIEW",
            f"a block of ~{drun} disassembly-looking lines — keep verbatim firmware disassembly "
            f"OUT of the published repo; short evidence snippets only"))

    # 6. large raw hex dump (possible original-code bytes)
    hrun = longest_run(lines, HEXBLOB_LINE)
    if hrun >= HEXBLOB_RUN:
        findings.append(("REVIEW",
            f"a run of ~{hrun} raw-hex lines — a minimal offset/old/new patch is fine, but a bulk "
            f"dump of original bytes is republishing code"))

    return findings


def main(argv) -> int:
    all_mode = "--all" in argv
    explicit = [a for a in argv if not a.startswith("-")]

    if all_mode:
        r = subprocess.run(["git", "ls-files", "-c", "-o", "--exclude-standard"],
                           capture_output=True, text=True)
        paths, reader = r.stdout.split(), read_fs
    elif explicit:
        paths, reader = explicit, read_fs
    else:
        paths, reader = staged_paths(), read_staged

    guard_dir = os.path.normpath(".claude/skills/publishing-guard")
    hard = review = 0
    for path in paths:
        if os.path.normpath(path).startswith(guard_dir):
            continue  # don't flag the guard's own regexes/docs
        data = reader(path)
        if data is None:
            continue
        for sev, msg in scan(path, data):
            print(f"  [{sev}] {path}: {msg}")
            if sev == "HARD":
                hard += 1
            else:
                review += 1

    if hard:
        print(f"\npublishing-guard: BLOCKED — {hard} hard violation(s). "
              f"Remove them (see PUBLISHING-POLICY.md). HARD findings must not be committed.")
        return 2
    if review:
        if os.environ.get("PUBLISHING_GUARD_ACK") == "1":
            print(f"\npublishing-guard: {review} review item(s) acknowledged (PUBLISHING_GUARD_ACK=1).")
            return 0
        print(f"\npublishing-guard: {review} item(s) need human review (see PUBLISHING-POLICY.md § gray zone).\n"
              f"If each is clean-room/minimal, re-run the commit with PUBLISHING_GUARD_ACK=1.")
        return 1
    print("publishing-guard: clean.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
