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
  - {from: rec_button, to: recording.trigger, hold_ms: 500}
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
  [`core/`](../core/README.md).
- `sensors/imx477.yaml`: sensor modes, packing, default mode and `ct_curve`.
  The curve is a flat list of Kelvin, red, blue triples, copied from the
  libcamera tuning file `imx477.json`. White balance uses it to compute colour
  gains. Another sensor needs its own curve.

See [ADR 0006](../docs/decisions/0006-controls-schema.md).
