# Architecture decision records

One numbered file per decision, written before the code that implements it.
Format: `NNNN-short-title.md`.

State the context, the options considered, the choice and the reason. A
decision that turns out wrong gets a new record superseding the old one
rather than an edit.

| Id | Title |
| -- | ----- |
| [0001](0001-config-format.md) | YAML for configuration files |
| [0002](0002-encoder-decoding.md) | Decode encoder detents per excursion from rest |
| [0003](0003-menu-app-wiring.md) | Menu app wiring and control pins |
| [0004](0004-display-render-thread.md) | Render the OLED on its own thread |
| [0005](0005-menu-typography.md) | Small font, inverted selection, menu-only parameters |
| [0006](0006-controls-schema.md) | Generic devices and bindings in controls.yaml |
| [0007](0007-record-trigger.md) | Record trigger for photo and video |
| [0008](0008-private-test-redis.md) | A private Redis server for the tests |
| [0009](0009-restore-last-values.md) | Restore the last values when the camera starts |
| [0010](0010-white-balance-kelvin.md) | White balance in Kelvin through colour gains |
| [0011](0011-photo-development.md) | Develop photos to JPEG with darktable in a background queue |
| [0012](0012-presets-and-noise.md) | Presets instead of looks, and chroma noise reduction |
| [0013](0013-jpeg-viewer.md) | JPEG viewer on the HDMI display |
| [0014](0014-cleanup-before-hardware.md) | Cleanup before the hardware phase |
| [0015](0015-install-script.md) | Reproducible install script |

Open decisions carried over from the project plan:

| Id | Question |
| -- | -------- |
| D-07 | Back-pressure policy when the writer cannot keep up. Moved to the hardware phase, see [0014](0014-cleanup-before-hardware.md) |

Resolved: D-06 in [0014](0014-cleanup-before-hardware.md) (IMX477 on `cam0`), D-08 in [0001-config-format.md](0001-config-format.md), D-02 in
[0006-controls-schema.md](0006-controls-schema.md).

Known gaps in `config/parameters.yaml`:

- Shutter angle and shutter speed are coupled in cinepi-raw
  (`shutter_s = 1 / (fps * 360 / shutter_a)`). Changing FPS changes the
  exposure time, so the menu has to recompute what it shows.
