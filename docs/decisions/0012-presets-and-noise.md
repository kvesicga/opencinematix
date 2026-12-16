# 0012: Presets instead of looks, and chroma noise reduction

Status: accepted, 2026-12-16

Supersedes the parts of ADR 0011 on looks, `off` and `standard`.

## Context

ADR 0011 develops every photo to a JPEG with darktable. The menu entry
LOOK offers `off` (no JPEG), `standard` (no style) and 53 film styles.

The user wants three changes:

- LOOK is renamed to PRESET.
- `standard` goes away. Without a style the JPEG simply follows the manual
  controls, so `off` now means a JPEG without a style. There is no longer
  a choice without a JPEG.
- A new menu entry NOISE reduces the chroma noise of the JPEG.

Chroma noise is visible at ISO 800 indoors. The pixels are 1.55 um, and
the noise is already in the DNG. Measured on a 4K DNG of the user, chroma
std at pixel scale and at 16 px blocks:

| Method | Extra time | Fine | 16 px | Note |
| ------ | ---------- | ---- | ----- | ---- |
| none | 0 | 16.2 | 3.1 | |
| darktable demosaic colour smoothing | +0.8 s | 10.4 | 3.2 | blotches stay, no visible gain |
| darktable denoiseprofile, preset "wavelets: chroma only" | +12-17 s | 1.3 | 0.9 | user: "much better" |
| Python: chroma at 1/4 size, blur, bilinear up | +1.7 s | 2.8 | 2.2 | colour bleed at strong colour edges |

The Python filter bleeds because it blurs chroma across edges. A guided
filter (He, Sun 2015, fast variant) uses luma as the guide, so the chroma
follows the luma edges. It was tested in a scratch prototype on a
synthetic chart with sharp colour edges, thin colour lines and fine plus
blotchy noise. Mean chroma error against the clean chart:

| Method | Filter time, 12 MP | Flat areas | Near edges |
| ------ | ------------------ | ---------- | ---------- |
| none | 0 | 5.1 | 5.2 |
| blur at 1/4 | 1.0 s | 2.1 | 11.0 |
| guided, r 2, eps 100 | 2.2 s | 2.0 | 7.1 |
| guided, r 2, eps 50 | 2.2 s | 2.1 | 6.7 |
| guided, r 2, eps 25 | 2.3 s | 2.3 | 6.6 |

A sweep over scale 1/2 and 1/4, radius 1 to 3 and eps 25 to 100 found
no clear winner. Scale 1/2 takes twice as long and leaves more noise.
Scale 1/4, radius 2, eps 50 balances noise and edges.

The guided filter removes as much noise and roughly halves the bleed. Thin red
lines keep their colour, the blur turns them brown. A colour edge with no
luma step is still smoothed, since luma carries no edge there.

darktable-cli takes one `--style`. The preset "wavelets: chroma only" is
in the `presets` table of every worker's `data.db`. A style item with
operation `denoiseprofile`, `num` one above the highest, and an empty
`multi_name` is applied. A non-empty `multi_name` or `num` 99 is ignored.
Style items do not appear in the JPEG's XMP history.

## Options

FAST:

- **Blur at 1/4.** Fastest, bleeds.
- **Guided filter in numpy and PIL.** Bleeds less, about 1.2 s slower.
- **Guided filter with OpenCV.** `ximgproc` is only in opencv-contrib,
  which apt does not ship. Plain OpenCV 4.6 (`python3-opencv`) has fast
  colour conversion, resizing and box filters.

The user chose the guided filter. On a 12 MP JPEG on the Pi the numpy and
PIL version filters in 3.1 s, the OpenCV version in 1.15 to 1.55 s. Both give the
same image within about 1 level. OpenCV 4.6 cannot write 4:4:4 JPEGs, so
PIL still encodes. The OpenCV version is used.

Where FAST runs:

- **In the develop worker thread of the menu app.** cv2 is imported once.
  Linux allows a nice level per thread. A running filter cannot be
  paused, it runs on for at most about 2 s.
- **As a child process after darktable.** Gets the same nice level and
  is paused with the queue like darktable. But `import cv2` alone takes
  2.2 s on the Pi, so one run costs 5.4 s instead of about 2.6 s.

The filter runs in the worker thread. With one OpenCV thread it takes
1.55 s, with two 1.35 s. One thread keeps all work in the worker thread
at its nice level.

HIGH for `off`, which has no style:

- **XMP sidecar per photo.** Needs a full XMP history.
- **A base style that holds only denoiseprofile.** Fits the style import
  that already exists.

## Decision

### Presets

`look` becomes `preset` everywhere: the parameter name, its type
`preset`, the Redis key `preset`, the menu label `PRESET`, the file
`config/presets.yaml` with the top key `presets`, and
`ParameterRegistry.presets`. The old Redis key `look` is ignored.

The `standard` row is removed. `off` means darktable without a style. The
default is `off`. A missing or unknown value counts as the default, so
every recorded photo gives a JPEG. If reading the value fails, the photo
is not developed and a warning is logged.

### NOISE

A new menu parameter `noise`, type `choice`, Redis key `noise`, values
`off`, `fast`, `high`, default `off`, `live: true`, label `NOISE`. The type
`choice` takes string values and shows each in upper case. cinepi-raw
ignores the key. The restorer resends it.

The coordinator reads `preset` and `noise` at the start of the photo. A
missing or unknown `noise` counts as `off`. The job carries the style
name and the noise level.

### HIGH

The style import reads the preset "wavelets: chroma only" of
`denoiseprofile` from the worker's `data.db` after init. For every
imported style it writes a second style `<name> | NR` with the same items
plus one `denoiseprofile` item, `num` one above the highest, empty
`multi_name`, operation params and blend params from the preset. It also
writes the style `opencinematix | NR` with only that item, used for `off`.
A missing preset is logged and HIGH falls back to the style without NR.

### FAST

`post/chroma.py` holds the filter, a function that filters one JPEG file,
and a command line entry `python3 -m post.chroma <in.jpg> <out.jpg>` for
manual use. OpenCV runs with one thread.

1. Read with OpenCV, convert to YCrCb. Shrink to 1/4 by area averaging.
2. For Cb and Cr, a guided filter with the small Y as guide, box radius
   2, eps 50 (in 8-bit units squared), with OpenCV box filters.
3. Scale the coefficients `a` and `b` bilinearly to full size and set
   chroma to `a * Y + b`. Y is untouched.
4. Write with PIL at JPEG quality 95, 4:4:4, with the EXIF of the input.

Each develop worker thread sets its own nice level to `nice` at setup.
darktable inherits it, so the darktable command no longer starts with
`nice -n`. `ionice -c 3` stays.

After a successful darktable run with noise `fast`, the worker filters the
partial JPEG in place before it is moved. The filter writes a temp file
and replaces the partial, keeping its file mode, EXIF and ICC profile. A
failure is logged and the JPEG without FAST is kept. Pause and close do
not interrupt a running filter, and send no signal to a darktable
process that has already exited.

`post.chroma`, and with it cv2, is imported at the first FAST photo, not
at app start. If the import fails, the photo keeps its unfiltered JPEG.

Radius, eps, scale and quality go in `config/post.yaml` under `chroma`.

## Consequences

`python3-opencv` from apt is a new dependency, about 4.6.0.

FAST adds about 2.6 s per photo (read 0.45 s, filter 1.55 s, write
0.65 s), HIGH about 12 to 17 s. Both are to
be measured on the hardware. A series of photos at HIGH takes a long
time to develop. Shots never wait.

FAST re-encodes the JPEG once more at quality 95.

Every photo now gives a JPEG. A user who wants DNG only has no menu
choice for it. Removing `config/post.yaml` still turns development off.

The import doubles the number of styles in each `data.db`. It runs at
every start and takes a little longer.

Old Redis values under `look` stay in Redis unused.
