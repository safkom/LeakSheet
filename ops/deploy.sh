#!/bin/sh
# Deploy origin/main on the homelab: build the images from this checkout, then restart the
# CasaOS app `leaksheet` from ops/casaos/leaksheet.yml with ~/LeakSheet/.env filled in.
# Never `docker compose up` in the checkout itself: that starts a second, legacy copy.
set -eu
# One function, parsed whole before it runs: the reset below rewrites this file mid-run.
deploy() {
  cd "$(dirname "$0")/.."
  # The full ref: a local branch named origin/main would shadow the remote one.
  git fetch -q origin && git reset -q --hard refs/remotes/origin/main
  LEAKSHEET_COMMIT=$(git rev-parse --short HEAD) docker compose build -q api web
  set -a; [ -f .env ] && . ./.env; set +a
  export LEAKSHEET_TRUSTED_PROXY_HOPS="${LEAKSHEET_TRUSTED_PROXY_HOPS:-}" \
         LEAKSHEET_RATE_LIMIT_PER_MIN="${LEAKSHEET_RATE_LIMIT_PER_MIN:-}" SENTRY_DSN="${SENTRY_DSN:-}" \
         LEAKSHEET_GOOGLE_API_KEY="${LEAKSHEET_GOOGLE_API_KEY:-}" \
         LEAKSHEET_ADMIN_TOKEN="${LEAKSHEET_ADMIN_TOKEN:-}" \
         LEAKSHEET_EXTRA_SHEET_HOSTS="${LEAKSHEET_EXTRA_SHEET_HOSTS:-}" \
         LEAKSHEET_LOG_LEVEL="${LEAKSHEET_LOG_LEVEL:-}" \
         LEAKSHEET_SHEET_CACHE_MAX_BYTES="${LEAKSHEET_SHEET_CACHE_MAX_BYTES:-}" \
         LEAKSHEET_GID_FETCH_CONCURRENCY="${LEAKSHEET_GID_FETCH_CONCURRENCY:-}" \
         LEAKSHEET_HUB_LOAD_CONCURRENCY="${LEAKSHEET_HUB_LOAD_CONCURRENCY:-}" \
         LEAKSHEET_IMAGE_RESIZE_CONCURRENCY="${LEAKSHEET_IMAGE_RESIZE_CONCURRENCY:-}"
  sh ops/check-env.sh
  python3 -c 'import os, sys; sys.stdout.write(os.path.expandvars(open(sys.argv[1]).read()))' \
    ops/casaos/leaksheet.yml |
    docker run --rm -i -v /var/lib/casaos/apps:/apps alpine \
      sh -c 'mkdir -p /apps/leaksheet && cat > /apps/leaksheet/docker-compose.yml && chmod 600 /apps/leaksheet/docker-compose.yml'
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v /var/lib/casaos/apps:/var/lib/casaos/apps \
    -w /var/lib/casaos/apps/leaksheet docker:cli compose up -d
  # nginx is config-only and cheap to restart; this also drops a web container whose image
  # was replaced under it.
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock -v /var/lib/casaos/apps:/var/lib/casaos/apps \
    -w /var/lib/casaos/apps/leaksheet docker:cli compose up -d --no-deps --force-recreate web
  # The images this deploy replaced have no name any more. Only LeakSheet's own are removed.
  docker image prune -f --filter label=com.docker.compose.project=leaksheet-dev
  git log --oneline -1
}
deploy "$@"
exit
