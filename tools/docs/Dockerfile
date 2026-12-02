# Local docs preview: Jekyll + just-the-docs with the gems baked in, so the container starts at
# once. Build context is docs/ (only its Gemfile is used); the site itself is bind-mounted at /site.
FROM ruby:3.3-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential git \
 && apt-get clean
WORKDIR /opt/gems
COPY Gemfile ./
RUN bundle install
# Gems live outside the mounted site, so nothing is written back into docs/.
ENV BUNDLE_GEMFILE=/opt/gems/Gemfile
WORKDIR /site
EXPOSE 4000
CMD ["bundle", "exec", "jekyll", "serve", "-s", "/site", "-d", "/tmp/_site", "-H", "0.0.0.0", "-P", "4000", "--config", "/site/_config_local.yml", "--watch", "--force_polling"]
