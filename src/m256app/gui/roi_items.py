"""Interactive graphics items for ROIs (scene units = sensor pixels)."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem,
                               QGraphicsSimpleTextItem, QStyle)

from ..roi import Polygon, Rect, translate_within

Z_ROI = 10
Z_HANDLE = 11
MIN_POLYGON_VERTICES = 3
LABEL_GAP_PX = 2          # screen px between ROI label and shape
LABEL_BG_ALPHA = 150      # opacity of the dark label background
# Handle positions of a rectangle as (fx, fy) fractions of its bbox; 8 handles.
RECT_HANDLES = ((0, 0), (0.5, 0), (1, 0), (1, 0.5), (1, 1), (0.5, 1), (0, 1), (0, 0.5))


def _cosmetic_pen(color, width, style=Qt.SolidLine):
    pen = QPen(QColor(color), width, style)
    pen.setCosmetic(True)
    return pen


def _segment_distance(p, a, b):
    """(distance, closest point) from point p to segment ab (numpy arrays)."""
    ab = b - a
    denom = float(ab @ ab)
    t = 0.0 if denom == 0 else min(max(float((p - a) @ ab) / denom, 0.0), 1.0)
    q = a + t * ab
    return float(np.hypot(*(p - q))), q


class HandleItem(QGraphicsRectItem):
    """Constant-screen-size square handle; forwards drags to its ROI item."""

    def __init__(self, owner, index, size_px):
        half = size_px / 2.0
        super().__init__(-half, -half, size_px, size_px, owner)
        self.owner, self.index = owner, index
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.setBrush(QBrush(Qt.white))
        self.setPen(_cosmetic_pen(Qt.black, 1))
        self.setZValue(Z_HANDLE)
        self.setAcceptedMouseButtons(Qt.LeftButton | Qt.RightButton)

    def mousePressEvent(self, event):
        if event.button() == Qt.RightButton:
            self.owner.remove_vertex(self.index)
        event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.owner.drag_handle(self.index, event.scenePos())

    def mouseReleaseEvent(self, event):
        event.accept()


class RoiItem(QGraphicsPathItem):
    """Selectable, movable, resizable ROI; geometry lives in `roi.shape` (sensor px)."""

    def __init__(self, roi, image_size, view_cfg, on_change):
        super().__init__()
        self.roi, self.view_cfg, self.on_change = roi, view_cfg, on_change
        self.img_w, self.img_h = image_size
        self._last = None
        self._handles = []
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setAcceptedMouseButtons(Qt.LeftButton)
        self.setZValue(Z_ROI)
        self.label = QGraphicsSimpleTextItem(self)
        self.label.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        font = QFont()
        font.setPointSize(view_cfg["roi_label_pt"])
        font.setBold(True)
        self.label.setFont(font)
        self.label_bg = QGraphicsRectItem(self.label)
        self.label_bg.setPen(QPen(Qt.NoPen))
        self.label_bg.setBrush(QBrush(QColor(0, 0, 0, LABEL_BG_ALPHA)))
        self.label_bg.setFlag(QGraphicsItem.ItemStacksBehindParent)  # child would otherwise cover the text
        self.apply_style()
        self.rebuild()

    # --- appearance ---
    def apply_style(self):
        color = QColor(self.roi.color)
        width = self.view_cfg["roi_line_width_px"]
        self.setPen(_cosmetic_pen(color, width, Qt.DashLine if self.isSelected() else Qt.SolidLine))
        fill = QColor(color)
        fill.setAlpha(self.view_cfg["roi_fill_alpha"])
        self.setBrush(QBrush(fill))
        self.label.setBrush(QBrush(QColor(self.view_cfg["roi_label_color"])))

    def paint(self, painter, option, widget=None):
        # dark halo under the coloured outline keeps the ROI visible on any palette
        halo = QPen(self.pen())
        halo.setColor(QColor(self.view_cfg["roi_halo_color"]))
        halo.setWidthF(self.pen().widthF() + 2 * self.view_cfg["roi_halo_px"])
        halo.setStyle(Qt.SolidLine)
        painter.setPen(halo)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self.path())
        option.state &= ~QStyle.State_Selected   # no default dotted selection rectangle
        super().paint(painter, option, widget)

    def set_label(self, text):
        self.label.setText(text)
        self.label_bg.setRect(self.label.boundingRect())
        self._place_label()

    def _place_label(self):
        bx, by, _, _ = self.roi.shape.bbox()
        self.label.setPos(bx, by)
        # item transform still applies with ItemIgnoresTransformations: shift the text above the shape
        self.label.setTransform(QTransform().translate(0, -self.label.boundingRect().height() - LABEL_GAP_PX))

    # --- geometry ---
    def _handle_points(self):
        shape = self.roi.shape
        if isinstance(shape, Rect):
            return [(shape.x + fx * shape.w, shape.y + fy * shape.h) for fx, fy in RECT_HANDLES]
        return [tuple(p) for p in shape.points]

    def rebuild(self):
        """Recreate path and handles from `roi.shape`."""
        shape = self.roi.shape
        path = QPainterPath()
        if isinstance(shape, Rect):
            path.addRect(QRectF(shape.x, shape.y, shape.w, shape.h))
        else:
            path.addPolygon([QPointF(x, y) for x, y in shape.points])
            path.closeSubpath()
        self.setPath(path)
        pts = self._handle_points()
        if len(pts) != len(self._handles):
            for h in self._handles:
                h.setParentItem(None)
                if self.scene():
                    self.scene().removeItem(h)
            self._handles = [HandleItem(self, i, self.view_cfg["handle_size_px"]) for i in range(len(pts))]
        for h, (x, y) in zip(self._handles, pts):
            h.setPos(x, y)
            h.setVisible(self.isSelected())
        self._place_label()

    def set_shape(self, shape):
        self.roi.shape = shape.clamped(self.img_w, self.img_h)
        self.rebuild()
        self.on_change(self.roi)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            for h in self._handles:
                h.setVisible(bool(value))
            self.apply_style()
        return super().itemChange(change, value)

    # --- interaction ---
    def mousePressEvent(self, event):
        super().mousePressEvent(event)         # selection handling
        if event.button() == Qt.LeftButton:
            self._last = event.scenePos()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._last is None:
            return
        d = event.scenePos() - self._last
        self._last = event.scenePos()
        movers = [i for i in self.scene().selectedItems() if isinstance(i, RoiItem)] or [self]
        for item in movers:
            item.set_shape(translate_within(item.roi.shape, d.x(), d.y(), self.img_w, self.img_h))

    def mouseReleaseEvent(self, event):
        self._last = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        shape = self.roi.shape
        if not isinstance(shape, Polygon):
            return super().mouseDoubleClickEvent(event)
        scale = self.scene().views()[0].transform().m11()
        tol = self.view_cfg["edge_hit_px"] / scale
        p = np.array([event.scenePos().x(), event.scenePos().y()])
        pts = shape.points
        best = min((_segment_distance(p, pts[i], pts[(i + 1) % len(pts)]) + (i,)
                    for i in range(len(pts))), key=lambda t: t[0])
        if best[0] <= tol:
            self.set_shape(Polygon(np.insert(pts, best[2] + 1, best[1], axis=0)))
        event.accept()

    def drag_handle(self, index, scene_pos):
        x = min(max(scene_pos.x(), 0.0), self.img_w)
        y = min(max(scene_pos.y(), 0.0), self.img_h)
        shape = self.roi.shape
        if isinstance(shape, Rect):
            x0, y0, x1, y1 = shape.x, shape.y, shape.x + shape.w, shape.y + shape.h
            fx, fy = RECT_HANDLES[index]
            if fx == 0:
                x0 = x
            elif fx == 1:
                x1 = x
            if fy == 0:
                y0 = y
            elif fy == 1:
                y1 = y
            self.set_shape(Rect.from_corners(x0, y0, x1, y1))
        else:
            pts = shape.points.copy()
            pts[index] = (x, y)
            self.set_shape(Polygon(pts))

    def remove_vertex(self, index):
        shape = self.roi.shape
        if isinstance(shape, Polygon) and len(shape.points) > MIN_POLYGON_VERTICES:
            self.set_shape(Polygon(np.delete(shape.points, index, axis=0)))
