# M256 Thermal Studio - user guide

M256 Thermal Studio is a desktop application for AMPBANK M256 thermograms: live camera view,
a local image database, ROI analysis (rectangles and polygons), import, export and e-mail sending,
and database backup / restore.

Start it with `run_app.bat` (Windows) or `run_app.sh`. All tunable values (database path, zoom
limits, palettes, export upscale, ...) are in `config.yaml`; a missing key stops the application
with an error message.

## Window layout

- **Top: toolbar** with icons (hover for the name and shortcut): Import, Export / Send, Save;
  Select, Pan, Rectangle, Polygon; Zoom in, Zoom out, Fit, 1:1; Palette (same as the Display
  tab, synced); camera index, Connect camera,
  Freeze, Capture to DB; Copy, Paste, Delete ROIs; User guide. Icon size: `view.toolbar_icon_px`
  in `config.yaml`.
- **ROI outlines** have a dark halo so they stay visible on any palette
  (`view.roi_line_width_px`, `view.roi_halo_px`, `view.roi_halo_color`).
- **Left: image browser.** All images stored in the database with thumbnail, name, date and tags.
  Type in the search box to filter by name, tags or note. Click an image to open it. Select
  several images (Ctrl/Shift-click) and use the right-click menu to export or delete them.
  Right-click a single image to rename it.
- **Centre: thermal view** with a colorbar on its right.
- **Right: tabs.**
  - *ROIs*: table with the whole image (row FULL) and every ROI: N (pixel count), Min, Max, Mean,
    Std, Median. Edit the name by double-click, change the colour by double-clicking the colour
    cell, untick the first column to leave a ROI out of the export.
  - *Metadata*: name, capture time, emissivity, reflected and ambient temperature, distance,
    tags, note. Metadata are stored only; temperatures are never recomputed (the camera delivers
    degrees Celsius).
  - *Display*: palette, automatic range (image min/max) or manual range.
- **Status bar:** pixel coordinates and temperature under the cursor, and the zoom.

## Viewing

| Action | How |
|---|---|
| Zoom around the cursor | mouse wheel |
| Zoom in / out / fit / 1:1 | Ctrl+= / Ctrl+- / Ctrl+0 / Ctrl+1, or toolbar buttons |
| Pan | middle mouse button, Space + left drag, or the Pan tool (H) |
| Crosshair | move the cursor over the image; the temperature of the pixel is shown next to it (also in live mode) |

## ROIs

Tools (toolbar, or keys while the view has focus): Select/Edit (V), Pan (H), Rectangle (R),
Polygon (P). A drawing tool stays active until you pick another one.

- **Rectangle:** drag.
- **Polygon:** click the vertices; double-click or Enter closes it, Esc cancels, right-click
  removes the last vertex.
- **Select/Edit:** click to select (Ctrl-click adds), drag the body to move (all selected ROIs
  move together), drag the white handles to resize (rectangle: 8 handles; polygon: one per
  vertex). Double-click a polygon edge to insert a vertex; right-click a vertex handle to delete
  it (a polygon keeps at least 3 vertices).
- **Delete** removes the selected ROIs; **Ctrl+C / Ctrl+V** duplicate them (pasting onto another
  image keeps the position; on the same image the copy is offset). Ctrl+A selects all.
- ROI shapes are clamped to the image. A pixel belongs to a ROI if its centre lies inside the shape.
  The label next to a ROI shows its name and mean temperature; statistics update live while you
  edit and for every live camera frame.

Statistics per ROI (degrees Celsius): n_pixels, area_px, min, max, mean, median, std (population,
ddof=0), range, p05, p25, p75, p95, IQR, sum, position of min and max (pixel column/row), bounding
box. A ROI that contains no pixel has n_pixels = 0 and empty (NaN) statistics.

## Camera

Set the camera index in the toolbar and press **Connect camera** (Ctrl+K). Errors (camera not
found, stream stopped) are shown in a dialog. **Freeze** (F) holds the current frame.
**Capture to DB** (Ctrl+Enter) stores the temperatures, the raw frame, the current ROIs and the
metadata as a new image; the live view keeps running, so ROIs drawn in live mode carry over to
every capture. Opening a stored image disconnects the camera.

## Saving

ROI and metadata changes are saved with **Ctrl+S**. They are also saved automatically when you
switch to another image. When closing the window with unsaved changes, the application asks.
A frozen camera frame that is not yet in the database is saved by Ctrl+S (it becomes a new image).

## Import (File - Import, Ctrl+O, or drag and drop files onto the window)

| File | Result |
|---|---|
| Matrix CSV (192 rows x 256 comma separated values, deg C) | new image (source csv) |
| Raw `.bin` (197,632 bytes) | new image with the raw frame kept (source bin) |
| PNG exported by this application | new image from its sidecar files (temperatures, ROIs, metadata) |
| PNG/JPG without sidecar | has no temperatures; you are offered to attach it to the current image as an attachment |

Several files can be imported at once; problems are listed in one summary dialog.
To import an exported PNG, keep `<id>_<name>.json` and `<id>_<name>_matrix.csv` next to it.

## Export and send (File - Export / Send, Ctrl+E, or right-click in the browser)

The dialog has three parts.

**What to export (scope).** The current image, the images selected in the browser, or all images
in the database (the number of images is shown; empty scopes are disabled).

**Content.** Tick what you need:

- temperature matrix CSV (`_matrix.csv`, deg C, 3 decimals)
- ROI statistics CSV (`_rois.csv`: one row per ROI plus FULL, metadata, geometry, all statistics);
  "only ROIs marked in the ROI table" leaves out ROIs whose first-column box is unticked (this
  applies to the image currently open; other images export all their stored ROIs)
- per-ROI pixel CSV (`_roi_<name>_pixels.csv`: x, y, temperature of every pixel)
- PNG in the displayed palette and range (`_view.png` with ROI overlay, optionally `_view_clean.png`
  without overlay, with or without colorbar; integer upscale from `config.yaml`)
- JSON sidecar (`.json`: metadata, ROI geometry, palette and range, application version; needed to
  re-import a PNG)
- summary `rois_all.csv` with the ROI rows of all exported images
- raw `.bin` frames and attachments (`_attachment_<file>`), if stored

Files are named `<id>_<name>...`. At least one content option is required.

**Destination.**

1. *Save to directory* - the files are written into a directory.
2. *Save as ZIP file* - the same files in one ZIP archive.
3. *E-mail via default mail client (Simple MAPI, Windows only)* - the compose window of your
   default mail program (Outlook, Thunderbird, ...) opens with the ZIP attached; you add recipients
   and send it yourself. If no MAPI-capable client is installed an error explains it (use SMTP or
   save the ZIP instead). The ZIP stays in the outbox folder (`email.outbox_dir`) because the mail
   program reads it after the dialog closes. The option is disabled on Linux.
4. *E-mail via SMTP* - a second dialog asks for To (several addresses separated by commas),
   Subject, Body (prefilled with image names, ROI count and application version) and the SMTP
   server: host, security (none / starttls / ssl), port (a default is suggested for each mode),
   username (empty = no login) and sender address. These settings (not the password) are remembered in
   `results/user_settings.json`. **The password is asked every time and is never stored or logged.**
   The ZIP size limit is `email.max_attachment_mb` in `config.yaml`; a larger ZIP is refused with
   advice to save to disk instead. Sending runs in the background with a busy indicator; any
   server or network error is shown in a dialog.

## Database management (menu Database)

All data live in one SQLite file. The file used at the next start is the one you used last
(remembered in `results/user_settings.json`); `app.db_path` in `config.yaml` is used when nothing is
remembered or the remembered file is gone (a warning says so).

- **Backup...** writes a consistent copy while the application is open (SQLite online backup).
  Default name `m256_backup_<YYYYmmdd-HHMMSS>.sqlite` in `database.backup_dir`. The copy is verified
  immediately (integrity check and the same number of images, ROIs and attachments as the source);
  a failed verification is an error and no file is left behind. Pending edits are saved first.
- **Restore from backup...** checks the chosen file first (it must be a healthy SQLite file with the
  M256 tables and a schema not newer than the application), shows the counts in the current database
  and in the backup, and asks for confirmation. Before anything is replaced the current database is
  copied to `m256_before_restore_<stamp>.sqlite` in the backup directory (safety copy). A corrupt, foreign or
  newer-schema file is refused and nothing changes.
- **Open database...** and **New database...** switch the working file (File - Recent databases lists
  the last ones). Unsaved changes of the open image are saved first, an unsaved frozen camera frame
  asks what to do; cancel keeps everything as it was. Opening a file that is not an M256 database, or
  a database from a newer application version, is refused. New refuses to overwrite an existing file.
- **Database info...** shows path, file size, schema version, number of images, ROIs and attachments,
  SQLite version and the time of the last backup.

**Schema migration.** The database schema is versioned (application 1.1.0 uses schema v2; v2 adds a small
`meta` table). Opening an older database first writes an automatic backup `<name>.pre_v<old>_<stamp>.sqlite`
next to it, then upgrades it in a single transaction; if anything fails the transaction is rolled back and
the original stays untouched. Your data are never changed by the upgrade except for the added table.

## Help (menu Help)

- **User guide (F1)** shows this document in a window.
- **Keyboard shortcuts** lists all shortcuts of the application.
- **About** shows the application version, the database schema version supported by the application
  and of the open database, the full path of the open database, Python / Qt / OpenCV / NumPy / SQLite
  versions, credits and license. "Copy to clipboard" copies this text for bug reports.

## Files

- Database (SQLite): `results/m256_thermal_studio.sqlite` by default (`app.db_path`); the last used
  file is remembered in `results/user_settings.json` (also recent databases and SMTP settings without password).
- Backups and safety copies: `results/backups/` (`database.backup_dir`).
- ZIPs prepared for e-mail: `results/outbox/` (`email.outbox_dir`); delete old ones when you like.
- Log: `results/logs/m256app.log` (rotating). All error dialogs are also logged here.
