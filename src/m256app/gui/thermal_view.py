"""QGraphicsView showing one thermal image with ROIs, crosshair, zoom and pan."""

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsView, QWidget)
from PySide6.QtGui import QPainterPath

from .. import palette
from ..roi import Polygon, Rect
from .roi_items import RoiItem

TOOLS = ("select", "pan", "rect", "polygon")
_CURSORS = {"select": Qt.ArrowCursor, "pan": Qt.OpenHandCursor, "rect": Qt.CrossCursor,
            "polygon": Qt.CrossCursor}
Z_PREVIEW = 20
WHEEL_NOTCH = 120.0            # QWheelEvent angleDelta units per notch
COLORBAR_BAR_PX = 16           # width of the gradient strip inside the colorbar widget
COLORBAR_MARGIN_PX = 6


class ThermalView(QGraphicsView):
    cursorMoved = Signal(object)        # (col, row, temp) or None
    zoomChanged = Signal(float)         # screen px per sensor px
    roiDrawn = Signal(object)           # new Shape
    roiEdited = Signal(object)          # Roi whose geometry changed
    roiSelectionChanged = Signal(list)  # selected Roi objects

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg, self.vcfg = cfg, cfg["view"]
        self.tool = "select"
        self.temps = None
        self._items = {}                # Roi -> RoiItem
        self._cursor_vp = None          # cursor position in viewport coords
        self._pan_last = None
        self._space = False
        self._rect_origin = None
        self._rubber = None
        self._poly_pts = []
        self._preview = None
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._pix = QGraphicsPixmapItem()
        self._pix.setTransformationMode(Qt.FastTransformation)   # nearest neighbour, no smoothing
        self._scene.addItem(self._pix)
        self._scene.selectionChanged.connect(self._emit_selection)
        self.setBackgroundBrush(QBrush(QColor(self.vcfg["background"])))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(False)       # drops are handled by the main window
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setDragMode(QGraphicsView.NoDrag)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)   # crosshair is drawn in the foreground
        self._font = QFont()
        self._font.setPointSize(self.vcfg["crosshair_label_pt"])
        self._font.setBold(True)

    # --- image ---
    def has_image(self):
        return self.temps is not None

    def set_frame(self, rgb, temps, reset_zoom=False):
        """Show an RGB uint8 image; `temps` is the matching temperature matrix (same shape)."""
        h, w = temps.shape
        first = self.temps is None or self.temps.shape != temps.shape
        self.temps = temps
        qimg = QImage(np.ascontiguousarray(rgb).data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self._pix.setPixmap(QPixmap.fromImage(qimg))
        self._scene.setSceneRect(QRectF(0, 0, w, h))
        if first or reset_zoom:
            self.set_zoom(self.cfg["display"]["initial_scale"])
            self.centerOn(w / 2.0, h / 2.0)
        self._emit_cursor()
        self.viewport().update()

    def clear_image(self):
        self.temps = None
        self._pix.setPixmap(QPixmap())
        self.set_rois([])
        self._cursor_vp = None
        self.cursorMoved.emit(None)

    # --- zoom ---
    def zoom(self):
        return self.transform().m11()

    def set_zoom(self, value):
        value = min(max(value, self.vcfg["zoom_min"]), self.vcfg["zoom_max"])
        self.resetTransform()
        self.scale(value, value)
        self.zoomChanged.emit(self.zoom())

    def zoom_by(self, factor, under_mouse=False):
        target = min(max(self.zoom() * factor, self.vcfg["zoom_min"]), self.vcfg["zoom_max"])
        anchor = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse if under_mouse
                                     else QGraphicsView.AnchorViewCenter)
        self.scale(target / self.zoom(), target / self.zoom())
        self.setTransformationAnchor(anchor)
        self.zoomChanged.emit(self.zoom())

    def zoom_in(self):
        self.zoom_by(self.vcfg["zoom_step"])

    def zoom_out(self):
        self.zoom_by(1.0 / self.vcfg["zoom_step"])

    def one_to_one(self):
        self.set_zoom(1.0)

    def fit(self):
        if self.has_image():
            self.fitInView(self._pix, Qt.KeepAspectRatio)
            self.set_zoom(self.zoom())    # apply zoom limits and notify

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / WHEEL_NOTCH
        if steps:
            self.zoom_by(self.vcfg["zoom_step"] ** steps, under_mouse=True)
        event.accept()

    # --- tools ---
    def set_tool(self, tool):
        if tool not in TOOLS:
            raise ValueError(f"Unknown tool '{tool}'")
        self._cancel_drawing()
        self.tool = tool
        self.viewport().setCursor(_CURSORS[tool])

    def _cancel_drawing(self):
        for item in (self._rubber, self._preview):
            if item is not None:
                self._scene.removeItem(item)
        self._rubber = self._preview = self._rect_origin = None
        self._poly_pts = []

    def _clamp_scene(self, pos):
        h, w = self.temps.shape
        return QPointF(min(max(pos.x(), 0.0), w), min(max(pos.y(), 0.0), h))

    def _scene_pos(self, event):
        return self.mapToScene(event.position().toPoint())

    def _is_pan_event(self, event):
        return event.button() == Qt.MiddleButton or (
            event.button() == Qt.LeftButton and (self._space or self.tool == "pan"))

    # --- mouse ---
    def mousePressEvent(self, event):
        self.setFocus()
        if self._is_pan_event(event):
            self._pan_last = event.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        if not self.has_image():
            return
        if self.tool == "select":
            super().mousePressEvent(event)
        elif event.button() == Qt.LeftButton and self.tool == "rect":
            self._rect_origin = self._clamp_scene(self._scene_pos(event))
            self._rubber = QGraphicsRectItem()
            self._rubber.setPen(self._preview_pen())
            self._rubber.setZValue(Z_PREVIEW)
            self._scene.addItem(self._rubber)
        elif self.tool == "polygon":
            if event.button() == Qt.LeftButton:
                self._poly_pts.append(self._clamp_scene(self._scene_pos(event)))
                self._update_preview(self._poly_pts[-1])
            elif event.button() == Qt.RightButton and self._poly_pts:
                self._poly_pts.pop()          # undo the last vertex
                self._update_preview(self._clamp_scene(self._scene_pos(event)))

    def mouseMoveEvent(self, event):
        self._cursor_vp = event.position().toPoint()
        if self._pan_last is not None:
            d = event.position() - self._pan_last
            self._pan_last = event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - round(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - round(d.y()))
        elif self.has_image():
            pos = self._clamp_scene(self._scene_pos(event))
            if self._rubber is not None:
                self._rubber.setRect(QRectF(self._rect_origin, pos).normalized())
            elif self._poly_pts:
                self._update_preview(pos)
            elif self.tool == "select":
                super().mouseMoveEvent(event)
        self._emit_cursor()
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if self._pan_last is not None and event.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._pan_last = None
            self.viewport().setCursor(Qt.OpenHandCursor if self._space or self.tool == "pan"
                                      else _CURSORS[self.tool])
            event.accept()
            return
        if self._rubber is not None and event.button() == Qt.LeftButton:
            end = self._clamp_scene(self._scene_pos(event))
            shape = Rect.from_corners(self._rect_origin.x(), self._rect_origin.y(), end.x(), end.y())
            self._cancel_drawing()
            if min(shape.w, shape.h) >= self.vcfg["min_roi_size_px"]:
                self.roiDrawn.emit(shape)
            return
        if self.tool == "select" and self.has_image():
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.tool == "polygon" and event.button() == Qt.LeftButton:
            self._finish_polygon()
            event.accept()
        elif self.tool == "select":
            super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event):
        self._cursor_vp = None
        self._emit_cursor()
        self.viewport().update()
        super().leaveEvent(event)

    # --- keyboard ---
    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Space and not event.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.OpenHandCursor)
        elif key in (Qt.Key_Return, Qt.Key_Enter) and self.tool == "polygon":
            self._finish_polygon()
        elif key == Qt.Key_Escape:
            self._cancel_drawing()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space = False
            self.viewport().setCursor(_CURSORS[self.tool])
        super().keyReleaseEvent(event)

    # --- polygon drawing ---
    def _preview_pen(self):
        pen = QPen(QColor(self.vcfg["crosshair_color"]), self.vcfg["roi_line_width_px"], Qt.DashLine)
        pen.setCosmetic(True)
        return pen

    def _update_preview(self, cursor_pos):
        if self._preview is None:
            self._preview = QGraphicsPathItem()
            self._preview.setPen(self._preview_pen())
            self._preview.setZValue(Z_PREVIEW)
            self._scene.addItem(self._preview)
        path = QPainterPath()
        if self._poly_pts:
            path.moveTo(self._poly_pts[0])
            for p in self._poly_pts[1:]:
                path.lineTo(p)
            path.lineTo(cursor_pos)
        self._preview.setPath(path)

    def _finish_polygon(self):
        pts = [(p.x(), p.y()) for p in self._poly_pts]
        self._cancel_drawing()
        if len(pts) >= 3:
            self.roiDrawn.emit(Polygon(pts))

    # --- ROI items ---
    def set_rois(self, rois):
        for item in self._items.values():
            self._scene.removeItem(item)
        self._items = {}
        for roi in rois:
            self.add_roi(roi)

    def add_roi(self, roi):
        h, w = self.temps.shape
        item = RoiItem(roi, (w, h), self.vcfg, self.roiEdited.emit)
        self._scene.addItem(item)
        self._items[roi] = item

    def remove_rois(self, rois):
        for roi in rois:
            self._scene.removeItem(self._items.pop(roi))

    def refresh_roi_style(self, roi):
        self._items[roi].apply_style()

    def set_labels(self, labels):
        """labels: dict Roi -> text."""
        for roi, text in labels.items():
            self._items[roi].set_label(text)

    def selected_rois(self):
        return [i.roi for i in self._items.values() if i.isSelected()]

    def select_rois(self, rois):
        wanted = set(rois)
        self._scene.blockSignals(True)
        for roi, item in self._items.items():
            item.setSelected(roi in wanted)
        self._scene.blockSignals(False)

    def select_all(self):
        for item in self._items.values():
            item.setSelected(True)

    def _emit_selection(self):
        self.roiSelectionChanged.emit(self.selected_rois())

    def item_for(self, roi):
        return self._items[roi]

    # --- crosshair ---
    def _pixel_under_cursor(self):
        if self._cursor_vp is None or self.temps is None:
            return None
        p = self.mapToScene(self._cursor_vp)
        h, w = self.temps.shape
        col, row = math.floor(p.x()), math.floor(p.y())
        if 0 <= col < w and 0 <= row < h:
            return col, row, float(self.temps[row, col])
        return None

    def _emit_cursor(self):
        self.cursorMoved.emit(self._pixel_under_cursor())

    def drawForeground(self, painter, rect):
        px = self._pixel_under_cursor()
        if px is None:
            return
        col, row, temp = px
        painter.save()
        painter.resetTransform()                    # viewport (screen) coordinates
        painter.setRenderHint(QPainter.Antialiasing, False)
        c = self._cursor_vp
        arm = self.vcfg["crosshair_arm_px"]
        color = QColor(self.vcfg["crosshair_color"])
        for pen in (QPen(QColor(0, 0, 0), 3), QPen(color, 1)):     # dark halo + light line: visible on any palette
            painter.setPen(pen)
            painter.drawLine(c.x() - arm, c.y(), c.x() + arm, c.y())
            painter.drawLine(c.x(), c.y() - arm, c.x(), c.y() + arm)
        painter.setFont(self._font)
        text = f"{temp:.1f} C"
        fm = QFontMetrics(self._font)
        pad, off = self.vcfg["crosshair_label_pad_px"], self.vcfg["crosshair_label_offset_px"]
        tw, th = fm.horizontalAdvance(text) + 2 * pad, fm.height() + 2 * pad
        vp = self.viewport().rect()
        x = c.x() + off if c.x() + off + tw <= vp.right() else c.x() - off - tw
        y = c.y() + off if c.y() + off + th <= vp.bottom() else c.y() - off - th
        painter.fillRect(QRectF(x, y, tw, th), QColor(0, 0, 0, 190))
        painter.setPen(color)
        painter.drawText(QRectF(x, y, tw, th), Qt.AlignCenter, text)
        painter.restore()


class ColorbarWidget(QWidget):
    """Vertical colorbar with tick labels next to the view."""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self._ticks_n = cfg["display"]["colorbar_ticks"]
        self.setFixedWidth(cfg["display"]["colorbar_width_px"])
        self._cmap = None
        self._range = (0.0, 1.0)

    def set_scale(self, cmap_constant, vmin, vmax):
        self._cmap, self._range = palette.colormap_code(cmap_constant), (vmin, vmax)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().window())
        if self._cmap is None:
            return
        m = COLORBAR_MARGIN_PX
        h = self.height() - 2 * m
        if h <= 0:
            return
        img = palette.colorbar_image(self._cmap, h, COLORBAR_BAR_PX)
        qimg = QImage(np.ascontiguousarray(img).data, COLORBAR_BAR_PX, h, 3 * COLORBAR_BAR_PX,
                      QImage.Format_RGB888)
        p.drawImage(m, m, qimg)
        p.setPen(self.palette().windowText().color())
        fm = p.fontMetrics()
        for i, val in enumerate(palette.tick_values(*self._range, self._ticks_n)):
            y = m + i * (h - 1) / (self._ticks_n - 1)
            p.drawLine(m + COLORBAR_BAR_PX, round(y), m + COLORBAR_BAR_PX + 3, round(y))
            p.drawText(m + COLORBAR_BAR_PX + 5, round(y + fm.ascent() / 2 - 1), f"{val:.1f}")
        p.end()
