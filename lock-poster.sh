#!/bin/bash

# Print one cached still frame of a video background for the lock screen,
# shown until OWE's lock feed delivers frames. Adapted from Omarchy's lock
# poster.sh: same cache key (path and file signature) and newest-only
# cache, at 3840 px so a 4K output stays sharp.
set -euo pipefail

source_path=$1
cache_dir="${XDG_CACHE_HOME:-$HOME/.cache}/lock-explorer/poster"
signature=$(stat -Lc '%s:%y:%z' "$source_path")
key=$(printf '%s\n%s' "$source_path" "$signature" | sha256sum | cut -d ' ' -f 1)
poster="$cache_dir/poster-$key.jpg"
mkdir -p "$cache_dir"
exec {lock_fd}>"$cache_dir/.lock"
flock -w 10 "$lock_fd"

if [[ ! -s $poster ]]; then
  temporary=$(mktemp "$cache_dir/.poster-XXXXXX.jpg")
  trap 'rm -f "$temporary"' EXIT
  timeout -k 1 10 ffmpegthumbnailer -i "$source_path" -o "$temporary" -s 3840 -q 8 {lock_fd}>&-
  [[ -s $temporary ]]
  mv -f "$temporary" "$poster"
  find "$cache_dir" -maxdepth 1 -type f -name 'poster-*.jpg' ! -name "poster-$key.jpg" -delete
fi

printf '%s\n' "$poster"
