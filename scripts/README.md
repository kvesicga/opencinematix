# scripts

| File | Purpose |
| ---- | ------- |
| `build-cinepi-base.sh` | builds cinepi-raw and its dependencies, see [`docs/build-pi4.md`](../docs/build-pi4.md) |
| `versions.env` | pinned repositories and revisions for the build |
| `patches/cinepi-raw/` | patches the build applies to the pinned cinepi-raw revision. `0001-preview-visible.patch` adds the Redis key `preview_visible` (ADR 0013) |
| `cinepi-start.sh` | starts cinepi-raw with the verified Pi 4 and IMX477 options. Arguments override the defaults. The mode comes from `CAM_MODE`, else the Redis key `mode`, else `2028:1080:12:P`. If the Redis key `cg_rb` is missing or empty, it sets `3.5,1.5` and publishes it first |
| `console-mode.py` | `graphics` or `text` and an optional tty (default `/dev/tty1`). Sets the console mode with `KDSETMODE`. Needs root. Used by `services/opencinematix-console.service` |
| `gpio_probe.py` | logs edges on GPIO 17, 27, 22 and 5 for a number of seconds, for new captures of the encoder |
