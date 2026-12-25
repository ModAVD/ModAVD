#!/bin/sh
set -eu
exec python3 -I -B "$(dirname -- "$0")/update.py" "$@"
