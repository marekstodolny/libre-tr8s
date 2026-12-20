# src/cfw — clean-room CFW patches + toolchain.
# test-public: self-contained tests (no Roland files); this is what CI runs.
# test-byo:    none here — building against a real image is a local, BYO step.

ROOT := $(abspath $(CURDIR)/../..)
# Prefer the emulator venv (has unicorn) so the golden emulation test runs; it
# self-skips under a plain python3 that lacks unicorn.
PY := $(if $(wildcard $(ROOT)/src/emulator/unicorn-py/.venv/bin/python),$(ROOT)/src/emulator/unicorn-py/.venv/bin/python,python3)

.PHONY: test-public test-byo

test-public:
	cd $(CURDIR) && $(PY) -I -m unittest discover -s tests -p 'test_*.py' -v

test-byo:
	@:
