# src/cfw — clean-room CFW patches + toolchain.
# test-public: self-contained tests (no Roland files); this is what CI runs.
# test-byo:    none here — building against a real image is a local, BYO step.

.PHONY: test-public test-byo

test-public:
	cd $(CURDIR) && python3 -I -m unittest discover -s tests -p 'test_*.py' -v

test-byo:
	@:
