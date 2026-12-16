# config

Hardware description, bindings, parameters and sensor modes.

Declarative only. Which devices exist and what they control belongs here, not
in code. Adding a physical control should mean editing these files plus one
driver in `core/hal/`.

`controls.yaml` lists devices and binds them to targets the app declares.

```yaml
devices:
  - id: rec_button
    driver: push_button
    config: {pin: 5, debounce_ms: 50}

bindings:
  - {from: rec_button, to: recording.trigger, hold_ms: 1500}
```

A device has an `id`, a `driver` and an optional `config` that goes to the
driver as keyword arguments. The capability follows from the driver. Extra
keys in a binding are settings for the target. Devices without a binding are
checked but not built.

The full file also holds the encoder (GPIO 17, 27), the menu button (GPIO 22)
and the OLED (`port: 1`, `address: 0x3c`, `rotate: 1`, 90 degree steps
clockwise). The targets are declared in `ui/app.py`.

Other files:

- `parameters.yaml`: the parameters of the menu and their Redis keys. See
  [`core/`](../core/README.md). Type `look` takes its values from
  `looks.yaml`. A value is valid if it is a known look id, and it is stored
  as that id. cinepi-raw ignores the key.
- `looks.yaml`: the looks in menu order. Each has an `id`, a `label` of at
  most 15 characters and an optional darktable `style`. `off` develops
  nothing, `standard` develops without a style, the rest are the styles in
  `post/styles/`. It must sit next to `parameters.yaml`.
- `post.yaml`: settings of photo development: `media`, `output`, `workers`,
  `nice`, `darktable`, `configdir`, `workflow`, `styles` and `dng_timeout_s`.
  If the file is missing, nothing is developed. See
  [`post/`](../post/README.md).
- `sensors/imx477.yaml`: sensor modes, packing, default mode and `ct_curve`.
  The curve is a flat list of Kelvin, red, blue triples, copied from the
  libcamera tuning file `imx477.json`. White balance uses it to compute colour
  gains. Another sensor needs its own curve.

See [ADR 0006](../docs/decisions/0006-controls-schema.md).
