# 0011: Develop photos to JPEG with darktable in a background queue

Status: accepted, 2026-12-16
Partly superseded by [0012](0012-presets-and-noise.md): presets, off, standard.

## Context

A photo is a clip folder with one DNG (ADR 0007). The user wants each
photo developed to a JPEG right after the shot, with a film look chosen in
the menu. The JPEG keeps the full resolution of the DNG. Video is never
developed, since it would hold the camera up too long.

Development must never block the next shot. Five photos in a row must all
be taken at once and developed one after the other.

The looks come from [t3mujinpack](https://github.com/t3mujinpack/t3mujinpack)
(MIT). It holds 53 darktable styles. Each style is a Lab tone curve, the
black and white ones add a channel mixer.

The Pi 4 runs cinepi-raw on core 3 (`isolcpus=3`), so three cores are left.
darktable 4.2.1 is in the Bookworm archive. Measured on the Pi with a
4056x3040 12-bit DNG and Portra 400, cinepi-raw running at 4K:

| Setup | Time per photo |
| ----- | -------------- |
| scene-referred workflow (filmic) | 9.3 s |
| display-referred workflow (base curve) | 6.3 s |
| display-referred, 5 photos in one call | 5.7 s |
| display-referred, 2 processes in parallel | 3.5 s |
| display-referred, 3 processes in parallel | 3.0 s |

In the display-referred run, startup takes about 3 s, the pixel pipeline
1.6 s and writing the JPEG about 1.2 s. One process peaks at about 530 MB.
filmic alone takes 2.5 s of the scene-referred pipeline.

`darktable-cli --style` reads styles from `data.db` in its config folder.
It does not import `.dtstyle` files. Two processes cannot share one config
folder, since darktable locks `data.db`.

cinepi-raw writes each DNG with one `write()` and then closes it. The clip
folder is named `CINEPI_<yy-mm-dd>_<HHMMSS>_F<ff>_C<ccccc>_<cam>`, in local
time, where `F` is the frame within the second. cinepi-raw does not report
the folder.

## Options

How to develop:

- **darktable-cli per photo.** The user asked for darktable. Styles apply
  as they are. Startup is paid per photo.
- **libraw plus the pack's HaldCLUTs in Python.** No startup cost, but a 3D
  LUT on 12 MP in numpy is not faster on the Pi, and it is no longer
  darktable.
- **One call per batch.** Saves only 0.6 s per photo and delays the first
  JPEG until the batch is complete.

Which workflow:

- **scene-referred.** darktable's default. filmic costs 2.5 s.
- **display-referred.** Base curve instead of filmic. The pack was built
  for this pipeline.

How to find the DNG of a photo:

- **Watch the media folder with inotify.** Needs ctypes or a package.
- **Match the folder name to the time of the photo.** Photos and videos
  never overlap, and a video starts at least the hold time after a press.

While a video records:

- **Pause the queue.** The running darktable gets `SIGSTOP` and `SIGCONT`.
- **Keep going at low priority.** Competes with the DNG writer for the
  USB stick.

The user chose pausing.

## Decision

darktable-cli per photo, display-referred workflow, two worker processes,
each with its own config folder. The queue lives in the menu app and
starts darktable as child processes.

### Hold time

A video starts after holding the record button for 1.5 s, not 500 ms.
`hold_ms` is 1500 in `config/controls.yaml` and `DEFAULT_HOLD_MS` is 1500.

### Looks

`config/looks.yaml` lists the looks in menu order. Each has an `id`, a
`label` of at most 15 characters and an optional darktable `style`.

- `off`: no JPEG.
- `standard`: darktable development without a style.
- 53 film looks, colour negative, colour slide, then black and white.

The menu parameter `look` has type `look`, Redis key `look`, default
`standard`, `live: true`. `ParameterRegistry` loads the looks from
`looks.yaml` next to `parameters.yaml`. A value is valid if it is a known
id, and it is stored as that id. cinepi-raw ignores the key. The restorer
resends it like any other menu value.

The 53 styles and the pack's licence are in `post/styles/t3mujinpack/`.

### Settings

`config/post.yaml` holds the media folder (`/media/RAW`), the output folder
name (`JPEG`), the number of workers (2), the nice level (10), the
darktable-cli command, the config folder root, the workflow
(`display-referred`), the styles folder and the DNG timeout (30 s).

### Styles

`post/styles.py` reads a `.dtstyle` file and writes it into `data.db`.
Parameters starting with `gz` are zlib in base64 after a two-digit prefix,
all others are hex. A style with the same name is replaced, so the import
can run at every start.

### Worker setup

Each worker has the config folder `<root>/w<n>`. At startup, a folder
without `data.db` is initialised by one darktable-cli run without an input
file, with a timeout of 60 s. A timeout is logged and the worker ends. Then all styles from the styles folder are imported. darktable
removes a stale lock itself.

### Finding the DNG

`post/clips.py` finds the clip folder of a photo from the wall-clock times
at which the photo started and ended.

- Folder names are parsed into local time and the frame number. Other
  names are ignored.
- A candidate lies between one second before the start and one second
  after the end, counted in whole seconds.
- The earliest unclaimed candidate wins, ordered by time and clip number.
  The finder remembers the folders it has handed out. The frame number is
  not used: cinepi-raw rounds it, so a take near the end of a second is
  named frame 0 of that second (seen on the hardware: `F14_C00005` was
  followed by `F00_C00006` in the same second). The clip number grows with
  every take of a cinepi-raw run.
- The DNG is the first `.dng` file in the folder by name. It is ready once
  its size is above zero and the same in two polls 0.2 s apart.
- Without a folder or a ready DNG within the timeout, the photo is
  skipped with a warning.

### Developing one photo

`post/developer.py` builds the darktable-cli call:

```
nice -n <nice> ionice -c 3 darktable-cli <dng> <partial jpg>
    [--style <style>] --core --configdir <dir> --library :memory:
    --conf plugins/darkroom/workflow=display-referred
```

The JPEG is named after the clip folder. It is written to
`<media>/<output>/.partial/` and moved to `<media>/<output>/` when
darktable exits with 0. A failure is logged and the partial file removed.
The `.partial` folder is emptied at startup. No width or height is passed,
so darktable keeps the full size of the DNG.

### Queue

`post/queue.py` holds `DevelopQueue`.

- `submit(job)` appends a job and returns at once. Jobs run first in,
  first out.
- Each worker thread takes the next job, finds the DNG and develops it.
- `pending()` counts waiting and running jobs. Listeners are told after
  every change of that count.
- `pause()` stops new jobs from starting and sends `SIGSTOP` to the
  process group of every running darktable. `resume()` sends `SIGCONT` and
  lets jobs start again. Both are idempotent.
- `close()` drops waiting jobs, terminates running ones and joins the
  workers. Dropped jobs are logged.

A job carries the photo's start and end time and the darktable style of
the look chosen at the moment of the shot, or no style for `standard`.

### Wiring

`post/coordinator.py` listens to the recorder. It handles one change at a
time under its own lock.

- Idle to photo: note the wall-clock start time and read the look.
- Photo to idle: submit a job only if the photo recorded, and only if the
  look is neither `off` nor unknown.
- Photo to video, a failed photo stop: no job.
- Any state to video: `pause()`. Video to idle: `resume()`.

`Recorder.photo_recorded` tells whether the last photo set `is_recording`.
`take_photo()` resets it. A successful start of the photo sets it. A photo
that saw no stats or failed to start leaves it false and gives no job.

`main` builds the queue and coordinator only if `config/post.yaml` exists.

### Display

`MenuApp` takes the queue. When the recorder is idle and `pending()` is
above zero, row 0 shows `DEV <n>`, inverted, like the take status. Video
and photo status take precedence. A change of `pending()` redraws at once.

## Consequences

A 12 MP photo takes about 6 s alone and about 3.5 s each in a series.
Smaller sensor modes develop faster. The live preview keeps running.

Jobs live in memory. When the app stops, waiting photos stay DNG only.
A later pass could develop DNGs that have no JPEG.

Choosing the folder by time assumes the system clock does not jump during
a photo. If a photo gave no folder, its job can take the folder of the next
photo within the same second. That DNG is then developed with the look of
the earlier shot, and the later job finds nothing. Only a photo that set
`is_recording` gives a job, so this needs a folder that cinepi-raw failed to
create. A video started right after a photo can fall inside the window. Its
folder is later than the photo's own, so it is only taken in that case.

The JPEG has no film grain or lens correction. The look is a colour and
tone curve only.

darktable and its GTK libraries are installed on the Pi, about 200 MB.
