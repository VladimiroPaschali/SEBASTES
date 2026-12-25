'''
trackoverlay draws the boxes of the fish tracks over the left image and, in Draw mode, turns the mouse on it
into edits. Everything about the fish is asked to the Fish tracks panel. No SQL here.
'''

from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from fishtracks import KEY, HELD, MIN_SIDE

CORNER = 8      # side of the corner squares, screen px
HIT = 7         # how near a corner the pointer takes it, screen px
DRAG = 4        # a press that moves less than this on screen is a click, px


class TrackOverlay(QObject):

    def __init__(self, dock, view):
        super(TrackOverlay, self).__init__(dock)
        self.dock = dock
        self.view = view
        self.labels = {}    # {track id: label rectangle in the viewport} of the other fish, as last painted
        self.gesture = None # what the pressed left button is doing
        view.overlayPainter = self.paint
        view.mousePress.connect(self.press)
        view.mouseMove.connect(self.move)
        view.mouseRelease.connect(self.release)
        view.viewport().installEventFilter(self)
        #  a scroll only shifts the pixels, and a label that has no room above its box changes place
        for bar in (view.horizontalScrollBar(), view.verticalScrollBar()):
            bar.valueChanged.connect(lambda value: self.update())

    def update(self):
        self.view.viewport().update()

    def cancel(self):
        '''
        cancel drops what the mouse is doing, and says whether there was something.
        '''
        if self.gesture is None:
            return False
        self.gesture = None
        self.update()
        return True

    def selectedBox(self):
        track = self.dock.track()
        return track.boxAt(self.dock.frame())[0] if track else None

    def corners(self, box):
        x1, y1, x2, y2 = box
        transform = self.view.viewportTransform()
        return [transform.map(QPointF(x, y)) for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))]

    def cornerAt(self, box, pos):
        points = self.corners(box)
        #  never more than a third of the side, so that a small fish can still be moved
        reach = min(HIT, QLineF(points[0], points[1]).length() / 3, QLineF(points[1], points[2]).length() / 3)
        return next((index for index, point in enumerate(points)
                     if abs(point.x() - pos.x()) <= reach and abs(point.y() - pos.y()) <= reach), None)

    def inside(self, box, point):
        return box[0] <= point.x() <= box[2] and box[1] <= point.y() <= box[3]

    def eventFilter(self, obj, event):
        #  the second of two quick clicks arrives as a double click, which the view does not pass on as a press
        if event.type() == QEvent.Type.MouseButtonDblClick and not (self.view.panning or self.view.panDragging):
            self.press(self.view, self.view.mapToScene(event.position().toPoint()), event.button())
        return False

    def press(self, view, point, button, *args):
        if button != Qt.MouseButton.LeftButton or not self.dock.drawing or self.dock.window.noLoad:
            return
        self.dock.window.stopPlay()
        #  no box is drawn or changed without the image under it
        if self.dock.window.missingImage(self.view):
            return
        pos = view.viewportTransform().map(point)
        shift = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        #  box and corner are set when the press takes the selected box; Shift always starts a new one
        box, corner = None if shift else self.selectedBox(), None
        if box:
            corner = self.cornerAt(box, pos)
            if corner is None and not self.inside(box, point):
                box = None
        self.gesture = dict(pos=pos, start=point, shift=shift, box=box, corner=corner, result=None)

    def move(self, view, point, *args):
        if not self.dock.drawing:
            return
        gesture = self.gesture
        if gesture is None:
            self.showCursor(point)
        elif gesture['result'] or self.far(point):
            gesture['result'] = self.dragged(point)
            self.update()

    def far(self, point):
        delta = self.view.viewportTransform().map(point) - self.gesture['pos']
        return max(abs(delta.x()), abs(delta.y())) >= DRAG

    def dragged(self, point):
        '''
        dragged is the box of the drag that has got to this point: a new one, or the selected one moved or resized.
        '''
        gesture = self.gesture
        width, height = self.dock.store.size
        clamp = lambda value, low, high: min(max(value, low), high)
        start, box = gesture['start'], gesture['box']
        dx, dy = point.x() - start.x(), point.y() - start.y()
        if box is None:
            xs = [clamp(start.x(), 0, width), clamp(point.x(), 0, width)]
            ys = [clamp(start.y(), 0, height), clamp(point.y(), 0, height)]
        elif gesture['corner'] is None:
            #  the move stops at the edge of the image: the box keeps its size
            dx, dy = clamp(dx, -box[0], width - box[2]), clamp(dy, -box[1], height - box[3])
            xs, ys = [box[0] + dx, box[2] + dx], [box[1] + dy, box[3] + dy]
        else:
            left, top = gesture['corner'] in (0, 3), gesture['corner'] in (0, 1)
            xs = [clamp(box[0 if left else 2] + dx, 0, width), box[2 if left else 0]]
            ys = [clamp(box[1 if top else 3] + dy, 0, height), box[3 if top else 1]]
        return min(xs), min(ys), max(xs), max(ys)

    def release(self, view, point, button, *args):
        gesture = self.gesture
        if button != Qt.MouseButton.LeftButton or gesture is None:
            return
        if gesture['result'] or self.far(point):
            box = self.dragged(point)
            self.gesture = None
            if gesture['box']:
                self.dock.setBox(box)
            elif box[2] - box[0] >= MIN_SIDE and box[3] - box[1] >= MIN_SIDE:
                self.dock.add(box)
        else:
            self.gesture = None
            self.click(gesture)
        self.update()

    def click(self, gesture):
        '''
        click selects another fish, or says where the selected one is.
        '''
        dock, point = self.dock, gesture['start']
        if not self.inside((0, 0, *dock.store.size), point) and not gesture['box']:
            return
        if not gesture['box'] and not (gesture['shift'] and dock.selected is not None):
            other = next((number for number, rect in self.labels.items() if rect.contains(gesture['pos'])), None)
            if other is None:
                track = dock.store.at(dock.frame(), point.x(), point.y())
                other = track.id if track else None
            if other is not None and other != dock.selected:
                dock.select(other)
                return
        if dock.selected is None:
            dock.showHint()
        else:
            dock.moveTo(point.x(), point.y())

    def showCursor(self, point):
        view = self.view
        if view.panning or view.panDragging:
            return
        box = self.selectedBox()
        pos = view.viewportTransform().map(point)
        corner = self.cornerAt(box, pos) if box else None
        if corner is not None:
            #  as seen on screen: the view may be rotated or flipped
            offset = self.corners(box)[corner] - view.viewportTransform().map(
                QPointF((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            view.setCursor(Qt.CursorShape.SizeFDiagCursor if offset.x() * offset.y() > 0 else Qt.CursorShape.SizeBDiagCursor)
        else:
            view.setCursor(Qt.CursorShape.SizeAllCursor if box and self.inside(box, point) else Qt.CursorShape.CrossCursor)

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
        drag = self.gesture if self.gesture and self.gesture['result'] else None
        #  the selected fish is drawn last, over the others
        for track, box, kind in sorted(dock.store.visible(dock.frame()), key=lambda item: item[0].id == dock.selected):
            selected = dock.drawing and track.id == dock.selected
            if selected and drag and drag['box']:
                box = drag['result']
            shape = transform.map(self.polygon(box))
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
        if drag and not drag['box']:
            checked = dock.color(dock.newSpecies)
            for pen in (QPen(QColor(0, 0, 0, 150), 4), QPen(checked, 2)):
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(transform.map(self.polygon(drag['result'])))
        painter.restore()

    def polygon(self, box):
        return QPolygonF(QRectF(QPointF(box[0], box[1]), QPointF(box[2], box[3])))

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
