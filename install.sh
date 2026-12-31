#!/bin/sh
set -eu
umask 077
version=0.1.1-1
package=aj159-studio-0.1.1-1-x86_64.pkg.tar.zst
digest=afb3f8563bdd07a672497db20e3b6ae0f464ef43b3be7cda3811b78d727c5804
url="https://github.com/MrQuster/AJ159-Studio/releases/download/v0.1.1/$package"
fail() { printf '%s\n' "aj159-studio: $*" >&2; exit 1; }
[ -r /etc/os-release ] || fail 'unable to identify this distribution'
. /etc/os-release
[ "${ID:-}" = arch ] || fail 'this installer is for Arch Linux'
[ "$(uname -m)" = x86_64 ] || fail 'this installer is for x86_64'
for cmd in curl sha256sum pacman mktemp sudo; do
    command -v "$cmd" >/dev/null 2>&1 || fail "$cmd is required"
done
[ "$(id -u)" != 0 ] || fail 'run this script as your normal user'
work=$(mktemp -d "${TMPDIR:-/tmp}/aj159-studio.XXXXXXXX") || fail 'mktemp failed'
archive="$work/$package"
cleanup() { rm -f -- "$archive"; rmdir -- "$work"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP
curl --fail --show-error --silent --location --proto '=https' --proto-redir '=https' --tlsv1.2 --retry 2 --max-time 180 --output "$archive" "$url"
printf '%s  %s\n' "$digest" "$archive" | sha256sum --check --strict --status || fail 'package SHA-256 mismatch'
[ "$(pacman -Qp -- "$archive")" = "aj159-studio $version" ] || fail 'unexpected package identity'
printf '%s\n' 'Package verified; pacman will request approval.'
sudo pacman -U -- "$archive"
printf '%s\n' 'Installed AJ159 Studio. Reconnect the receiver and launch aj159-studio.'
