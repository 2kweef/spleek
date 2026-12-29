"""Widget-style mini player that lives inside the taskbar."""
import sys

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QCursor, QImage, QRegion
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget

from .spotify import CONFIG_DIR
from .widgets import ClickSlider, ElidedLabel, IconButton

WIDTH, HEIGHT = 400, 40
WINDOWS = sys.platform == "win32"
if WINDOWS:
    from . import taskbar


class MiniBar(QWidget):
    def __init__(self, popup, style):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.popup, self.api = popup, popup.api
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setStyleSheet(style + "#card { background: rgba(20,20,22,90); border: 1px solid rgba(170,170,170,120);"
                           " border-radius: 8px; }")
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("Drag along the taskbar · click to open spleek")
        self.host = None  # the taskbar window we are inside
        self._frame = None  # last picture sent to Windows
        self._see_through = True
        self._press = None
        self._moved = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(objectName="card")
        outer.addWidget(card)
        row = QHBoxLayout(card)
        row.setContentsMargins(8, 2, 10, 2)
        row.setSpacing(6)

        self.art = QLabel()
        self.art.setFixedSize(32, 32)
        self.art.setScaledContents(True)
        self.art.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.art)

        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        self.title = ElidedLabel("spleek")
        self.artist = ElidedLabel("Nothing playing")
        self.artist.setObjectName("time")
        for label in (self.title, self.artist):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            text.addWidget(label)
        row.addLayout(text, 1)

        prev = IconButton("prev", 24, "Previous")
        self.play = IconButton("play", 28, "Play / pause")
        nxt = IconButton("next", 24, "Next")
        prev.clicked.connect(lambda: self.api.logged_in and popup.command(self.api.previous))
        self.play.clicked.connect(popup.toggle_play)
        nxt.clicked.connect(lambda: self.api.logged_in and popup.command(self.api.next))
        mute = IconButton("volume", 22, "Mute / unmute")
        mute.clicked.connect(popup._mute)
        self.volume = ClickSlider()
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(70)
        self.volume.committed.connect(self._set_volume)
        for w in (prev, self.play, nxt, mute, self.volume):
            w.setFocusPolicy(Qt.NoFocus)
            row.addWidget(w)

        popup.volume_bar.valueChanged.connect(self._mirror_volume)
        popup.changed.connect(self.sync)

        self.dock_timer = QTimer(self, interval=1000, timeout=self._keep_docked)
        self.paint_timer = QTimer(self, interval=50, timeout=self._paint)

    # ---------- state ----------
    def sync(self):
        p = self.popup
        self.play.set_kind("pause" if p.playing else "play")
        self.volume.setEnabled(p.volume_bar.isEnabled())
        self._mirror_volume(p.volume_bar.value())
        self.art.setPixmap(p.art.pixmap())
        item = (p.state or {}).get("item")
        if p.status.isVisibleTo(p) and p.status.text():
            self.title.set_text(p.status.text())
            self.artist.set_text("spleek")
        elif item:
            self.title.set_text(item.get("name", ""))
            self.artist.set_text(", ".join(a["name"] for a in item.get("artists", [])))
        else:
            self.title.set_text("spleek")
            self.artist.set_text("Nothing playing" if self.api.logged_in else "Click to connect")

    def _mirror_volume(self, value):
        if not self.volume.dragging:
            self.volume.setValue(value)

    def _set_volume(self, value):
        if self.api.logged_in:
            self.popup.volume_bar.setValue(value)
            self.popup._volume(value)

    # ---------- taskbar ----------
    def _dock(self):
        host = taskbar.find()
        if not host:
            return
        hwnd = int(self.winId())
        embedded = taskbar.embed(hwnd, host)
        self.host = host if embedded else None
        self._frame = None
        self._keep_docked()
        self._paint()
        self.update()
        QTimer.singleShot(2000, lambda: self._write_log(host, embedded))

    def _frame_image(self, width, height):
        """The bar drawn onto a transparent picture, `width` x `height` real pixels."""
        image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(width / WIDTH)
        image.fill(Qt.transparent)
        self.render(image, QPoint(), QRegion(), QWidget.DrawChildren)
        return image

    def _paint(self):
        if not self.host or not self._see_through:
            return
        hwnd = int(self.winId())
        r = taskbar.rect(hwnd)
        width, height = r.right - r.left, r.bottom - r.top
        if width <= 0 or height <= 0:
            return
        image = self._frame_image(width, height)  # must outlive the copy below
        frame = bytes(image.constBits())
        if frame == self._frame:
            return
        if taskbar.paint(hwnd, frame, width, height):
            self._frame = frame
        else:  # keep the solid look that already works
            self._see_through = False
            self.paint_timer.stop()
            taskbar.make_opaque(hwnd)
            self.update()

    def _write_log(self, host, embedded):
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            (CONFIG_DIR / "dock.log").write_text(
                taskbar.report(int(self.winId()), host, embedded), "utf-8")
        except (OSError, RuntimeError):
            pass

    def _keep_docked(self):
        if not self.host or self._press is not None:
            return
        if not taskbar.IsWindow(self.host) or not taskbar.IsWindow(int(self.internalWinId())):
            self.dock_timer.stop()
            self.paint_timer.stop()
            self.popup.rebuild_bar()  # Explorer restarted and took our window with it
            return
        taskbar.place(int(self.winId()), self.host, self.api.config.get("dock_x"), WIDTH, HEIGHT)

    # ---------- events ----------
    def showEvent(self, e):
        if WINDOWS:
            if not self.host:
                QTimer.singleShot(0, self._dock)
            self.dock_timer.start()
            self.paint_timer.start()
            self._frame = None
        self.popup.poll_timer.setInterval(2000 if self.popup.isVisible() else 3000)
        self.sync()
        self.popup.refresh()
        super().showEvent(e)

    def hideEvent(self, e):
        self.dock_timer.stop()
        self.paint_timer.stop()
        super().hideEvent(e)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self._moved = False
        if self.host:
            left = taskbar.rect(int(self.winId())).left - taskbar.rect(self.host).left
            self._press = (taskbar.cursor_x(), left)
        else:
            self._press = (0, 0)

    def mouseMoveEvent(self, e):
        if self._press is None or not self.host:
            return
        delta = taskbar.cursor_x() - self._press[0]
        if self._moved or abs(delta) > 5:
            self._moved = True
            self._offset = taskbar.place(int(self.winId()), self.host, self._press[1] + delta,
                                         WIDTH, HEIGHT)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return
        self._press = None
        if self._moved:
            self.api.config["dock_x"] = self._offset
            self.api._save()
        else:
            self.popup.toggle_visible()

    def contextMenuEvent(self, e):
        menu = QMenu(self)
        menu.addAction("Open spleek", self.popup.show_near_tray)
        menu.addAction("Hide taskbar player", lambda: self.popup.set_bar(False))
        menu.popup(QCursor.pos())
