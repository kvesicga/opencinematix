# services

systemd unit files.

The camera has to come up on power-on without a keyboard, a login or an SSH
session. These units make that happen and restart a component if it dies.

| Unit | Purpose |
| ---- | ------- |
| `opencinematix-console.service` | root oneshot. Runs `scripts/console-mode.py graphics` at boot after `getty@tty1` and `text` on stop, so tty1 draws no text on HDMI. See [ADR 0013](../docs/decisions/0013-jpeg-viewer.md) |

Install:

```bash
sudo cp services/opencinematix-console.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now opencinematix-console.service
```

To see the console again: `sudo systemctl stop opencinematix-console`.

The unit points at `/home/dev/opencinematix/scripts/console-mode.py`. Change
the path if the repo lives elsewhere.

Planned units:

| Unit | Purpose |
| ---- | ------- |
| `cinepi-raw.service` | recording backend, can run `scripts/cinepi-start.sh` |
| `opencinematix-ui.service` | OLED menu, `python3 -m ui.app` from the repo root |

Redis comes from the distribution package and needs no unit here.

The files live in `/etc/systemd/system/` at runtime. An install script copies
or links them there. They are versioned here so a fresh Pi can be brought to
a working state from the repository alone.

Ordering matters: cinepi-raw needs Redis, so its unit declares
`After=redis-server.service`.
