# M256 Thermal Studio - application specification (v1.0.0)

Production desktop application (Windows first, Linux compatible) for scientific work with
AMPBANK M256 thermograms: camera capture, database, import, ROI analysis, export.
Replaces the prototype `src/m256_gui.py` (tkinter). `src/M256_PC.py` stays as is.

## Decisions (author, 2026-12-12)
- GUI: **PySide6 / Qt** (QGraphicsView based).
- ROI shapes: **rectangle** and **polygon**; unlimited count per image.
- Import: only data that carries temperatures (matrix CSV, raw `.bin`, PNG exported by this app
  with its sidecar). A plain image (PNG/JPG without temperatures) is stored only as an
  **attachment** of an image record, never converted to temperatures.
- Measurement metadata (emissivity, reflected temperature, distance, ambient temperature, note,
  tags, timestamp) stored in DB; temperatures are **not** recomputed (camera delivers Celsius).

## Layout
```
config.yaml                 all tunable values (no magic numbers in code)
src/m256app/
  __init__.py, __main__.py  `python -m m256app` (run with src on sys.path / PYTHONPATH=src)
  version.py                __version__ = "1.0.0", APP_NAME = "M256 Thermal Studio"
  config.py                 load + validate config.yaml (fail loud on missing keys)
  frame.py                  move of src/m256_frame.py (open_camera, frame_to_celsius); delete the old file
  camera.py                 QThread grabbing frames -> signal(temps float32 192x256, raw ndarray)
  roi.py                    pure numpy: ROI model, masks, statistics (no Qt)
  palette.py                colorize(temps, cmap, vmin, vmax) + colorbar image (no Qt)
  db.py                     SQLite access (no Qt)
  importers.py              CSV / BIN / app-PNG / attachment import (no Qt)
  exporters.py              PNG/CSV/JSON export (no Qt)
  gui/main_window.py, gui/thermal_view.py, gui/roi_items.py, gui/panels.py, gui/about.py
tests/                      pytest; GUI tests with QT_QPA_PLATFORM=offscreen
run_app.bat / run_app.sh, run_tests.bat / run_tests.sh, requirements.txt (pinned, from venv)
```
Core modules (roi, palette, db, importers, exporters, frame) must not import Qt.

## Coordinates and ROI semantics
- Matrix shape (H, W) = (192, 256), row = y, col = x. Pixel (c, r) covers [c, c+1) x [r, r+1).
- ROI geometry stored in sensor pixel coordinates as floats (independent of zoom).
- A pixel belongs to an ROI iff its **center** (c+0.5, r+0.5) lies inside the shape
  (rectangle: half-open bounds; polygon: even-odd ray casting, vectorized numpy, no new deps).
- ROI with 0 pixels -> statistics are NaN and n_pixels = 0 (no exception).
- Rectangle stored as {x, y, w, h} (normalized so w, h >= 0); polygon as list of >= 3 points.

## ROI statistics (per ROI, per image)
n_pixels, area_px, min, max, mean, median, std (population, ddof=0), range, p05, p25, p75, p95,
IQR, sum, x/y of min, x/y of max (pixel col/row), bbox (x, y, w, h). All in degrees Celsius.
Also whole-image statistics with the same set (as a pseudo-ROI "FULL").
Stats are recomputed live while an ROI is moved/resized and on every live camera frame.

## Database (SQLite, path from config; `PRAGMA user_version` = schema version, migrations by version)
- `images`: id, name, created_at (ISO), captured_at, source ('camera'|'csv'|'bin'|'png'),
  source_path, height, width, temps BLOB (float32 C-order bytes), raw BLOB NULL,
  emissivity, reflected_temp_c, ambient_temp_c, distance_m, note, tags (comma separated),
  app_version.
- `rois`: id, image_id FK ON DELETE CASCADE, name, shape ('rect'|'polygon'), geometry JSON,
  color (#RRGGBB), created_at, updated_at.
- `attachments`: id, image_id FK ON DELETE CASCADE, filename, mime, data BLOB, created_at.
Stats are not stored (always computed from temps + geometry) but are exported.
Integrity: foreign_keys ON, writes in transactions; reading temps validates byte length = H*W*4.

## GUI
- Main window: left = image browser (DB list with thumbnail, name, date, tags; search filter;
  rename, delete with confirmation, multi-select for export); center = thermal view;
  right = tabs: ROI table (name, shape, n, min, max, mean, std, median... editable name/color,
  checkbox "selected for export"), Metadata editor, Display (palette, auto/manual range).
  Status bar: cursor pixel (x, y), temperature, zoom %.
- Thermal view (QGraphicsView): zoom by mouse wheel around the cursor, fit-to-window, 1:1,
  zoom in/out buttons + shortcuts (Ctrl+= / Ctrl+- / Ctrl+0); pan by middle mouse button,
  by Space+left drag, or Hand tool. Nearest-neighbour pixels (no smoothing).
- Crosshair + temperature label under the cursor (also in live mode).
- Tools: Select/Edit, Pan, Rectangle (drag), Polygon (click vertices, double-click or Enter
  closes, Esc cancels). ROI items: select, move by drag, resize via handles (rect: 8 handles;
  polygon: vertex drag, Insert vertex on edge double-click, delete vertex with right-click),
  Delete key removes selected ROIs, Ctrl+C/Ctrl+V duplicate ROIs (also onto another image),
  ROI label (name + mean) drawn next to the shape. Geometry clamped to image bounds.
- Live camera: Connect (index from config, editable), live view, Freeze, "Capture to DB"
  (stores temps + raw + current ROIs + metadata). ROIs drawn in live mode carry over to the capture.
- Display: colormaps from config (OpenCV names), auto range (min/max of image) or manual
  vmin/vmax, colorbar shown next to the view.
- Unsaved ROI/metadata changes are saved to DB on explicit Save (Ctrl+S) and auto-saved when
  switching images; window close asks if there are unsaved changes.
- Menu Help -> About: app name, version, Python/Qt/OpenCV/NumPy versions, credits
  (Les Wright PyThermalCamera, Ivan Gordeyev; Apache 2.0), DB path.

## Import (File -> Import, also drag & drop of files onto the window)
- Matrix CSV (comma separated, H x W floats, Celsius) -> new image (source 'csv').
- Raw `.bin` (197,632 bytes, MSMF layout) -> parsed by frame.frame_to_celsius, raw kept.
- PNG exported by this app -> its sidecar `<stem>.json` + `<stem>_matrix.csv` are imported
  (temps + ROIs + metadata). A PNG without a sidecar -> error message offering to attach it
  to the currently selected image as an attachment.
- Import of multiple files at once; per-file errors reported in one summary dialog.

## Export (File -> Export, for current image or for images multi-selected in the browser)
Into a chosen directory, per image `<id>_<safe_name>` prefix:
- `_matrix.csv` full temperature matrix (%.3f).
- `_view.png` image in the **displayed palette and range** at integer upscale from config,
  optional ROI overlay and colorbar (checkboxes in export dialog); also `_view_clean.png` without overlay if chosen.
- `_rois.csv` one row per selected ROI (+ FULL): image id/name, metadata, ROI name/shape/geometry
  and all statistics.
- `_roi_<name>_pixels.csv` optional: x, y, temperature of every pixel in the ROI.
- `.json` sidecar: metadata, ROI geometry, palette and range, app version (enables re-import).
- Summary `rois_all.csv` across all exported images.
- Raw `.bin` if available. Attachments exported as files.

## Quality requirements
- Fail loud: invalid config, wrong matrix shape, corrupted blob -> clear error, never silent fallback.
- All file and DB errors shown in dialogs, logged to `results/logs/m256app.log` (rotating).
- pytest coverage of all core modules; GUI smoke tests offscreen (load image, draw rect and
  polygon programmatically, move it, stats update, export, About dialog opens).
- Reference test: `data/samples/M256_raw_dump_20260512-225235.bin` parses to its CSV within 0.006 C.
  (The 224926 CSV was written by an old parser, start row 192 - do not use it as reference.)
