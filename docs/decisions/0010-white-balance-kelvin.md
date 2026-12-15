# 0010: White balance in Kelvin through colour gains

Status: accepted, 2026-12-15

## Context

The menu offers the libcamera AWB modes (auto, incandescent, daylight and
so on) and writes the index to `awb`. On the hardware, changing it does
nothing visible.

cinepi-raw (revision `774402c`) handles `awb` by setting `AwbEnable` to
the value. It never sets `AwbMode`. Every value from 1 to 7 means "AWB
on", and 0, labelled auto in the menu, switches AWB off. At startup a
non-zero `awb` selects the daylight mode. With `awb` at 0 it uses fixed
gains from `cg_rb`.

`cg_rb` holds the red and blue gains as `r,b`. cinepi-raw applies it at
once by switching AWB off and setting `ColourGains`. The DNG writer stores
the gains of each frame as `AsShotNeutral`. The raw pixel data never
changes with white balance.

In the libcamera build on the Pi, `AwbEnable` true switches the automatic
algorithm back on, also after manual gains.

The tuning file that cinepi-raw loads,
`/usr/local/share/libcamera/ipa/rpi/vc4/imx477.json`, has a `ct_curve` in
`rpi.awb`. It lists colour temperatures with the normalised red and blue
values at each. cinemate turns Kelvin into gains from this curve.

## Options

- **Kelvin presets through `cg_rb`.** Works with cinepi-raw as it is.
  White balance stays fixed during a take.
- **Patch cinepi-raw to set `AwbMode`.** Real AWB presets, but each preset
  is still an automatic search inside a range. The patch has to be kept
  against an external project.
- **Both.** The most work.

The user chose Kelvin presets, with an automatic setting next to them.

## Decision

### Menu

`white_balance` gets its own type, `white_balance`, and its own Redis key,
`wb_user`.

```yaml
white_balance:
  key: wb_user
  type: white_balance
  values: [auto, 2800, 3200, 4300, 5000, 5600, 6500, 7500]
  default: auto
  live: true
  label: WB
```

A value is either the string `auto` or one of the listed Kelvin integers.
`convert` turns the stored text back into `auto` or an `int`. The menu
shows `AUTO` and `5600K`.

### Gains

`config/sensors/imx477.yaml` holds the `ct_curve` copied from the tuning
file above, as a flat list of triples: Kelvin, red, blue.
`ParameterRegistry` exposes it as `ct_curve`.

`core/white_balance.py` holds `kelvin_to_gains(ct_curve, kelvin)`. It
interpolates red and blue linearly between the two neighbouring points
and returns `(1 / red, 1 / blue)`, rounded to three decimals. Outside the
curve it uses the nearest end point.

### Writing

`CameraState.set("white_balance", value)` writes:

- `auto`: `awb` = 1.
- Kelvin: `awb` = 0, then `cg_rb` = `"r,b"` from `kelvin_to_gains`.

Then it writes `wb_user`. Each write is a `SET` plus a `PUBLISH`.

`awb` = 0 matters at the next start of cinepi-raw: only then does it take
the gains from `cg_rb` instead of the daylight mode.

## Consequences

White balance is visible in the live view and stored in each DNG.

The restorer of ADR 0009 sends `white_balance` like any other menu
parameter, so the choice survives a restart. Before the first choice,
`wb_user` is missing and nothing is restored. cinepi-raw then starts with
whatever `awb` and `cg_rb` hold.

The curve is a copy. If the tuning file changes, the copy has to be
updated by hand. Another sensor needs its own curve in its sensor file.

Tint, a green and magenta shift, is not covered.
