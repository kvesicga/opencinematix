# 0003: Menu app wiring and control pins

Status: accepted, 2026-12-14. Rendering superseded in part by
[0004](0004-display-render-thread.md) and [0005](0005-menu-typography.md).
The `menu` section of `controls.yaml` superseded by
[0006](0006-controls-schema.md).

## Context

Encoder, display, button and `MenuController` exist, but nothing joins
them. The hardware cannot be tested as a menu yet.

The display shows five lines. The browse menu has six entries, and value
lists have up to eight. Lines beyond the capacity are dropped, so the
selection can leave the screen.

The PSH button of the combo board does not switch. Until the custom PCB
exists, a separate button on the same pin acts as menu press.

Encoder and button callbacks both arrive on the single lgpio notify thread.
gpiozero uses lgpio underneath. An exception that escapes a callback ends
that thread, and all input stops.

## Options

**Pins as constants in the app.** Fastest, but breaks the rule that
bindings live in `config/`.

**The generic `devices` and `bindings` schema sketched in
`config/README.md`.** Right in the long run. It needs a driver registry
(open decision D-02) and has only one consumer so far.

**A small `config/controls.yaml` with one fixed section for the menu.**
Keeps pins out of code without deciding D-02.

## Decision

`config/controls.yaml` with a `menu` section: encoder pins and rest state,
the press button pin, display port and address. Press uses GPIO 22 with a
separate button in place of the PSH. GPIO 5 stays free for the record
trigger.

`Menu.lines(capacity)` returns a window that keeps the selection visible.
The window only moves when the selection would leave it. `MenuController`
passes the capacity through.

`ui/app.py` holds a `MenuApp` that receives rotate and press events,
applies them to the controller under one lock and redraws the display.
An error from the camera layer or the display is logged and does not stop
the app.
`python3 -m ui.app` builds the real devices from the config and runs until
interrupted.

## Consequences

Swapping the press button is a one-line config change. When a second
consumer of controls appears, the recording trigger, this section moves
into the generic schema and D-02 gets decided.

`MenuApp` is tested with fake devices. Only `main()` needs the hardware.
