#!/bin/bash
# Install the pinned Caddy from deploy/versions.toml, checksum verified (dev-docs/07 step 2).
#   sudo deploy/install-tools.sh            # installs /usr/local/bin/caddy
# Overridable: WAH_TOOLS_BIN (install dir), WAH_CURL.
set -euo pipefail
umask 022

: "${WAH_TOOLS_BIN:=/usr/local/bin}"
: "${WAH_CURL:=/usr/bin/curl}"
VERSIONS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/versions.toml"

# The value of `key = "..."` inside [section] of versions.toml.
pinned() {  # section key
  awk -v section="[$1]" -v key="$2" '
    /^\[/ { in_section = ($0 == section) }
    in_section && $1 == key { gsub(/"/, "", $3); print $3; exit }
  ' "$VERSIONS"
}

install_caddy() {
  local version sha256 archive url workdir actual
  version="$(pinned caddy version)"
  sha256="$(pinned caddy sha256)"
  [[ -n $version && -n $sha256 ]] || { echo "caddy is not pinned in $VERSIONS" >&2; exit 1; }
  archive="caddy_${version}_mac_arm64.tar.gz"
  url="https://github.com/caddyserver/caddy/releases/download/v${version}/${archive}"
  workdir="$(mktemp -d "${TMPDIR:-/tmp}/wah-caddy.XXXXXX")"

  echo "Downloading Caddy $version"
  "$WAH_CURL" -fsSL --proto '=https' -o "$workdir/$archive" "$url"
  actual="$(shasum -a 256 "$workdir/$archive" | awk '{ print $1 }')"
  if [[ $actual != "$sha256" ]]; then
    echo "sha256 mismatch for $archive: got $actual, want $sha256" >&2
    exit 1
  fi
  tar -xzf "$workdir/$archive" -C "$workdir" caddy
  install -m 755 "$workdir/caddy" "$WAH_TOOLS_BIN/caddy"
  "$WAH_TOOLS_BIN/caddy" version
  echo "Installed $WAH_TOOLS_BIN/caddy (sha256 verified). Download kept in $workdir"
}

install_caddy
