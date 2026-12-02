# libre-tr8s — developer tasks
.PHONY: docs docs-stop artifacts-check artifacts-list artifacts-add pdf2md test-public test-byo

DOCS_DOCKER_IMAGE := bretfisher/jekyll-serve
DOCS_DOCKER_NAME  := tr8s-docs
DOCS_DOCKER_PORT  := 4000

## docs: live docs preview (just-the-docs) at http://localhost:$(DOCS_DOCKER_PORT) — Ctrl-C to stop
docs:
	docker run --rm -it --name $(DOCS_DOCKER_NAME) --platform linux/amd64 -p $(DOCS_DOCKER_PORT):4000 \
	  -v "$(CURDIR)/docs":/site --entrypoint sh $(DOCS_DOCKER_IMAGE) \
	  -c "cd /site && bundle install && bundle exec jekyll serve -H 0.0.0.0 -P 4000 \
	      --config _config_local.yml --watch --force_polling"

## docs-stop: stop a stray detached preview container
docs-stop:
	-docker rm -f $(DOCS_DOCKER_NAME)

## artifacts-check: verify BYO files in artifacts/ against artifacts/MANIFEST
artifacts-check:
	@sh tools/artifacts/artifacts.sh check

## artifacts-list: list manifest entries and whether each file is present
artifacts-list:
	@sh tools/artifacts/artifacts.sh list

## artifacts-add: record a file, e.g. make artifacts-add ARGS="src src/x.bin --id x --essential --info URL"
artifacts-add:
	@sh tools/artifacts/artifacts.sh add $(ARGS)

## pdf2md: convert a manifest PDF to markdown in artifacts/out/, e.g. make pdf2md ID=TR-8S_eng03_W
pdf2md:
	@sh tools/pdf2md/pdf2md.sh $(ID)

## test-public: tests that need no Roland files (what CI runs)
test-public:
	sh tools/artifacts/test-artifacts.sh
	@for d in src/*/*/; do \
	  [ -f "$$d/Makefile" ] && grep -q '^test-public:' "$$d/Makefile" && { echo "== $$d"; $(MAKE) -C "$$d" test-public || exit 1; }; \
	done; true

## test-byo: tests that need your own files in artifacts/ (local only; projects skip if inputs are missing)
test-byo:
	@sh tools/artifacts/artifacts.sh check || echo "note: artifacts check failed; BYO tests may skip"
	@for d in src/*/*/; do \
	  [ -f "$$d/Makefile" ] && grep -q '^test-byo:' "$$d/Makefile" && { echo "== $$d"; $(MAKE) -C "$$d" test-byo || exit 1; }; \
	done; true
