#!/usr/bin/env python3
"""check-frontmatter.py -- catch front matter that Jekyll would silently drop.

A plain (unquoted) YAML value containing ": " is a parse error; Jekyll then skips the page's front
matter and the page vanishes from the sidebar. Stdlib only. Usage: check-frontmatter.py [docs-dir]
"""
import os
import re
import sys

root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "..", "docs")
problems = []
for dirpath, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if d not in ("superpowers", "_site", "node_modules", "vendor")]
    for name in files:
        if not name.endswith(".md"):
            continue
        path = os.path.join(dirpath, name)
        text = open(path, encoding="utf-8").read()
        m = re.match(r"---\n(.*?)\n---\n", text, re.S)
        if not m:
            problems.append(f"{path}: no front matter (the page will not use the theme)")
            continue
        for n, line in enumerate(m.group(1).split("\n"), 2):
            key, sep, value = line.partition(":")
            value = value.strip()
            if not sep or key.startswith((" ", "-", "#")) or not value:
                continue
            if value[0] in "'\"[{|>&*!%@`":
                continue
            if ": " in value or value.endswith(":") or " #" in value:
                problems.append(f"{path}:{n}: unquoted value for '{key}' contains ': ' or ' #' -- quote it")
for p in problems:
    print("check-frontmatter:", p, file=sys.stderr)
if not problems:
    print("check-frontmatter: all docs front matter is parseable")
sys.exit(1 if problems else 0)
