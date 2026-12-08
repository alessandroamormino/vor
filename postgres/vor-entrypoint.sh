#!/bin/sh
# Inject the preload flag so a compose `command:` override cannot drop pg_textsearch.
if [ "$1" = "postgres" ]; then
  shift
  set -- postgres -c shared_preload_libraries=pg_textsearch "$@"
fi
exec docker-entrypoint.sh "$@"
