# config

Hardware description, bindings and looks.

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

See [ADR 0006](../docs/decisions/0006-controls-schema.md).
