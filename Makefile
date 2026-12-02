# libre-tr8s — developer tasks
.PHONY: docs docs-stop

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
