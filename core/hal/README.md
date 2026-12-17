# core/hal

Hardware abstraction: capability contracts, device drivers, bindings.

Three parts, decoupled from each other:

**Capabilities** are a small set of abstract behaviours. Keep the set small.
A new device that fits an existing contract needs no new contract.

| Capability | Semantics | Example |
| ---------- | --------- | ------- |
| `DiscreteTrigger` | fires an event | momentary push button |
| `TwoState` | on/off with position, reports both edges | toggle switch, held button |
| `RelativeDelta` | signed increments | rotary encoder |
| `AbsolutePosition` | normalized 0..1 | potentiometer |
| `Indicator` | boolean output | tally LED |
| `TextSurface` | renders lines of text | OLED display |
| `ImageSurface` | shows a picture, has a `size` | HDMI framebuffer |

**Drivers** implement one or more capabilities for a device family. A driver
knows a bus (GPIO, I2C, SPI, USB HID) and nothing about cameras, parameters
or recording.

**Bindings** map a capability instance to a parameter or command. They live
in `config/`, never in code.

Acceptance test: adding a new physical control must require one new driver
file plus config entries, with no changes outside this directory. If a device
forces changes elsewhere, the abstraction is wrong.

## Drivers

| Driver | Capability | Wiring |
| ------ | ---------- | ------ |
| `rotary_encoder.py` | `RelativeDelta` | EC11 on GPIO 17 and 27 |
| `push_button.py` | `DiscreteTrigger`, `TwoState` | menu button on GPIO 22, record button on GPIO 5, view button on GPIO 6 |
| `oled_display.py` | `TextSurface` | SH1106 over I2C, bus 1, address `0x3c`, `rotate` 1 |
| `framebuffer.py` | `ImageSurface` | `/dev/fb0`, size and pixel format from sysfs, 16 and 32 bit. Optional `console` (for example `/dev/tty1`) is set to graphics mode (`KDSETMODE`) until `close()`, so no console text draws over the picture. Needs the `tty` group. If it cannot be opened, a warning is logged |

All buttons and the encoder use the internal pull-ups of the Pi.

`close()` detaches the handlers before releasing a pin. The other order
raises, because a handler still running touches a closed object.

## quadrature.py

The encoder splits into a decoder and a driver. `QuadratureDecoder` is a
state machine with no hardware knowledge and is fully covered by
`tests/test_quadrature.py`. The driver only feeds it pin levels and edge
timestamps.

The decoder collects the timed states of one excursion, from leaving rest
until returning. It decides once per excursion. Short glitches are dropped
there, not by a timer. This is why the encoder driver must not set
`bounce_time`: a timer would swallow real edges during fast turns.

The EC11 on the combo board rests at A=0, B=1 and emits four edges per
detent. Near the detent A and B switch almost together and often arrive out
of order. The gap between the last two edges then gives the direction. See
[ADR 0002](../../docs/decisions/0002-encoder-decoding.md) for the
measurements.

`rest`, `glitch_ns` and `snap_ns` are parameters. A different encoder needs
a new capture with `scripts/gpio_probe.py` and may need other values.

`PushButton` has no such logic and does need a bounce time. It comes from
`debounce_ms`, default 50, and applies to both edges. A press calls the
`DiscreteTrigger` callback and the `TwoState` callback with `True`. A release
calls the `TwoState` callback with `False`.

## registry.py and bindings.py

`registry.py` maps a driver name to its module, class and capabilities.
Classes are imported only when a device is built, so a config can be checked
without hardware libraries. A new driver is one file plus one line there.

`bindings.py` loads `config/controls.yaml` and checks it against the targets
the app declares. Errors raise `ValueError` with the cause. The format and
the checks are in [ADR 0006](../../docs/decisions/0006-controls-schema.md).

## oled_display.py

`luma` handles the SH1106 column offset, so the driver only has to pick the
right device class. `rotate` turns the image in 90 degree steps clockwise.
The driver rotates the image itself, because luma's own rotation breaks the
row stride of the SH1106.

`show()` draws into an off-screen canvas and transfers it in one go when the
block ends. Drawing line by line straight to the display would flicker.

Text uses luma's `TINY_FONT` on rows 9 pixels high. The row at `selected`
is drawn as a filled band with inverted text. `None` draws no band.
`selected` may also be a collection of rows, and every listed row is
inverted.

Text is drawn in capitals only, because `TINY_FONT` has no readable lower
case. The first row starts 2 pixels below the top edge.

`capacity` is derived from the device height, so it follows a rotation
instead of being fixed. Lines beyond it are dropped; scrolling is menu logic,
not a driver concern.
