#!/bin/sh
# Keep pg_textsearch preloaded. PostgreSQL applies the last setting of a GUC, so a caller's own
# shared_preload_libraries (compose `command:`) is merged with it instead of being left to win.
merge() {
  case ",$1," in
    *,pg_textsearch,*) printf '%s' "$1" ;;
    ,,) printf 'pg_textsearch' ;;
    *) printf 'pg_textsearch,%s' "$1" ;;
  esac
}

if [ "$1" = "postgres" ]; then
  shift
  n=$#
  seen=0
  after_c=0
  while [ "$n" -gt 0 ]; do
    a=$1
    shift
    n=$((n - 1))
    if [ "$after_c" = 1 ]; then
      after_c=0
      case "$a" in
        shared_preload_libraries=*) a="shared_preload_libraries=$(merge "${a#*=}")"; seen=1 ;;
      esac
    else
      case "$a" in
        -c) after_c=1 ;;
        -cshared_preload_libraries=*) a="-cshared_preload_libraries=$(merge "${a#*=}")"; seen=1 ;;
        --shared_preload_libraries=* | --shared-preload-libraries=*)
          a="--shared_preload_libraries=$(merge "${a#*=}")"; seen=1 ;;
      esac
    fi
    set -- "$@" "$a"
  done
  if [ "$seen" = 0 ]; then
    set -- -c shared_preload_libraries=pg_textsearch "$@"
  fi
  set -- postgres "$@"
fi
exec docker-entrypoint.sh "$@"
