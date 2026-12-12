# ThermalM256

Tools for reading the **AMPBANK M256** USB thermal camera (256x192 sensor) on a
Windows PC, plus an Android/Java core and the original Raspberry Pi reader it is
based on.

## Repository layout

| Folder | Content |
|---|---|
| `src/m256app/` | M256 Thermal Studio application (see below). |
| `src/` | `M256_PC.py` - Windows PC reader (OpenCV): live thermal view, colormaps, blur/contrast, video recording, snapshot (PNG) and full temperature matrix export (CSV + raw frame dump). |
| `android/` | `M256ThermalCore.java` - Android/Java engine that parses one raw 386-row UVC frame into a 192x256 Celsius matrix, min/max/avg statistics and a visual bitmap; CSV/PNG export. |
| `original/` | `M256.py` - original Raspberry Pi reader (Ivan Gordeyev, based on Les Wright's PyThermalCamera), its Apache 2.0 `LICENSE` and the upstream archive. |
| `docs/` | `WINDOWS_ADAPTATION.md` - frame layout and temperature formula found on Windows (MSMF vs. DSHOW backends); `stavprojektu.md` - project status (Czech). |
| `data/samples/` | Example captures from 2026-05-12: temperature matrix (`*_matrix_*.csv`), raw frame (`*_raw_dump_*.bin`, 197,632 bytes) and snapshot (`*_snap_*.png`). |

## M256 Thermal Studio v1.1.0 (Windows / Linux)

Desktop application (PySide6 / Qt) for scientific work with M256 thermograms: live camera view,
SQLite image database, import, ROI analysis (rectangles and polygons, unlimited) and export.
Full manual: [docs/USER_GUIDE.md](docs/USER_GUIDE.md); specification: [docs/APP_SPEC.md](docs/APP_SPEC.md).

```bat
python -m venv venv
venv\Scripts\pip install -r requirements.txt
run_app.bat
run_tests.bat
```

(`run_app.sh` / `run_tests.sh` on Linux; the scripts use the project venv with `PYTHONPATH=src`.)
All tunable values are in `config.yaml` (every key is required).

**Features**

- Live camera view (index editable), Freeze, Capture to DB (temperatures + raw frame + ROIs + metadata).
- Image database with thumbnails, search, rename, delete, tags, note and measurement metadata
  (emissivity, reflected/ambient temperature, distance).
- Zoom (wheel, buttons), pan, nearest-neighbour pixels, crosshair with the temperature under the cursor.
- Rectangle and polygon ROIs: draw, move, resize, copy/paste (also to another image), live statistics
  (min, max, mean, median, std, percentiles, IQR, positions of min/max, ...) per ROI and for the whole image.
- Palettes and auto/manual temperature range with colorbar.
- Import of matrix CSV, raw `.bin`, PNG exported by the app (via its sidecar); plain images as attachments;
  drag and drop.
- Export / Send (Ctrl+E): scope = current image, images selected in the browser or all images; content =
  matrix CSV, ROI statistics CSV (all or only marked ROIs), per-ROI pixel CSV, PNG in the displayed palette,
  JSON sidecar, summary `rois_all.csv`, raw `.bin`, attachments; destination = directory, ZIP file,
  e-mail via the default mail client (Simple MAPI, Windows) or via SMTP (none / STARTTLS / SSL; the
  password is asked every time and never stored; size limit `email.max_attachment_mb`).
- Database menu (v1.1.0): verified online backup, restore with validation and automatic safety copy,
  open / new database (last and recent databases remembered in `results/user_settings.json`), database
  info; schema migration (v1 -> v2) with an automatic `<db>.pre_v1_<stamp>.sqlite` backup and rollback on error;
  databases from newer application versions are refused.
- Help: user guide in the application (F1), keyboard shortcuts, About (versions, DB schema versions, DB path,
  copy to clipboard).

**Shortcuts**

| Key | Action |
|---|---|
| Ctrl+O / Ctrl+E / Ctrl+S | Import / Export and send / Save |
| F1 | User guide |
| Ctrl+K, F, Ctrl+Enter | Connect camera, Freeze, Capture to DB |
| Ctrl+= / Ctrl+- / Ctrl+0 / Ctrl+1 | Zoom in / out / fit / 1:1 |
| V, H, R, P (view focused) | Select, Pan, Rectangle, Polygon tool |
| Space + drag, middle button | Pan |
| Enter / double-click, Esc | Close / cancel polygon |
| Delete, Ctrl+C, Ctrl+V, Ctrl+A (view focused) | Delete, copy, paste, select all ROIs |

**File formats.** Matrix CSV: 192 rows x 256 comma separated floats (deg C). Raw `.bin`: 197,632 bytes
(MSMF frame layout, see below). Export sidecar: `<id>_<name>.json` + `<id>_<name>_matrix.csv` next to the
`_view.png` (needed to re-import a PNG).

**Database** (SQLite, schema v2, versioned by `PRAGMA user_version`): `results/m256_thermal_studio.sqlite`
(`app.db_path` in `config.yaml`; the last used database wins, see the Database menu); backups in
`results/backups/`, ZIPs prepared for e-mail in `results/outbox/`, log in `results/logs/m256app.log`.
All of `results/` is git-ignored. Core logic without Qt: `db.py`, `settings.py`, `mailer.py`, `exporters.py`.

`src/m256app/frame.py` holds the camera/parsing code; `tests/test_frame.py` parses a stored raw dump and
compares it with its CSV.
Note: `data/samples/M256_matrix_20260512-224926.csv` was written by an older parser
(thermal data from row 192, i.e. including the 2 metadata rows); the `.bin` next to it is correct.

## Command-line reader (Windows)

```bat
python -m venv venv
venv\Scripts\pip install opencv-python numpy
venv\Scripts\python src\M256_PC.py
```

Set `FORCE_CAMERA_INDEX` at the top of `src/M256_PC.py` to your camera index
(or `None` for auto-detect). Output files are written to the current directory.

### Key bindings

| Key | Action |
|---|---|
| `a` / `z` | Increase / decrease blur |
| `s` / `x` | Contrast |
| `d` / `c` | Interpolated scale |
| `f` / `v` | Floating label threshold |
| `r` / `t` | Start / stop recording |
| `p` | Snapshot (PNG) |
| `k` | Save temperature matrix (CSV + raw dump) |
| `m` | Cycle colormaps |
| `h` | Toggle HUD |
| `ESC` | Exit |

## Frame format (summary)

The camera delivers 386 rows x 256 px x 2 bytes:

- rows 0-191: visual image (YUYV),
- rows 192-193: metadata (skipped),
- rows 194-385: thermal data, 16-bit little-endian, `T[C] = raw / 64 - 273.15`.

Details in [docs/WINDOWS_ADAPTATION.md](docs/WINDOWS_ADAPTATION.md).

## Credits and license

Based on [PyThermalCamera](https://github.com/leswright1977/PyThermalCamera) by
Les Wright and the Raspberry Pi M256 adaptation by Ivan Gordeyev, both under the
Apache License 2.0 (see `original/LICENSE`).

## Git upload

`git_push.bat ["commit message"]` - stages all changes, commits and pushes to
`origin` (https://github.com/MartinRaSt/ThermalM256).
