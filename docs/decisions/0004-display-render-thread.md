# 0004: Render the OLED on its own thread

Status: accepted, 2026-12-14

## Context

A full SH1106 redraw takes about 240 ms on I2C at the default 100 kHz.
`MenuApp` redraws on every encoder step, on the lgpio notify thread. That
thread delivers both encoder and button events. While it draws, input
waits, so the selection marker lags far behind fast turns.

The display is also mounted rotated by 90 degrees clockwise.

## Options

**Faster bus only.** 400 kHz cuts a redraw to roughly a quarter. A fast
turn still queues several redraws.

**Redraw only changed pages.** Helps most when one line changes. Needs a
custom flush instead of luma's `canvas`. Worth doing later if needed.

**Render thread with coalescing.** Input stores the newest lines and
returns at once. One worker thread draws the latest lines. Lines that were
replaced before they were drawn are skipped.

## Decision

Render thread with coalescing, plus the I2C bus at 400 kHz
(`dtparam=i2c_arm_baudrate=400000`).

`ui/async_display.py` wraps any `TextSurface`. It has the same `capacity`
and `show(lines)`. `show` stores the lines and wakes the worker. The worker
draws only the newest lines and skips them if they equal what is already
shown. A display error is logged and the worker keeps running. `close()`
stops the worker and waits for it, at most 2 s. A frame that was still
pending is dropped, and `show` after `close` is ignored. A failed draw
leaves the shown state unknown, so the next frame is always drawn.
`clear()` also drops a pending frame.

`main` closes in this order: app, encoder, button, render worker, then
the blank frame through `AsyncDisplay.clear()` and the device close. The
blank frame goes through the draw lock, so it never overlaps a draw.

`OledDisplay` takes a `rotate` argument (0 to 3, steps of 90 degrees
clockwise). `config/controls.yaml` sets `rotate: 1`. Capacity follows the
rotated height.

The driver rotates the image itself and gives luma an unrotated frame.
luma's `sh1106.display()` uses the rotated width as its row stride, so a
rotated SH1106 shows garbage. Other luma devices use the native width.

## Consequences

Input never waits for I2C. The marker can skip intermediate positions on
fast turns, but always ends on the right one.

In portrait the display shows ten lines of about ten characters.
