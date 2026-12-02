# unicorn-py: function-level Unicorn emulation harness.
# test-public = firmware-free checks (profile loader/completeness); needs only python3.
# test-byo    = the milestone regression net against your own image (skips if absent).
ROOT := $(abspath ../../..)
IMAGE ?= $(or $(TR8S_IMAGE),$(ROOT)/artifacts/out/tr8s_sys_v300/app.arm.bin)
.PHONY: test-public test-byo venv
test-public:
	python3 -I -m unittest discover -s tests -v
venv:
	@[ -x .venv/bin/python ] || { python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; }
test-byo:
	@if [ ! -f "$(IMAGE)" ]; then echo "SKIP: no application image at $(IMAGE) (set TR8S_IMAGE)"; exit 0; fi
	@$(MAKE) --no-print-directory venv
	.venv/bin/python selftest.py
