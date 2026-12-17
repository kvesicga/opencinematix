# 0014: Cleanup before the hardware phase

Status: accepted, 2026-12-17.

## Context

The software base works on the hardware: menu, photo and video, photo
development, JPEG viewer. Next comes hardware development. Before that the
user wants a clean base: open items from earlier reviews closed or written
down, and no behaviour changes to parts that work. "Never change a running
system."

Open items collected in earlier reviews and handoffs:

- cinepi-raw ignores `is_recording` when `/media/RAW` is not mounted. The
  UI cannot tell, so a press silently records nothing.
- cinepi-raw may fail on a fresh Redis without `cg_rb`. Only the build
  script seeds it.
- The UI loads `config/...` and `post/styles` relative to the working
  directory. It only works when started from the repository root.
- After a darktable init timeout a worker folder can keep a half made
  `data.db`. The next start skips the init and uses it.
- `ClipFinder` keeps every claimed folder in a set for the life of the app.
- The viewer: after `NO PHOTOS`, the first turn skips the newest photo.
- `CameraState` passes a `None` from `convert` to `on_change`.
- Photo timing under heavy CPU load can give 0 or 2 DNGs (ADR 0007).
- `Recorder` holds its lock during Redis writes.
- The coordinator can drop a job when a photo ends and a new one starts
  before its listener runs.
- Shutdown can take up to about 10 s while a worker waits for a DNG.
- Viewer: a press can slip through in a microsecond window while entering,
  leaving briefly blocks the menu, the folder is listed on every turn.

## Decision

### Fixed

- **No media.** The UI checks `os.path.ismount` on the media folder from
  `config/post.yaml`, else `/media/RAW`, at start and on every tick. While
  it is not a mount point and no take runs, the OLED shows the status row
  `NO MEDIA` above the menu and record presses are dropped. Releases still
  reach the trigger. The viewer still works.
- **`cg_rb` seed.** `cinepi-start.sh` sets `cg_rb` to `3.5,1.5` and
  publishes it when the key is missing or empty, before it starts
  cinepi-raw. An existing value is kept.
- **Paths.** Default config paths in `ui/app.py` resolve against the
  repository root, not the working directory. Relative paths in
  `config/post.yaml` (`styles`) resolve against the repository root too.
- **Worker init.** A worker folder counts as ready only after a successful
  init writes a marker file `.ready`. Without it the folder is emptied and
  the init runs again. Folders from before this change have a `data.db`
  and no marker, so they are initialised once more.
- **Claimed folders.** `ClipFinder` drops claimed folders that no longer
  exist and folders older than one hour by their name.
- **Viewer after `NO PHOTOS`.** With no current photo, a turn selects the
  newest photo for a clockwise turn and the oldest for a counterclockwise
  one.
- **`on_change`.** `CameraState` does not call `on_change` when `convert`
  gives `None`.

### Kept as known limitations

Photo timing, the recorder lock, the coordinator race, the shutdown delay
and the small viewer items stay as they are. They have not caused a problem
on the hardware, and the fixes would change working code paths. They are
listed under "Known limitations" in the root README.

### Open decisions

D-06 (reference sensor) is resolved: IMX477 on `cam0`. D-07 (back-pressure
when the writer cannot keep up) is moved to the hardware phase. cinepi-raw
stops the take when its RAM pool is full. The real write rate of the medium
has to be measured with the final storage.

## Consequences

A press without a medium does nothing visible except the status row. Before,
it also did nothing, but without a hint.

Starting the UI from another directory works.

Each develop worker runs the darktable init once more after the update.
