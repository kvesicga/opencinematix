#!/usr/bin/env bash
#
# Sets up a fresh Raspberry Pi OS Lite (Bookworm, 64-bit) for OpenCinematix.
# See docs/decisions/0015-install-script.md.
#
# Usage:
#   ./install.sh                run every stage in order
#   ./install.sh groups boot    run the named stages
#   ./install.sh list           show available stages

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"

BOOT_DIR="${BOOT_DIR:-/boot/firmware}"
FSTAB="${FSTAB:-/etc/fstab}"
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
MEDIA_DIR="${MEDIA_DIR:-/media/RAW}"
UDEV_DIR="${UDEV_DIR:-/etc/udev/rules.d}"
INSTALL_USER="${INSTALL_USER:-${USER:-$(id -un)}}"
OS_RELEASE="${OS_RELEASE:-/etc/os-release}"
BUILD_SCRIPT="${BUILD_SCRIPT:-$SCRIPT_DIR/build-cinepi-base.sh}"
PYTEST_CMD="${PYTEST_CMD:-}"

CONSOLE_UNIT="opencinematix-console.service"
MEDIA_RULE="99-opencinematix-media.rules"
SYSTEM_CONFIG="$SCRIPT_DIR/system_config.py"

log()  { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

stage_preflight() {
    log "Preflight"
    local arch; arch=$(uname -m)
    [[ "$arch" == "aarch64" ]] || die "expected aarch64, got $arch"

    local codename=""
    if [[ -r "$OS_RELEASE" ]]; then
        codename=$(sed -n 's/^VERSION_CODENAME=//p' "$OS_RELEASE" | tr -d '"' | head -n1)
    fi
    [[ "$codename" == "bookworm" ]] || die "expected Bookworm, got '${codename:-unknown}'"

    [[ "$(id -u)" != "0" ]] || die "do not run as root; the script uses sudo where needed"
}

stage_packages() {
    log "Packages"
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends \
        darktable python3-opencv python3-pil python3-numpy \
        python3-yaml fonts-dejavu-core exfatprogs
}

stage_groups() {
    log "Groups for $INSTALL_USER"
    sudo usermod -aG gpio,i2c,video "$INSTALL_USER"
}

stage_boot() {
    log "Boot settings in $BOOT_DIR"
    sudo python3 "$SYSTEM_CONFIG" config-txt "$BOOT_DIR/config.txt"
    sudo python3 "$SYSTEM_CONFIG" cmdline "$BOOT_DIR/cmdline.txt"
}

stage_media() {
    log "Media mount $MEDIA_DIR"
    sudo mkdir -p "$MEDIA_DIR"
    sudo python3 "$SYSTEM_CONFIG" fstab "$FSTAB" --user "$INSTALL_USER"
    sudo install -m 0644 "$REPO_ROOT/services/$MEDIA_RULE" "$UDEV_DIR/$MEDIA_RULE"
    sudo udevadm control --reload
}

stage_cinepi() {
    log "cinepi-raw build"
    "$BUILD_SCRIPT"
}

stage_console() {
    log "Console service"
    local src="$REPO_ROOT/services/$CONSOLE_UNIT"
    local content tmp
    content=$(<"$src") || die "cannot read $src"
    content="${content//"/home/dev/opencinematix"/"$REPO_ROOT"}"
    tmp=$(mktemp) || die "cannot create temp file"
    printf '%s\n' "$content" >"$tmp" || { rm -f "$tmp"; die "cannot render $CONSOLE_UNIT"; }
    sudo install -m 0644 "$tmp" "$SYSTEMD_DIR/$CONSOLE_UNIT" || { rm -f "$tmp"; die "cannot install $CONSOLE_UNIT"; }
    rm -f "$tmp"
    sudo systemctl daemon-reload
    sudo systemctl enable --now "$CONSOLE_UNIT"
}

stage_verify() {
    log "Verify"
    if [[ -n "$PYTEST_CMD" ]]; then
        (cd "$REPO_ROOT" && "$PYTEST_CMD")
    else
        (cd "$REPO_ROOT" && python3 -m pytest -q)
    fi
    printf '\nDone. Reboot or log in again for boot settings and groups.\n'
}

STAGES=(
    preflight
    packages
    groups
    boot
    media
    cinepi
    console
    verify
)

main() {
    if [[ "${1:-}" == "list" ]]; then
        printf '%s\n' "${STAGES[@]}"
        return
    fi
    local name
    if [[ $# -gt 0 ]]; then
        for name in "$@"; do
            declare -F "stage_$name" >/dev/null || die "unknown stage: $name"
        done
        for name in "$@"; do "stage_$name"; done
        return
    fi
    for name in "${STAGES[@]}"; do "stage_$name"; done
}

main "$@"
