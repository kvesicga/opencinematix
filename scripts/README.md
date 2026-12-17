# scripts

| File | Purpose |
| ---- | ------- |
| `install.sh` | brings a fresh Pi OS Lite (Bookworm, 64-bit) to a working state, run as the normal user. Stages in order: `preflight`, `packages`, `groups`, `boot`, `media`, `cinepi`, `console`, `verify`. `install.sh list` prints them, `install.sh <stage>...` runs only those. Env overrides: `BOOT_DIR` (`/boot/firmware`), `FSTAB`, `SYSTEMD_DIR`, `MEDIA_DIR` (`/media/RAW`), `UDEV_DIR` (`/etc/udev/rules.d`), `INSTALL_USER`, `BUILD_SCRIPT`. Changed system files are copied to `<file>.bak-<YYYYmmdd-HHMMSS>` first. See ADR 0015 |
| `system_config.py` | edits system files for `install.sh`. Commands `config-txt <path>`, `cmdline <path>` and `fstab <path> --user <name>`. Writes only on change and backs up first. In `config.txt` it owns the block between `# BEGIN opencinematix` and `# END opencinematix` and removes its managed lines elsewhere. The same applies to the managed parameters in `cmdline.txt` and the `/media/RAW` line in fstab |
| `build-cinepi-base.sh` | builds cinepi-raw and its dependencies, see [`docs/build-pi4.md`](../docs/build-pi4.md) |
| `versions.env` | pinned repositories and revisions for the build |
| `patches/cinepi-raw/` | patches the build applies to the pinned cinepi-raw revision. `0001-preview-visible.patch` adds the Redis key `preview_visible` (ADR 0013) |
| `cinepi-start.sh` | starts cinepi-raw with the verified Pi 4 and IMX477 options. Arguments override the defaults. The mode comes from `CAM_MODE`, else the Redis key `mode`, else `2028:1080:12:P`. If the Redis key `cg_rb` is missing or empty, it sets `3.5,1.5` and publishes it first |
| `console-mode.py` | `graphics` or `text` and an optional tty (default `/dev/tty1`). Sets the console mode with `KDSETMODE`. Needs root. Used by `services/opencinematix-console.service` |
| `gpio_probe.py` | logs edges on GPIO 17, 27, 22 and 5 for a number of seconds, for new captures of the encoder |
