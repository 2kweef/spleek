"""Hand-painted widgets and icons."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QLabel, QSizePolicy, QSlider

GREEN = "#1DB954"
GREEN_HI = "#1ED760"
BG = "#121212"
PANEL = "#1E1E1E"
TEXT = "#FFFFFF"
MUTED = "#B3B3B3"


def app_pixmap(size=256):
    """spleek's own mark: black disc, green ring, equaliser bars."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 100, size / 100)
    p.setPen(QPen(QColor(GREEN), 7))
    p.setBrush(QColor("#000000"))
    p.drawEllipse(QRectF(5, 5, 90, 90))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(GREEN_HI))
    for x, h in zip((25, 38.5, 52, 65.5), (24, 46, 34, 18)):
        p.drawRoundedRect(QRectF(x, 50 - h / 2, 9.5, h), 4.75, 4.75)
    p.end()
    return pm


def app_icon():
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(size))
    return icon


class IconButton(QAbstractButton):
    """Round transport button painted with vectors, so it stays crisp at any DPI."""

    def __init__(self, kind, size=34, tooltip="", parent=None):
        super().__init__(parent)
        self.kind = kind
        self.active = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def set_kind(self, kind):
        self.kind = kind
        self.update()

    def set_active(self, on):
        self.active = on
        self.update()

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width() / 40, self.height() / 40)
        hover = self.underMouse()
        color = QColor(GREEN if self.active else (TEXT if hover else MUTED))
        if self.kind in ("play", "pause"):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GREEN_HI if hover else GREEN))
            p.drawEllipse(QRectF(0, 0, 40, 40))
            color = QColor("#000000")
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        line = QPen(color, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

        def poly(*pts):
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))

        k = self.kind
        if k == "play":
            poly((15, 11.5), (29, 20), (15, 28.5))
        elif k == "pause":
            p.drawRoundedRect(QRectF(13.5, 12, 4.5, 16), 1.5, 1.5)
            p.drawRoundedRect(QRectF(22, 12, 4.5, 16), 1.5, 1.5)
        elif k == "next":
            poly((10, 11), (25, 20), (10, 29))
            p.drawRoundedRect(QRectF(25, 11, 4, 18), 1.5, 1.5)
        elif k == "prev":
            poly((30, 11), (15, 20), (30, 29))
            p.drawRoundedRect(QRectF(11, 11, 4, 18), 1.5, 1.5)
        elif k == "shuffle":
            p.setPen(line)
            p.setBrush(Qt.NoBrush)
            for y1, y2 in ((13, 27), (27, 13)):
                path = QPainterPath(QPointF(8, y1))
                path.lineTo(13, y1)
                path.cubicTo(20, y1, 20, y2, 27, y2)
                path.lineTo(31, y2)
                p.drawPath(path)
                p.drawPolyline(QPolygonF([QPointF(28, y2 - 4), QPointF(32, y2), QPointF(28, y2 + 4)]))
        elif k in ("repeat", "repeat-one"):
            p.setPen(line)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(8, 12, 24, 16), 7, 7)
            p.drawPolyline(QPolygonF([QPointF(19, 8), QPointF(23, 12), QPointF(19, 16)]))
            if k == "repeat-one":
                p.drawLine(QPointF(21, 17), QPointF(21, 24))
                p.drawLine(QPointF(21, 17), QPointF(18.5, 19))
        elif k == "volume":
            poly((8, 16), (13, 16), (20, 10), (20, 30), (13, 24), (8, 24))
            p.setPen(line)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(16, 14, 12, 12), -55 * 16, 110 * 16)
            p.drawArc(QRectF(12, 9, 22, 22), -50 * 16, 100 * 16)
        elif k == "add":
            p.setPen(line)
            p.drawLine(QPointF(20, 11), QPointF(20, 29))
            p.drawLine(QPointF(11, 20), QPointF(29, 20))
        elif k == "close":
            p.setPen(line)
            p.drawLine(QPointF(13, 13), QPointF(27, 27))
            p.drawLine(QPointF(27, 13), QPointF(13, 27))
        elif k == "refresh":
            p.setPen(line)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(11, 11, 18, 18), 60 * 16, 290 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            poly((22, 8), (30, 14), (21, 17))


class ClickSlider(QSlider):
    """Jumps to the clicked point; reports once when the user lets go."""
    committed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(18)
        self.dragging = False

    def _set_from(self, event):
        ratio = (event.position().x() - 6) / max(1, self.width() - 12)
        self.setValue(round(self.minimum() + min(1, max(0, ratio)) * (self.maximum() - self.minimum())))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dragging = True
            self._set_from(e)

    def mouseMoveEvent(self, e):
        if self.dragging:
            self._set_from(e)

    def mouseReleaseEvent(self, e):
        if self.dragging and e.button() == Qt.LeftButton:
            self.dragging = False
            self.committed.emit(self.value())

    def wheelEvent(self, e):
        step = max(1, (self.maximum() - self.minimum()) // 20)
        self.setValue(self.value() + (step if e.angleDelta().y() > 0 else -step))
        self.committed.emit(self.value())
        e.accept()


class ElidedLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setTextFormat(Qt.PlainText)
        self._full = ""
        self.set_text(text)

    def set_text(self, text):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self):
        super().setText(QFontMetrics(self.font()).elidedText(self._full, Qt.ElideRight, max(0, self.width())))

    def resizeEvent(self, e):
        self._elide()
        super().resizeEvent(e)

    def showEvent(self, e):
        self._elide()
        super().showEvent(e)


def rounded(pm, size, radius, dpr=1.0):
    side = int(size * dpr)
    out = QPixmap(side, side)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, side, side), radius * dpr, radius * dpr)
    p.setClipPath(path)
    scaled = pm.scaled(side, side, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    p.drawPixmap((side - scaled.width()) // 2, (side - scaled.height()) // 2, scaled)
    p.end()
    out.setDevicePixelRatio(dpr)
    return out
