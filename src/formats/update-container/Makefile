# update-container: unpack/verify/repack the TR8S_UP.bin tar container (Python stdlib only).
# test-public = synthetic container; test-byo = verify your own images in <repo>/artifacts/src/firmware/.
ROOT := $(abspath ../../..)
.PHONY: test-public test-byo
test-public:
	python3 -I -m unittest discover -s tests -v
test-byo:
	@found=0; for f in $(ROOT)/artifacts/src/firmware/*/TR8S_UP.*; do \
	  [ -f "$$f" ] || continue; found=1; python3 -I update_container.py verify "$$f" || exit 1; \
	done; [ $$found = 1 ] || echo "SKIP: no images under artifacts/src/firmware/"
