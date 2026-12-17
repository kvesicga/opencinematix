#!/usr/bin/env bash
#
# Starts cinepi-raw with the verified parameters for Pi 4 and IMX477.
# Any argument given here overrides the defaults below.
# The mode comes from CAM_MODE, else the Redis key mode, else the default.

set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/versions.env" 2>/dev/null || true

CAM_PORT="${CAM_PORT:-cam0}"

redis_wb="$(redis-cli --raw get cg_rb 2>/dev/null)" || redis_wb=""
if [[ -z "$redis_wb" ]]; then
    redis-cli set cg_rb 3.5,1.5 >/dev/null 2>&1 || true
    redis-cli publish cp_controls cg_rb >/dev/null 2>&1 || true
fi

if [[ -z "${CAM_MODE:-}" ]]; then
    redis_mode="$(redis-cli --raw get mode 2>/dev/null)" || redis_mode=""
    if [[ "$redis_mode" =~ ^[0-9]+:[0-9]+:[0-9]+:[PU]$ ]]; then
        CAM_MODE="$redis_mode"
    else
        CAM_MODE="2028:1080:12:P"
    fi
fi
IFS=: read -r mode_width mode_height _ <<< "$CAM_MODE"
CAM_WIDTH="${CAM_WIDTH:-$mode_width}"
CAM_HEIGHT="${CAM_HEIGHT:-$mode_height}"
LORES_WIDTH="${LORES_WIDTH:-1280}"
LORES_HEIGHT="${LORES_HEIGHT:-720}"
PREVIEW_RECT="${PREVIEW_RECT:-0,30,1920,1020}"
TIMEOUT="${TIMEOUT:-0}"

exec cinepi-raw \
    --cam-port "$CAM_PORT" \
    --mode "$CAM_MODE" \
    --width "$CAM_WIDTH" \
    --height "$CAM_HEIGHT" \
    --lores-width "$LORES_WIDTH" \
    --lores-height "$LORES_HEIGHT" \
    -p "$PREVIEW_RECT" \
    -t "$TIMEOUT" \
    "$@"
