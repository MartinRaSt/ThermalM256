"""Export of images, ROI statistics and sidecars (no Qt)."""

import csv
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import palette
from .db import META_FIELDS
from .importers import SIDECAR_SCHEMA
from .mailer import zip_directory
from .roi import STAT_KEYS, full_stats, roi_stats
from .version import APP_NAME, __version__

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_META_COLS = ("captured_at", "emissivity", "reflected_temp_c", "ambient_temp_c", "distance_m",
              "note", "tags")
ROI_COLUMNS = ("image_id", "image_name", *_META_COLS, "roi_name", "shape", "geometry", "color",
               *STAT_KEYS)
FULL_NAME = "FULL"
# Fixed drawing geometry of the exported PNG (px); sizes that users may want to tune are in config.
_OUTLINE_EXTRA_PX = 2       # extra thickness of the dark text outline
_LABEL_PAD_PX = 2           # gap between ROI label baseline and the shape top
_LABEL_HEIGHT_PX = 10       # label offset so text does not leave the image at the top edge
_TICK_LEN_PX = 4            # colorbar tick mark length
_TICK_TEXT_DY_PX = 5        # vertical centering of tick labels
_TICK_TEXT_DX_PX = 4        # gap between colorbar and tick labels
_TICK_MARGIN_PX = 3         # keep tick labels inside the canvas


def safe_name(name):
    """File-system safe version of a user-visible name."""
    return _UNSAFE.sub("_", name).strip("._") or "unnamed"


@dataclass
class Display:
    """Palette and value range used for exported views (vmin/vmax already resolved)."""
    cmap_name: str
    cmap_constant: str
    vmin: float
    vmax: float


@dataclass
class ExportOptions:
    overlay: bool = True        # write _view.png with ROI overlay
    clean: bool = False         # additionally write _view_clean.png without overlay
    colorbar: bool = True       # add a colorbar to the PNGs
    pixels: bool = False        # write per-ROI pixel CSVs
    matrix: bool = True         # full temperature matrix CSV per image
    rois_csv: bool = True       # ROI statistics CSV per image
    sidecar: bool = True        # JSON sidecar per image (enables re-import)
    summary: bool = True        # rois_all.csv over all exported images
    extras: bool = True         # raw .bin frames and attachments
    only_marked: bool = True    # ROIs unticked in the ROI table (current image) are left out


@dataclass
class ExportItem:
    record: object              # db.ImageRecord (must have an id)
    rois: list                  # Roi objects to export (already filtered)
    attachments: list           # rows/objects with filename and data
    display: Display            # palette and range of this image


def prefix_for(record):
    if record.id is None:
        raise ValueError("Only images stored in the database can be exported")
    return f"{record.id}_{safe_name(record.name)}"


def _hex_rgb(color):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def render_view(temps, display, rois, overlay, colorbar, cfg):
    """Render the displayed palette/range at integer upscale; returns BGR uint8 ready for imwrite."""
    up, h, w = cfg["upscale"], *temps.shape
    cmap = palette.colormap_code(display.cmap_constant)
    img = cv2.resize(palette.colorize(temps, cmap, display.vmin, display.vmax), (w * up, h * up),
                     interpolation=cv2.INTER_NEAREST)
    if overlay:
        for roi in rois:
            col = _hex_rgb(roi.color)
            if roi.shape.kind == "rect":
                x, y, rw, rh = roi.shape.bbox()
                pts = np.array([[x, y], [x + rw, y], [x + rw, y + rh], [x, y + rh]])
            else:
                pts = roi.shape.points
            pts = np.rint(pts * up).astype(np.int32)
            cv2.polylines(img, [pts], True, col, cfg["line_px"], cv2.LINE_AA)
            mean = roi_stats(temps, roi)["mean"]
            label = f"{roi.name} {mean:.1f}" if np.isfinite(mean) else roi.name
            org = (int(pts[:, 0].min()),
                   max(int(pts[:, 1].min()) - cfg["line_px"] - _LABEL_PAD_PX, 0) + _LABEL_HEIGHT_PX)
            for color, thick in (((0, 0, 0), cfg["line_px"] + _OUTLINE_EXTRA_PX),
                                 (col, max(cfg["line_px"] - 1, 1))):
                cv2.putText(img, label, org, cv2.FONT_HERSHEY_SIMPLEX, cfg["font_scale"], color,
                            thick, cv2.LINE_AA)
    if colorbar:
        gap, bar_w, lab_w = cfg["colorbar_gap_px"], cfg["colorbar_width_px"], cfg["colorbar_label_px"]
        canvas = np.zeros((h * up, w * up + gap + bar_w + lab_w, 3), np.uint8)
        canvas[:, :w * up] = img
        x0 = w * up + gap
        canvas[:, x0:x0 + bar_w] = palette.colorbar_image(cmap, h * up, bar_w)
        ticks = palette.tick_values(display.vmin, display.vmax, cfg["colorbar_ticks"])
        for i, val in enumerate(ticks):
            y = int(round(i * (h * up - 1) / (len(ticks) - 1)))
            cv2.line(canvas, (x0 + bar_w - _TICK_LEN_PX, y), (x0 + bar_w, y), (255, 255, 255), 1)
            ty = min(max(y + _TICK_TEXT_DY_PX, _LABEL_HEIGHT_PX), h * up - _TICK_MARGIN_PX)
            cv2.putText(canvas, f"{val:.1f}", (x0 + bar_w + _TICK_TEXT_DX_PX, ty), cv2.FONT_HERSHEY_SIMPLEX,
                        cfg["font_scale"], (255, 255, 255), 1, cv2.LINE_AA)
        img = canvas
    return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)


def roi_rows(record, rois):
    """One dict per ROI plus the whole image ('FULL'), keys = ROI_COLUMNS."""
    base = {"image_id": record.id, "image_name": record.name,
            **{k: getattr(record, k) for k in _META_COLS}}
    rows = [{**base, "roi_name": FULL_NAME, "shape": "full", "geometry": "", "color": "",
             **full_stats(record.temps)}]
    for roi in rois:
        rows.append({**base, "roi_name": roi.name, "shape": roi.shape.kind,
                     "geometry": json.dumps(roi.shape.to_geometry()), "color": roi.color,
                     **roi_stats(record.temps, roi)})
    return rows


def _fmt(value, float_fmt):
    if value is None:
        return ""
    if float_fmt and isinstance(value, (float, np.floating)):   # float_fmt None: keep full precision
        return float_fmt % value
    return value


def write_rows_csv(path, rows, float_fmt):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(ROI_COLUMNS)
        for row in rows:
            wr.writerow([_fmt(row[c], None if c in _META_COLS else float_fmt) for c in ROI_COLUMNS])


def sidecar_dict(record, rois, display):
    """JSON document enabling re-import of an exported image."""
    return {"schema": SIDECAR_SCHEMA, "app": APP_NAME, "app_version": __version__,
            "image": {"id": record.id, "source": record.source, **record.metadata()},
            "rois": [{"name": r.name, "shape": r.shape.kind, "geometry": r.shape.to_geometry(),
                      "color": r.color} for r in rois],
            "display": {"colormap": display.cmap_name, "vmin": display.vmin, "vmax": display.vmax}}


def export_item(item, options, cfg, out_dir):
    """Export one image; returns (list of written Paths, ROI stat rows)."""
    rec, display, out_dir = item.record, item.display, Path(out_dir)
    pre = out_dir / prefix_for(rec)
    written = []

    def path(suffix):
        p = pre.with_name(pre.name + suffix)
        written.append(p)
        return p

    if options.matrix:
        np.savetxt(path("_matrix.csv"), rec.temps, delimiter=",", fmt=cfg["matrix_float_format"])
    if options.overlay:
        cv2.imwrite(str(path("_view.png")), render_view(rec.temps, display, item.rois, True,
                                                        options.colorbar, cfg))
    if options.clean:
        cv2.imwrite(str(path("_view_clean.png")), render_view(rec.temps, display, [], False,
                                                              options.colorbar, cfg))
    rows = roi_rows(rec, item.rois)
    if options.rois_csv:
        write_rows_csv(path("_rois.csv"), rows, cfg["csv_float_format"])
    if options.pixels:
        used = set()
        for roi in item.rois:
            stem = safe_name(roi.name)
            while stem in used:
                stem += "_dup"
            used.add(stem)
            ys, xs = np.nonzero(roi.shape.mask(*rec.temps.shape))
            with open(path(f"_roi_{stem}_pixels.csv"), "w", newline="", encoding="utf-8") as fh:
                wr = csv.writer(fh)
                wr.writerow(("x", "y", "temperature_c"))
                for x, y in zip(xs, ys):
                    wr.writerow((int(x), int(y), cfg["matrix_float_format"] % rec.temps[y, x]))
    if options.sidecar:
        path(".json").write_text(json.dumps(sidecar_dict(rec, item.rois, display), indent=2),
                                 encoding="utf-8")
    if options.extras:
        if rec.raw is not None:
            path(".bin").write_bytes(rec.raw)
        for att in item.attachments:
            path(f"_attachment_{safe_name(att['filename'])}").write_bytes(att["data"])
    return written, rows


def collect_items(db, ids, display_for, only_marked, current=None):
    """ExportItems for stored image `ids`.

    display_for(temps) -> Display. `current` = (image_id, rois) of the image being edited: its in-memory
    ROI list is used (filtered by their export flag when `only_marked`); other images use their stored ROIs.
    """
    items = []
    for iid in ids:
        rec = db.get_image(iid)
        if current is not None and current[0] == iid:
            rois = [r for r in current[1] if r.export or not only_marked]
        else:
            rois = db.list_rois(iid)
        items.append(ExportItem(rec, rois, db.list_attachments(iid), display_for(rec.temps)))
    return items


def export_items(items, options, cfg, out_dir):
    """Export several images plus the summary `rois_all.csv`; returns all written Paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written, all_rows = [], []
    for item in items:
        files, rows = export_item(item, options, cfg, out_dir)
        written += files
        all_rows += rows
    if options.summary:
        summary = out_dir / "rois_all.csv"
        write_rows_csv(summary, all_rows, cfg["csv_float_format"])
        written.append(summary)
    if not written:
        raise ValueError("Nothing selected for export: choose at least one image and one content option")
    return written


def export_zip(items, options, cfg, zip_path):
    """Same content as export_items, packed into one ZIP file (staged in a temporary directory)."""
    with tempfile.TemporaryDirectory() as tmp:
        files = export_items(items, options, cfg, tmp)
        zip_directory(tmp, zip_path)
    return Path(zip_path), len(files)
