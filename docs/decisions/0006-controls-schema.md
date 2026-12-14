# 0006: Generic devices and bindings in controls.yaml

Status: accepted, 2026-12-14

Resolves D-02. Supersedes the `menu` section of
[0003](0003-menu-app-wiring.md).

## Context

`config/controls.yaml` has one fixed `menu` section. ADR 0003 deferred the
generic schema until a second consumer of controls appeared. The record
trigger on GPIO 5 is that consumer.

The trigger is a push button like the menu press. With fixed sections, every
new control needs a new section and new loader code in `ui/app.py`. That
breaks the HAL acceptance test: a new control should need one driver file
plus config.

D-02 asks how drivers are registered: a static registry or `dlopen` plugins.
The question comes from a plan for a C++ core. The control code is Python,
so `dlopen` does not apply. The Python equivalents are a static table or
entry points discovered at runtime.

## Options

**Keep fixed sections and add a `record` section.** Smallest change. The
next control repeats it, and pins stay coupled to the code that reads them.

**Generic schema with entry point plugins.** Drivers from other packages
could register themselves. Nothing outside this repository needs that, and
it adds packaging that does not exist yet.

**Generic schema with a static registry.** One table in `core/hal/` maps a
driver name to its class. Adding a driver means one file plus one line in
the table, both inside `core/hal/`.

## Decision

Generic schema with a static registry.

```yaml
devices:
  - id: menu_encoder
    driver: rotary_encoder
    config: {pin_a: 17, pin_b: 27, rest: [0, 1]}
  - id: menu_button
    driver: push_button
    config: {pin: 22, debounce_ms: 50}
  - id: rec_button
    driver: push_button
    config: {pin: 5, debounce_ms: 50}
  - id: oled
    driver: oled_display
    config: {port: 1, address: 0x3c, rotate: 1}

bindings:
  - {from: menu_encoder, to: menu.rotate}
  - {from: menu_button, to: menu.press}
  - {from: oled, to: menu.display}
  - {from: rec_button, to: recording.trigger, hold_ms: 500}
```

A device has an `id`, a `driver` and an optional `config` that is passed to
the driver constructor as keyword arguments. The capability is not written
in the file. It follows from the driver, so it cannot contradict it.

A binding has `from`, `to` and optional settings. The settings go to the
target, not the driver. `hold_ms` describes a gesture, not the button.

`core/hal/registry.py` holds the table. Each entry names the module, the
class and the capabilities it implements. Classes are imported only when a
device is built, so the config can be checked without hardware libraries.
A test checks that the declared capabilities match the class.

`core/hal/bindings.py` loads and checks the file with `yaml.safe_load`. A
`ValueError` names the problem:

- duplicate device id, unknown driver, `config` not a mapping
- binding whose `from` or `to` is missing or not a string
- binding from an unknown device, to an unknown target
- a device whose driver lacks the capability the target needs
- a target bound twice, or a required target left unbound

The app declares its targets and the capability each needs:

| Target | Capability | Required |
| ------ | ---------- | -------- |
| `menu.rotate` | `RelativeDelta` | yes |
| `menu.press` | `DiscreteTrigger` | yes |
| `menu.display` | `TextSurface` | yes |
| `recording.trigger` | `TwoState` | no |

`TwoState` gets an abstract method `on_state(callback)`. The callback
receives `True` when the control closes and `False` when it opens.
`PushButton` implements `DiscreteTrigger` and `TwoState`. Its bounce time
comes from `debounce_ms`, default 50, and applies to both edges.

## Consequences

A new control is a driver file, a registry line and config entries. A new
target, such as a second encoder for ISO, still needs code in the app that
knows what the target does.

`load_controls()` in `ui/app.py` and its fixed sections go away. The old
`menu` format is not read any more.

A device without a binding is checked but not built. It can stay in the
file while it is unplugged.
