# M256 Thermal Studio - user guide

M256 Thermal Studio is a desktop application for AMPBANK M256 thermograms: live camera view,
a local image database, ROI analysis (rectangles and polygons), import and export.

Start it with `run_app.bat` (Windows) or `run_app.sh`. All tunable values (database path, zoom
limits, palettes, export upscale, ...) are in `config.yaml`; a missing key stops the application
with an error message.

## Window layout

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

## Export (File - Export, Ctrl+E, or right-click in the browser)

Choose a directory and options (ROI overlay PNG, additional PNG without overlay, colorbar,
per-ROI pixel CSVs). For every image `<id>_<name>` the following files are written:

- `_matrix.csv` - full temperature matrix (deg C, 3 decimals)
- `_view.png` / `_view_clean.png` - image in the displayed palette and range, integer upscale from `config.yaml`
- `_rois.csv` - one row per exported ROI plus FULL: metadata, geometry and all statistics
- `_roi_<name>_pixels.csv` - x, y, temperature of every pixel of a ROI (optional)
- `.json` - sidecar: metadata, ROI geometry, palette and range, application version
- `.bin` - raw frame, if stored; `_attachment_<file>` - attachments

Also `rois_all.csv` with the ROI rows of all exported images.

## Files

- Database (SQLite): `results/m256_thermal_studio.sqlite` (see `app.db_path` in `config.yaml`).
  Back it up by copying the file while the application is closed.
- Log: `results/logs/m256app.log` (rotating). All error dialogs are also logged here.
