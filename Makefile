# libre-tr8s — developer tasks
.PHONY: docs docs-image docs-stop artifacts-check artifacts-list artifacts-add pdf2md docbook2md man2txt products test-public test-byo

DOCS_DOCKER_NAME  := tr8s-docs
DOCS_DOCKER_PORT  := 4000
# The image is built once and tagged with a hash of what goes into it, so it rebuilds only when
# tools/docs/Dockerfile or docs/Gemfile change.
DOCS_IMAGE := tr8s-docs:$(shell cat docs/Gemfile tools/docs/Dockerfile | shasum | cut -c1-8)

## docs-image: build the docs preview image if it does not exist yet (cached afterwards)
docs-image:
	@docker image inspect $(DOCS_IMAGE) >/dev/null 2>&1 || docker build -t $(DOCS_IMAGE) -f tools/docs/Dockerfile docs

## docs: live docs preview (just-the-docs) at http://localhost:$(DOCS_DOCKER_PORT) — Ctrl-C to stop
docs: docs-image
	docker run --rm $$([ -t 0 ] && echo -it) --name $(DOCS_DOCKER_NAME) -p $(DOCS_DOCKER_PORT):4000 \
	  -v "$(CURDIR)/docs":/site $(DOCS_IMAGE)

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

## pdf2md: convert a manifest PDF to markdown in artifacts/out/, e.g. make pdf2md ID=TR-8S_eng03_W NAME=tr8s-owners-manual
pdf2md:
	@sh tools/pdf2md/pdf2md.sh $(ID) $(NAME)

## docbook2md: convert a manifest DocBook zip to markdown in artifacts/out/, e.g. make docbook2md ID=TEF020-S004-02.00.02_en-xml
docbook2md:
	@sh tools/docbook2md/docbook2md.sh $(ID) $(NAME)

## man2txt: render a manifest man-page tar as one text file in artifacts/out/, e.g. make man2txt ID=TEF020-S001-02.00.00_en-man
man2txt:
	@sh tools/man2txt/man2txt.sh $(ID) $(NAME)

## products: build every derived product whose sources you have; report what is missing (FORCE=1 rebuilds)
products:
	@sh tools/artifacts/products.sh $(if $(FORCE),--force)

## test-public: tests that need no Roland files (what CI runs)
test-public:
	sh tools/artifacts/test-artifacts.sh
	sh tools/artifacts/check-docs.sh
	python3 tools/docs/check-frontmatter.py
	python3 -I -m unittest discover -s tools/docbook2md
	@for d in src/*/ src/*/*/; do \
	  [ -f "$$d/Makefile" ] && grep -q '^test-public:' "$$d/Makefile" && { echo "== $$d"; $(MAKE) -C "$$d" test-public || exit 1; }; \
	done; true

## test-byo: tests that need your own files in artifacts/ (local only; projects skip if inputs are missing)
test-byo:
	@sh tools/artifacts/artifacts.sh check || echo "note: artifacts check failed; BYO tests may skip"
	@for d in src/*/ src/*/*/; do \
	  [ -f "$$d/Makefile" ] && grep -q '^test-byo:' "$$d/Makefile" && { echo "== $$d"; $(MAKE) -C "$$d" test-byo || exit 1; }; \
	done; true

include agents/agents.mk

# Optional machine-local make fragments (gitignored `local/`; absent in a clean checkout, so
# the dash makes this a no-op there). Keeps personal/local-only targets out of the committed file.
-include local/*.mk
