# tr8s-core: format readers/writers. test-public = unit tests (synthetic data only);
# test-byo = fixture tests against your own files under <repo>/local/ (they skip if absent).
.PHONY: test-public test-byo
test-public:
	cargo test --lib --bins
test-byo:
	cargo test --test local_fixtures -- --nocapture
