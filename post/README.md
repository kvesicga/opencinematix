# post

Photo development with darktable. See
[ADR 0011](../docs/decisions/0011-photo-development.md).

Each photo is developed to a full size JPEG in a background queue, with the
preset and noise filter setting chosen in the menu. Video is never developed. Development never
blocks the next shot. Jobs are in memory only, so photos still waiting when
the app stops stay DNG only.

`ui/app.py` builds the queue and the coordinator only if `config/post.yaml`
exists. darktable and `python3-opencv` must be installed, see
[`docs/build-pi4.md`](../docs/build-pi4.md).

| File | Content |
| ---- | ------- |
| `settings.py` | `load_settings` reads `config/post.yaml` into `PostSettings`. A relative `styles` path resolves against the repo root |
| `styles.py` | reads `.dtstyle` files and writes them into darktable's `data.db` |
| `chroma.py` | guided chroma filter on OpenCV for `noise_filter: on` |
| `clips.py` | `ClipFinder` finds the clip folder and DNG of a photo by time |
| `developer.py` | `Developer` runs `darktable-cli` for one DNG |
| `queue.py` | `DevelopQueue`, FIFO jobs on worker threads, pause and resume |
| `coordinator.py` | `Coordinator` turns recorder state changes into jobs |

## Flow

- The coordinator notes the time and reads `preset` and `noise_filter` from Redis
  when a photo starts. When it ends, it submits a job with the start and
  end time, the darktable style of the preset and the noise filter flag. It
  submits only if `Recorder.photo_recorded` is true. An unknown or missing
  preset counts as `off`, an unknown or missing noise filter as `off`. A photo
  that never recorded gives no job.
- A worker thread asks the finder for the clip folder whose name time lies
  between one second before the start and one second after the end. The
  earliest folder not handed out yet wins, ordered by time and clip number.
  Claimed folders that no longer exist, or whose name time is more than one
  hour before the search window, are dropped from the set at each search.
  The frame number in the name is not used, since cinepi-raw rounds it. The DNG counts as ready when its
  size is above zero and unchanged over two polls 0.2 s apart. After
  `dng_timeout_s` the photo is skipped with a warning.
- Each worker thread sets its own nice level to `nice` from `config/post.yaml`.
  The developer runs `ionice -c 3 darktable-cli` with the
  `display-referred` workflow, no width or height and `--library :memory:`.
  darktable inherits the nice level of the worker thread.
  The JPEG is written to `<media>/JPEG/.partial/` and moved to
  `<media>/JPEG/` when darktable exits with 0. The file is named after the
  clip folder. `.partial` is emptied at startup if the media folder is a
  mount.
- A video start sends `SIGSTOP` to the running darktable processes and no
  new job starts. The end of the video sends `SIGCONT`. This keeps the USB
  drive free for the DNG writer. Processes that have already exited get no
  signal, on pause and on close.

## Noise filter

`noise_filter` is `off` or `on`. `off` does nothing.

`on`: after darktable, the worker thread filters the partial JPEG in
place with `chroma.py`, a guided filter with luma as guide, on OpenCV with
one thread. It runs at the nice level of the worker and cannot be paused.
The filtered JPEG keeps the file mode, EXIF and ICC profile.
Costs about 2.6 s per photo. A failure is logged and the JPEG is kept
unfiltered. Settings are in the `chroma:` block of `config/post.yaml`.
`post.chroma` and cv2 are imported at the first filtered photo, not at app
start. If the import fails, the photo keeps its unfiltered JPEG.

Manual use: `python3 -m post.chroma in.jpg out.jpg`.

## Workers and styles

Each worker has its own darktable config folder `<configdir>/w<n>`, since
darktable locks `data.db`. `darktable-cli` reads styles only from `data.db`.
At startup each worker folder is initialised if needed and all `.dtstyle`
files of the styles folder are imported. A folder counts as initialised only
when it holds the marker file `.ready`, written after a successful darktable
init. Without it the folder is emptied and the init runs again, so a timed
out init leaves no half made `data.db`.
A style of the same name is replaced, so the import can run at every start.

## styles/

`styles/t3mujinpack/` holds the 53 film styles of
[t3mujinpack](https://github.com/t3mujinpack/t3mujinpack) with its MIT
licence in `LICENSE.txt`. The style names in `config/presets.yaml` must match
the names in these files.

## Timing

Measured on the Pi 4 with a 4056x3040 DNG while cinepi-raw ran at 4K: about
6 s per photo alone, about 3.5 s each with two workers in a series.
