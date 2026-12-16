# post

Photo development with darktable. See
[ADR 0011](../docs/decisions/0011-photo-development.md).

Each photo is developed to a full size JPEG in a background queue, with the
film look chosen in the menu. Video is never developed. Development never
blocks the next shot. Jobs are in memory only, so photos still waiting when
the app stops stay DNG only.

`ui/app.py` builds the queue and the coordinator only if `config/post.yaml`
exists. darktable must be installed, see
[`docs/build-pi4.md`](../docs/build-pi4.md).

| File | Content |
| ---- | ------- |
| `settings.py` | `load_settings` reads `config/post.yaml` into `PostSettings` |
| `styles.py` | reads `.dtstyle` files and writes them into darktable's `data.db` |
| `clips.py` | `ClipFinder` finds the clip folder and DNG of a photo by time |
| `developer.py` | `Developer` runs `darktable-cli` for one DNG |
| `queue.py` | `DevelopQueue`, FIFO jobs on worker threads, pause and resume |
| `coordinator.py` | `Coordinator` turns recorder state changes into jobs |

## Flow

- The coordinator notes the time and reads `look` from Redis when a photo
  starts. When it ends, it submits a job with the start and end time and
  the darktable style of that look. It submits only if
  `Recorder.photo_recorded` is true. `off`, an unknown look or a photo that
  never recorded gives no job.
- A worker thread asks the finder for the clip folder whose name time lies
  between one second before the start and one second after the end. The
  earliest folder not handed out yet wins, ordered by time and clip number.
  The frame number in the name is not used, since cinepi-raw rounds it. The DNG counts as ready when its
  size is above zero and unchanged over two polls 0.2 s apart. After
  `dng_timeout_s` the photo is skipped with a warning.
- The developer runs `nice`, `ionice -c 3` and `darktable-cli` with the
  `display-referred` workflow, no width or height and `--library :memory:`.
  The JPEG is written to `<media>/JPEG/.partial/` and moved to
  `<media>/JPEG/` when darktable exits with 0. The file is named after the
  clip folder. `.partial` is emptied at startup if the media folder is a
  mount.
- A video start sends `SIGSTOP` to the running darktable processes and no
  new job starts. The end of the video sends `SIGCONT`. This keeps the USB
  drive free for the DNG writer.

## Workers and styles

Each worker has its own darktable config folder `<configdir>/w<n>`, since
darktable locks `data.db`. `darktable-cli` reads styles only from `data.db`.
At startup each worker folder is initialised if needed and all `.dtstyle`
files of the styles folder are imported. A style of the same name is
replaced, so the import can run at every start.

## styles/

`styles/t3mujinpack/` holds the 53 film styles of
[t3mujinpack](https://github.com/t3mujinpack/t3mujinpack) with its MIT
licence in `LICENSE.txt`. The style names in `config/looks.yaml` must match
the names in these files.

## Timing

Measured on the Pi 4 with a 4056x3040 DNG while cinepi-raw ran at 4K: about
6 s per photo alone, about 3.5 s each with two workers in a series.
