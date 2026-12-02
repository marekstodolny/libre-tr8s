# init-param: inspect/decode/verify the plaintext INIT preset container (Python stdlib only).
# test-public = synthetic containers; test-byo = unpack each of your update files with the
# update-container tool and verify the init_param member (skips if you have none).
.PHONY: test-public test-byo
test-public:
	python3 -I -m unittest discover -s tests -v
test-byo:
	python3 -I byo_check.py
