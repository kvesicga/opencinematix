# 0015: Reproducible install script

Status: accepted, 2026-12-17.

## Context

A fresh Raspberry Pi OS Lite (Bookworm, 64-bit) on a Pi 4 has to reach the
working state of the current camera from the repository alone.
`scripts/build-cinepi-base.sh` builds cinepi-raw and installs most packages.
The rest was done by hand:

- darktable, OpenCV, Pillow, numpy and the DejaVu font from apt.
- Boot settings in `config.txt` (I²C at 400 kHz, camera overlay) and in
  `cmdline.txt` (core 3 for the camera, no console cursor, quiet boot).
- The fstab entry that mounts the stick at `/media/RAW`.
- Group membership for GPIO, I²C and the framebuffer.
- The console unit of ADR 0013.

The user does not want autostart of cinepi-raw and the UI yet. That comes
after the hardware phase. The script may change system files, but must back
them up first.

## Decision

`scripts/install.sh` runs named stages in order, like the build script.
`install.sh list` prints them. `install.sh <stage>...` runs only those.
Every stage can run again without harm.

| Stage | Does |
| ----- | ---- |
| `preflight` | checks aarch64, Bookworm and that it does not run as root |
| `packages` | apt: `darktable` (no recommends), `python3-opencv`, `python3-pil`, `python3-numpy`, `python3-yaml`, `fonts-dejavu-core`, `exfatprogs` |
| `groups` | adds the user to `gpio`, `i2c`, `video` |
| `boot` | managed block in `config.txt`, kernel parameters in `cmdline.txt` |
| `media` | fstab line for the stick, mount point `/media/RAW`, udev rule for hotswap |
| `cinepi` | runs `build-cinepi-base.sh` (all its stages) |
| `console` | installs and enables `opencinematix-console.service` for this repository path |
| `verify` | runs the test suite and prints what still needs a reboot |

### System files

Edits go through `scripts/system_config.py`, a small Python tool with one
command per file. It is tested with pytest on temporary files. It writes a
file only if the content changes. Before it writes, it copies the file to
`<file>.bak-<YYYYmmdd-HHMMSS>` next to it.

- **`config.txt`.** A block between `# BEGIN opencinematix` and
  `# END opencinematix` at the end of the file, under `[all]`. The block is
  replaced as a whole on every run:

  ```
  [all]
  dtparam=i2c_arm=on
  dtparam=i2c_arm_baudrate=400000
  dtoverlay=imx477,cam0
  dtoverlay=disable-bt
  disable_splash=1
  avoid_warnings=1
  hdmi_ignore_cec_init=1
  ```

- **`cmdline.txt`.** The single line keeps all other parameters. Each
  managed parameter is added or its value replaced: `isolcpus=managed_irq,domain,3`,
  `nohz_full=3`, `rcu_nocbs=3`, `irqaffinity=0-2`,
  `vt.global_cursor_default=0`, `logo.nologo`, `quiet`, `loglevel=1`.
  `video=` and `fsck.mode=` are left alone. They depend on the display and
  on taste.

- **fstab.** One line for `/media/RAW`, by label instead of UUID, so any
  stick labelled `RAW` works:
  `LABEL=RAW /media/RAW exfat uid=<user>,gid=<user>,nofail,x-systemd.device-timeout=5 0 0`.
  An existing line for `/media/RAW` is replaced.

- **Hotswap.** The fstab line alone mounts the stick only at boot. A udev
  rule, `services/99-opencinematix-media.rules`, starts `media-RAW.mount`
  when a block device with the label `RAW` appears. The `media` stage
  installs it to `/etc/udev/rules.d/` and reloads udev. systemd unmounts the
  stick when it is pulled. Pulling it during a write can still lose that
  file.

### Safety

- Files are written atomically: a temp file in the same folder, fsync, the
  old mode copied, then a rename over the target. A failed write leaves the
  original untouched.
- `cmdline.txt` without a `root=` parameter is refused. So is a
  `# BEGIN opencinematix` without its `# END`. The file stays as it is and
  the command fails.
- The fstab match also covers `/media/RAW/` with a trailing slash.

### Console unit

The unit file in `services/` names `/home/dev/opencinematix`. The stage
replaces it with the real repository path in bash, not sed, so characters
like `&` or `|` in the path stay literal. It writes the result to a temp
file, installs it to `/etc/systemd/system/` and enables it. If rendering
fails, nothing is installed. The user defaults to `$USER`, else `id -un`.

### Not done

No units for cinepi-raw and the UI. The user starts them by hand.

## Consequences

The first run takes about as long as the cinepi-raw build. Later runs only
check and skip.

Changes to `config.txt`, `cmdline.txt` and group membership need a reboot
or a new login. The script says so at the end.

A stick needs the label `RAW`. The current Kingston stick has it.

Backups pile up next to the boot files when settings change. They are small.
