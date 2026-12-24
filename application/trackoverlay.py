'''
trackoverlay draws the boxes of the fish tracks over the left image. Everything about the fish is asked
to the Fish tracks panel. No SQL here.
'''

from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from fishtracks import KEY, HELD

CORNER = 8      # side of the corner squares, screen px


class TrackOverlay(QObject):

    def __init__(self, dock, view):
        super(TrackOverlay, self).__init__(dock)
        self.dock = dock
        self.view = view
        self.labels = {}    # {track id: label rectangle in the viewport} of the other fish, as last painted
        view.overlayPainter = self.paint

    def update(self):
        self.view.viewport().update()

    def cancel(self):
        return False

    def paint(self, painter):
        '''
        paint is called by the view after the image, the painter still in image pixels.
        '''
        self.labels = {}
        dock = self.dock
        if dock.isHidden() or dock.store is None:
            return
        transform = painter.worldTransform()
        painter.save()
        painter.resetTransform()
        #  thin lines stay sharp; the view asks for smoothing
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        #  the selected fish is drawn last, over the others
        for track, box, kind in sorted(dock.store.visible(dock.frame()), key=lambda item: item[0].id == dock.selected):
            selected = dock.drawing and track.id == dock.selected
            shape = transform.map(QPolygonF(QRectF(QPointF(box[0], box[1]), QPointF(box[2], box[3]))))
            width = 2.5 if selected else 1.5 if dock.drawing else 1.0
            color = dock.color(track.species)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for pen in (QPen(QColor(0, 0, 0, 150), width + 2), QPen(color, width)):
                if kind == HELD:
                    #  the same dashes for both pens: the pattern is counted in pen widths
                    pen.setDashPattern([6 / pen.widthF(), 4 / pen.widthF()])
                    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                painter.setPen(pen)
                painter.drawPolygon(shape)
            if selected:
                painter.setPen(QPen(QColor(0, 0, 0), 1))
                painter.setBrush(QColor(255, 255, 255))
                for index in range(4):
                    painter.drawRect(QRectF(shape[index] - QPointF(CORNER / 2, CORNER / 2), QSizeF(CORNER, CORNER)))
            if selected or dock.window.labelCheck.isChecked():
                text = ('\u25c6 ' if kind == KEY else '') + track.name + (' ?' if track.uncertain else '')
                rect = self.drawLabel(painter, shape.boundingRect(), text)
                if not selected:
                    self.labels[track.id] = rect
        painter.restore()

    def drawLabel(self, painter, box, text):
        '''
        drawLabel writes over the box, or inside its top edge when there is no room above, and returns where.
        '''
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        metrics = painter.fontMetrics()
        rect = QRectF(box.left(), 0, metrics.horizontalAdvance(text) + 8, metrics.height() + 2)
        rect.moveBottom(box.top() - 3)
        if rect.top() < 0:
            rect.moveTop(max(box.top(), 0) + 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 160))
        painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        return rect
