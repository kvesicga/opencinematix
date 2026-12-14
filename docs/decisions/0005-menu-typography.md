# 0005: Small font, inverted selection, menu-only parameters

Status: accepted, 2026-12-14

## Context

In portrait the OLED is 64 pixels wide. The default PIL font needs 6 pixels
per character, so about ten characters fit. Sensor modes such as
`2028x1080x12` and white balance values such as `incandescent` are cut off.

The selection is marked by a `> ` prefix inside the text. That costs two
characters on every line.

`is_recording` is listed in the menu. It has no values, so pressing it
fails. Recording is the job of the trigger button, not the menu. The
parameter itself stays, because `CameraState` reads it.

## Options

**Shorter labels.** Keeps the font but hides information, and every new
value needs a short form.

**A small TrueType font.** DejaVu at 8 pixels fits, but without
antialiasing on a 1-bit panel it is uneven and `x` is hard to read.

**luma's `TINY_FONT`.** A 3x5 pixel font with a 4 pixel advance. Twelve
characters take 48 pixels. On the device it is crisp and readable.

## Decision

`OledDisplay` draws with `luma.core.legacy.font.TINY_FONT` through
`luma.core.legacy.text`. Rows are 9 pixels high, text starts 1 pixel from
the left and 2 pixels from the row top. Portrait shows 14 rows.

All text is drawn in capitals. In `TINY_FONT` lower case letters sit
lower than capitals and digits, which reads as noise. Values keep their
case everywhere else.

The list starts 2 pixels below the top edge. On this module the first
pixel rows of the panel wrap to the opposite edge, so a band at the very
top also shows at the bottom.

The selection is drawn as an inverted row. The text carries no marker.
`TextSurface.show(lines, selected = None)` takes the row index to invert.
`Menu.view(capacity)` and `MenuController.view(capacity)` return the
visible lines and the selected row. `lines()` is removed.

A parameter can set `menu: false` in `config/parameters.yaml`. The
controller leaves it out. `is_recording` sets it.

## Consequences

All current values fit without abbreviation. The font is small, and the
user confirmed it reads well on the device.

Any future surface must accept `selected`. A plain text surface can still
draw a marker itself.
