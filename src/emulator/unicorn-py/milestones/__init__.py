"""One module per milestone; each exposes run(h, verbose=True) -> bool.

`h` is the shared harness (harness.Harness); `verbose` is accepted for the interface and does not
change what is printed.  Dependencies point one way: milestones -> targets -> harness.
"""
from __future__ import annotations

import paths

OUT_DIR = paths.ensure_out()   # where milestones write and read their captures
