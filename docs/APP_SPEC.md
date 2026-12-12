# M256 Thermal Studio - application specification (v1.0.0, extended by the v1.1.0 addendum at the end)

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

## Addendum v1.1.0 (author, 2026-12-12)

### Database management (menu Database)
- **Backup**: File dialog for target; uses the SQLite online backup API (`sqlite3.Connection.backup`),
  consistent even while the app is open; default name `m256_backup_<YYYYmmdd-HHMMSS>.sqlite` in
  `database.backup_dir` (config). After writing, the backup is verified (`PRAGMA integrity_check` = ok,
  same image/ROI/attachment counts as the source) - failure is an error, not a warning.
- **Restore**: choose a backup file; validate it first (is SQLite, integrity ok, has our tables,
  schema version <= app schema version); confirmation dialog shows counts in the current DB and in the
  backup; before replacing, the current DB is automatically backed up (safety copy); restore via the
  backup API into the current path; then migrate if older and reload the GUI.
- **Open / New database**: switch the working DB file at runtime (unsaved changes are saved or the
  user is asked first; nothing is lost). New = empty DB with current schema. The last used DB path is
  remembered in a small user settings file `results/user_settings.json` (path from config) and has
  priority over `app.db_path`; File menu shows a list of recent databases (count from config).
- **Schema migration without data loss**: on opening a DB with an older `user_version`, make an
  automatic backup `<db>.pre_v<old>_<stamp>.sqlite` first, then run migrations step by step
  (v1->v2->...) each in one transaction; on any error roll back and keep the original untouched.
  A DB with a newer schema than the app is refused (fail loud, clear message). Test with a v1 DB fixture.
- **Database info** dialog: path, file size, schema version, counts (images, ROIs, attachments),
  SQLite version, last backup time (stored in a `meta` key/value table - this is the v2 migration).

### About and help
- About: app name and version, **DB schema version supported by the app and of the open DB**,
  **full path of the open DB**, Python/Qt/OpenCV/NumPy/SQLite versions, credits, license. Button
  "Copy to clipboard" (for bug reports).
- Help -> User guide (F1): in-app window rendering `docs/USER_GUIDE.md` (QTextBrowser.setMarkdown);
  the guide must be updated to cover all features incl. v1.1.0. Help -> Keyboard shortcuts.

### Temperature table export and sending (menu File -> Export / Send)
- Scope: **current image**, **images selected in the browser**, or **all images in the DB**.
- Content checkboxes: full temperature matrix CSV per image, ROI statistics CSV (all ROIs or only
  ROIs marked for export), per-ROI pixel CSV, PNG in displayed palette, JSON sidecar, summary
  `rois_all.csv`. Reuse exporters.py; no duplicated export logic.
- Destination:
  1. **Save to disk** (directory, or a single ZIP file).
  2. **E-mail via Simple MAPI** (Windows): opens the default mail client compose window with the
     ZIP attached (ctypes `MAPISendMail` from `mapi32.dll`, flags MAPI_DIALOG | MAPI_LOGON_UI);
     clear error if no MAPI client is installed; disabled on non-Windows.
  3. **E-mail via SMTP**: dialog with To (multiple, comma separated, validated), Subject, Body
     (prefilled with a summary: image names, ROI count, app version); SMTP settings host, port,
     security (none / STARTTLS / SSL), username, sender address - stored in user settings;
     **password is never stored** (asked each time). Attachment = ZIP. Size limit from config
     (`email.max_attachment_mb`), exceeding it is an error with an advice to save to disk.
     Sending runs in a worker thread with progress/busy indicator; errors shown in a dialog.
- Email core logic (building the message, zipping, MAPI structures) in a Qt-free module `mailer.py`;
  tests: message building, ZIP content, SMTP send to a local test server (stdlib only, e.g. a
  minimal socket-based SMTP stub in the test), MAPI wrapper tested with a mocked DLL call.

### Version
- App version 1.1.0, DB schema version 2.
