"""spleek: a tray remote for Spotify."""
import sys
import time

from PySide6.QtCore import QObject, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QCursor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from .minibar import MiniBar
from .spotify import REDIRECT_URI, NotLoggedIn, Spotify, SpotifyError
from .widgets import (BG, GREEN, GREEN_HI, MUTED, PANEL, TEXT, ClickSlider, ElidedLabel,
                      IconButton, app_icon, app_pixmap, rounded)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIDTH, HEIGHT = 360, 640

STYLE = f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 13px; color: {TEXT}; }}
#card {{ background: {BG}; border: 1px solid #2A2A2A; border-radius: 14px; }}
#brand {{ font-size: 16px; font-weight: 700; color: {GREEN}; }}
#title {{ font-size: 15px; font-weight: 600; }}
#muted, #time {{ color: {MUTED}; }}
#time {{ font-size: 11px; }}
#section {{ color: {MUTED}; font-size: 11px; font-weight: 700; }}
#status {{ color: #FFB454; font-size: 12px; }}
QLineEdit {{ background: {PANEL}; border: 1px solid transparent; border-radius: 8px; padding: 7px 10px;
            selection-background-color: {GREEN}; }}
QLineEdit:focus {{ border-color: {GREEN}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 7px 8px; border-radius: 6px; }}
QListWidget::item:hover {{ background: {PANEL}; }}
QListWidget::item:selected {{ background: #2A2A2A; color: {GREEN_HI}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: #404040; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QSlider::groove:horizontal {{ height: 4px; background: #404040; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {GREEN}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; background: {TEXT}; }}
QPushButton#primary {{ background: {GREEN}; color: black; font-weight: 700; border: none;
                      border-radius: 18px; padding: 11px; }}
QPushButton#primary:hover {{ background: {GREEN_HI}; }}
QPushButton#primary:disabled {{ background: #2A2A2A; color: {MUTED}; }}
QPushButton#pill {{ background: {PANEL}; border: none; border-radius: 12px; padding: 5px 12px; color: {MUTED}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;
                  color: {MUTED}; font-weight: 700; padding: 4px 2px; }}
QPushButton#tab:hover {{ color: {TEXT}; }}
QPushButton#tab:checked {{ color: {TEXT}; border-bottom-color: {GREEN}; }}
QPushButton#pill:hover {{ color: {TEXT}; }}
QMenu {{ background: {PANEL}; border: 1px solid #333; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: #333; }}
"""


class _Signals(QObject):
    done = Signal(object, object)


class _Task(QRunnable):
    def __init__(self, fn, signals):
        super().__init__()
        self.fn, self.signals = fn, signals

    def run(self):
        try:
            self.signals.done.emit(self.fn(), None)
        except Exception as exc:  # surfaced in the UI
            self.signals.done.emit(None, exc)


def fmt(ms):
    seconds = int(ms // 1000)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Popup(QWidget):
    changed = Signal()  # the mini bar mirrors us

    def __init__(self, api):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.api = api
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setStyleSheet(STYLE)
        self.setWindowTitle("spleek")
        self.setWindowIcon(app_icon())

        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(4)
        self._pending = set()
        self.state = None
        self.device_id = None
        self.art_url = None
        self.progress = 0.0
        self.duration = 0
        self.playing = False
        self.last_tick = time.monotonic()
        self.hold_until = 0.0  # ignore stale polls just after a command
        self._polling = False
        self.hidden_at = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame(objectName="card")
        outer.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)

        header = QHBoxLayout()
        logo = QLabel()
        pm = app_pixmap(44)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        header.addWidget(logo)
        header.addWidget(QLabel("spleek", objectName="brand"))
        header.addStretch()
        close = IconButton("close", 28, "Hide (Esc)")
        close.clicked.connect(self.hide)
        header.addWidget(close)
        layout.addLayout(header)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_setup())
        self.pages.addWidget(self._build_player())
        layout.addWidget(self.pages)

        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.hide)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play)

        self.tick_timer = QTimer(self, interval=500, timeout=self._tick)
        self.tick_timer.start()
        self.poll_timer = QTimer(self, interval=2000, timeout=self.refresh)
        self.poll_timer.start()

        if api.logged_in:
            self.pages.setCurrentIndex(1)
            QTimer.singleShot(0, self._on_connected)

    # ---------- layout ----------
    def _build_setup(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(10)
        v.addStretch()
        title = QLabel("Connect your Spotify", objectName="title")
        title.setAlignment(Qt.AlignCenter)
        v.addWidget(title)
        steps = QLabel(
            "1. Open the <a style='color:#1ED760' href='https://developer.spotify.com/dashboard'>"
            "Spotify developer dashboard</a><br>2. Create an app and tick <b>Web API</b><br>"
            "3. Add the redirect URI below, then save<br>4. Paste the app's Client ID here", objectName="muted")
        steps.setOpenExternalLinks(True)
        steps.setWordWrap(True)
        v.addWidget(steps)
        uri = QLineEdit(REDIRECT_URI)
        uri.setReadOnly(True)
        v.addWidget(uri)
        copy = QPushButton("Copy redirect URI", objectName="pill")
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(REDIRECT_URI))
        v.addWidget(copy, alignment=Qt.AlignRight)
        self.client_input = QLineEdit(self.api.client_id)
        self.client_input.setPlaceholderText("Client ID")
        self.client_input.returnPressed.connect(self.connect_spotify)
        v.addWidget(self.client_input)
        self.connect_button = QPushButton("CONNECT", objectName="primary")
        self.connect_button.setCursor(Qt.PointingHandCursor)
        self.connect_button.clicked.connect(self.connect_spotify)
        v.addWidget(self.connect_button)
        self.setup_status = QLabel("", objectName="status")
        self.setup_status.setWordWrap(True)
        v.addWidget(self.setup_status)
        v.addStretch()
        return page

    def _build_player(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(8)

        now = QHBoxLayout()
        now.setSpacing(12)
        self.art = QLabel()
        self.art.setFixedSize(84, 84)
        self._set_art(None)
        now.addWidget(self.art)
        meta = QVBoxLayout()
        meta.addStretch()
        self.title = ElidedLabel("Nothing playing")
        self.title.setObjectName("title")
        self.artist = ElidedLabel("Start something in Spotify")
        self.artist.setObjectName("muted")
        meta.addWidget(self.title)
        meta.addWidget(self.artist)
        meta.addStretch()
        now.addLayout(meta, 1)
        v.addLayout(now)

        seek = QHBoxLayout()
        self.elapsed = QLabel("0:00", objectName="time")
        self.total = QLabel("0:00", objectName="time")
        self.seek_bar = ClickSlider()
        self.seek_bar.committed.connect(self._seek)
        seek.addWidget(self.elapsed)
        seek.addWidget(self.seek_bar, 1)
        seek.addWidget(self.total)
        v.addLayout(seek)

        controls = QHBoxLayout()
        controls.setSpacing(16)
        self.shuffle_button = IconButton("shuffle", 30, "Shuffle")
        prev = IconButton("prev", 34, "Previous")
        self.play_button = IconButton("play", 46, "Play / pause (Space)")
        nxt = IconButton("next", 34, "Next")
        self.repeat_button = IconButton("repeat", 30, "Repeat")
        self.shuffle_button.clicked.connect(self._shuffle)
        prev.clicked.connect(lambda: self.command(self.api.previous))
        self.play_button.clicked.connect(self.toggle_play)
        nxt.clicked.connect(lambda: self.command(self.api.next))
        self.repeat_button.clicked.connect(self._repeat)
        controls.addStretch()
        for b in (self.shuffle_button, prev, self.play_button, nxt, self.repeat_button):
            controls.addWidget(b)
        controls.addStretch()
        v.addLayout(controls)

        vol = QHBoxLayout()
        icon = IconButton("volume", 26, "Mute / unmute")
        icon.clicked.connect(self._mute)
        self.volume_bar = ClickSlider()
        self.volume_bar.setRange(0, 100)
        self.volume_bar.committed.connect(self._volume)
        self.volume_label = QLabel("0%", objectName="time")
        self.volume_label.setFixedWidth(32)
        self.volume_bar.valueChanged.connect(lambda n: self.volume_label.setText(f"{n}%"))
        self.last_volume = 50
        vol.addWidget(icon)
        vol.addWidget(self.volume_bar, 1)
        vol.addWidget(self.volume_label)
        v.addLayout(vol)

        self.device_button = QPushButton("Choose device", objectName="pill")
        self.device_button.setCursor(Qt.PointingHandCursor)
        self.device_button.clicked.connect(self._choose_device)
        v.addWidget(self.device_button, alignment=Qt.AlignCenter)

        tabs = QHBoxLayout()
        tabs.setSpacing(14)
        self.tabs = []
        for index, name in enumerate(("Playlists", "Search", "Up next")):
            tab = QPushButton(name, objectName="tab")
            tab.setCheckable(True)
            tab.setCursor(Qt.PointingHandCursor)
            tab.clicked.connect(lambda _=False, i=index: self.show_tab(i))
            self.tabs.append(tab)
            tabs.addWidget(tab)
        tabs.addStretch()
        reload_button = IconButton("refresh", 24, "Reload")
        reload_button.clicked.connect(self._reload)
        tabs.addWidget(reload_button)
        v.addLayout(tabs)

        self.lists = QStackedWidget()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter your playlists")
        self.search.textChanged.connect(self._filter)
        self.playlist = self._make_list()
        self.lists.addWidget(self._column(self.search, self.playlist))

        self.query = QLineEdit()
        self.query.setPlaceholderText("Songs, artists, albums, playlists")
        self.query.setClearButtonEnabled(True)
        self.results = self._make_list()
        self.lists.addWidget(self._column(self.query, self.results))
        self.search_timer = QTimer(self, singleShot=True, interval=450, timeout=self._search)
        self.query.textChanged.connect(lambda _: self.search_timer.start())
        self.query.returnPressed.connect(self._search)

        self.upcoming = self._make_list()
        self.lists.addWidget(self._column(self.upcoming))
        v.addWidget(self.lists, 1)
        self.tabs[0].setChecked(True)

        self.status = QLabel("", objectName="status")
        self.status.setWordWrap(True)
        self.status.hide()
        v.addWidget(self.status)
        self.status_timer = QTimer(self, singleShot=True, interval=5000, timeout=self._clear_message)
        return page

    def _make_list(self):
        widget = QListWidget()
        widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        widget.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        widget.setTextElideMode(Qt.ElideRight)
        widget.setCursor(Qt.PointingHandCursor)
        widget.itemClicked.connect(self._play_item)
        widget.itemActivated.connect(self._play_item)
        return widget

    def _column(self, *widgets):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        for w in widgets:
            column.addWidget(w)
        return page

    def show_tab(self, index):
        self.lists.setCurrentIndex(index)
        for i, tab in enumerate(self.tabs):
            tab.setChecked(i == index)
        if index == 1:
            self.query.setFocus()
        elif index == 2:
            self.load_queue()

    def _reload(self):
        (self.load_playlists, self._search, self.load_queue)[self.lists.currentIndex()]()

    # ---------- search and queue ----------
    def _note(self, widget, text):
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        widget.addItem(item)

    def _add_row(self, widget, entry, detail, context=None, track=None):
        item = QListWidgetItem()
        item.setData(Qt.UserRole, (context, track))
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 4, 4, 4)
        text = QVBoxLayout()
        text.setSpacing(0)
        name = ElidedLabel(entry.get("name") or "Untitled")
        sub = ElidedLabel(detail)
        sub.setObjectName("time")
        text.addWidget(name)
        text.addWidget(sub)
        h.addLayout(text, 1)
        if track:
            add = IconButton("add", 26, "Add to queue")
            add.clicked.connect(lambda _=False, uri=track: self._queue(uri))
            h.addWidget(add)
        widget.addItem(item)
        item.setSizeHint(QSize(0, 54))
        widget.setItemWidget(item, row)

    def _search(self):
        self.search_timer.stop()
        query = self.query.text().strip()
        if not query:
            self.results.clear()
            return

        def fill(data):
            if query != self.query.text().strip():
                return  # an older, slower answer
            self.results.clear()
            for key, label in (("tracks", "SONGS"), ("artists", "ARTISTS"),
                               ("albums", "ALBUMS"), ("playlists", "PLAYLISTS")):
                entries = [e for e in ((data or {}).get(key) or {}).get("items", []) if e]
                if not entries:
                    continue
                self._note(self.results, label)
                for e in entries:
                    artists = ", ".join(a["name"] for a in e.get("artists", []))
                    if key == "tracks":
                        self._add_row(self.results, e, artists,
                                      (e.get("album") or {}).get("uri"), e["uri"])
                    else:
                        detail = {"artists": "Artist", "albums": artists,
                                  "playlists": (e.get("owner") or {}).get("display_name") or "Playlist"}[key]
                        self._add_row(self.results, e, detail, e["uri"])
            if not self.results.count():
                self._note(self.results, "No results")

        self.run(lambda: self.api.search(query), fill)

    def load_queue(self):
        def fill(entries):
            self.upcoming.clear()
            for e in entries:
                if e:
                    artists = ", ".join(a["name"] for a in e.get("artists", []))
                    self._add_row(self.upcoming, e, artists or (e.get("show") or {}).get("name", ""))
            if not self.upcoming.count():
                self._note(self.upcoming, "Nothing queued")

        self.run(self.api.queue, fill)

    def _queue(self, uri):
        device = self.device_id

        def added(_):
            self.show_message("Added to queue")

        self.run(lambda: self.api.add_to_queue(uri, self._target(device)), added)

    def _target(self, device):
        if device:
            return device
        available = [d for d in self.api.devices() if not d.get("is_restricted")]
        if not available:
            raise SpotifyError("Open Spotify on your PC or phone first.")
        return available[0]["id"]

    # ---------- async plumbing ----------
    def run(self, fn, on_done=None, on_error=None):
        signals = _Signals()
        self._pending.add(signals)

        def finish(result, error):
            self._pending.discard(signals)
            if error is None:
                if on_done:
                    on_done(result)
                return
            if isinstance(error, NotLoggedIn):
                self.pages.setCurrentIndex(0)
                self.setup_status.setText(str(error))
            elif on_error:
                on_error(error)
            else:
                self.show_error(error)

        signals.done.connect(finish)
        self.pool.start(_Task(fn, signals))

    def show_error(self, error):
        self.show_message(str(error) if isinstance(error, SpotifyError) else f"Something went wrong: {error}")

    def show_message(self, text):
        self.status.setText(text)
        self.status.show()
        self.status_timer.start()
        self.changed.emit()

    def _clear_message(self):
        self.status.hide()
        self.changed.emit()

    def command(self, fn):
        def failed(error):
            self.hold_until = 0
            self.show_error(error)
            self.refresh()

        self.hold_until = time.monotonic() + 1.0
        self.run(fn, lambda _: QTimer.singleShot(1100, self.refresh), failed)

    # ---------- actions ----------
    def connect_spotify(self):
        client_id = self.client_input.text().strip()
        if not client_id:
            self.setup_status.setText("Paste your Client ID first.")
            return
        if not self.connect_button.isEnabled():
            return
        self.connect_button.setEnabled(False)
        self.setup_status.setText("Finish logging in using your browser…")

        def done(_):
            self.connect_button.setEnabled(True)
            self.setup_status.setText("")
            self.pages.setCurrentIndex(1)
            self._on_connected()
            self.show_near_tray()

        def failed(error):
            self.connect_button.setEnabled(True)
            self.setup_status.setText(str(error))

        self.run(lambda: self.api.login(client_id), done, failed)

    def disconnect_spotify(self):
        self.api.logout()
        self.playlist.clear()
        self.results.clear()
        self.upcoming.clear()
        self.query.clear()
        self.state = self.device_id = None
        self.pages.setCurrentIndex(0)
        self.changed.emit()
        self.show_near_tray()

    def _on_connected(self):
        self.refresh()
        self.load_playlists()

    def load_playlists(self):
        if not self.api.logged_in:
            return

        def fill(items):
            self.playlist.clear()
            for p in items:
                item = QListWidgetItem(p.get("name") or "Untitled")
                item.setData(Qt.UserRole, p["uri"])
                item.setToolTip(item.text())
                self.playlist.addItem(item)
            self._filter(self.search.text())

        self.run(self.api.playlists, fill)

    def _filter(self, text):
        needle = text.casefold()
        for i in range(self.playlist.count()):
            item = self.playlist.item(i)
            item.setHidden(needle not in item.text().casefold())

    def _play_item(self, item):
        data, device = item.data(Qt.UserRole), self.device_id
        if not data:
            return
        context, track = (data, None) if isinstance(data, str) else data
        if not context and not track:
            return  # Up next rows are read-only
        self.command(lambda: self.api.play(context, self._target(device), track))

    def toggle_play(self):
        if not self.api.logged_in:
            return
        playing, device = self.playing, self.device_id
        self._set_playing(not playing)

        def toggle():
            if playing:
                self.api.pause()
            else:
                self.api.play(device_id=self._target(device))

        self.command(toggle)

    def _seek(self, ms):
        self.progress = ms
        self.command(lambda: self.api.seek(ms))

    def _volume(self, percent):
        self.command(lambda: self.api.volume(percent))

    def _mute(self):
        if not self.volume_bar.isEnabled():
            return
        current = self.volume_bar.value()
        if current:
            self.last_volume = current
        target = 0 if current else self.last_volume
        self.volume_bar.setValue(target)
        self._volume(target)

    def _shuffle(self):
        on = not self.shuffle_button.active
        self.shuffle_button.set_active(on)
        self.command(lambda: self.api.shuffle(on))

    def _repeat(self):
        order = ["off", "context", "track"]
        current = "track" if self.repeat_button.kind == "repeat-one" else (
            "context" if self.repeat_button.active else "off")
        mode = order[(order.index(current) + 1) % 3]
        self._show_repeat(mode)
        self.command(lambda: self.api.repeat(mode))

    def _show_repeat(self, mode):
        self.repeat_button.set_kind("repeat-one" if mode == "track" else "repeat")
        self.repeat_button.set_active(mode != "off")

    def _choose_device(self):
        def show(devices):
            menu = QMenu(self)
            if not devices:
                menu.addAction("No devices found. Open Spotify.").setEnabled(False)
            for d in devices:
                action = menu.addAction(d["name"])
                action.setCheckable(True)
                action.setChecked(bool(d.get("is_active")))
                action.setEnabled(not d.get("is_restricted"))
                action.triggered.connect(lambda _=False, dev=d: self._transfer(dev))
            menu.popup(QCursor.pos())

        self.run(self.api.devices, show)

    def _transfer(self, device):
        self.device_id = device["id"]
        self.device_button.setText(f"Playing on {device['name']}")
        self.command(lambda: self.api.transfer(device["id"]))

    # ---------- state ----------
    def refresh(self):
        if not self.api.logged_in or self._polling or self.pages.currentIndex() != 1:
            return
        self._polling = True

        def done(state):
            self._polling = False
            if time.monotonic() >= self.hold_until:
                self.apply_state(state)

        def failed(error):
            self._polling = False
            if self.isVisible():
                self.show_error(error)

        self.run(self.api.state, done, failed)

    def apply_state(self, state):
        self.state = state
        if not state:
            self._set_playing(False)
            self.device_button.setText("Choose device")
            self.changed.emit()
            return
        device = state.get("device") or {}
        self.device_id = device.get("id")
        name = device.get("name", "device")
        self.device_button.setText(f"Playing on {name}")
        supports = device.get("supports_volume", True)
        self.volume_bar.setEnabled(supports)
        if not self.volume_bar.dragging and device.get("volume_percent") is not None:
            self.volume_bar.setValue(device["volume_percent"])
        self._set_playing(state.get("is_playing", False))
        self.shuffle_button.set_active(state.get("shuffle_state", False))
        self._show_repeat(state.get("repeat_state", "off"))
        item = state.get("item")
        self.changed.emit()
        if not item:
            return
        self.title.set_text(item.get("name", ""))
        artists = ", ".join(a["name"] for a in item.get("artists", []))
        self.artist.set_text(artists or (item.get("show") or {}).get("name", ""))
        self.duration = item.get("duration_ms", 0)
        self.progress = state.get("progress_ms") or 0
        self.last_tick = time.monotonic()
        self.seek_bar.setRange(0, self.duration)
        self.total.setText(fmt(self.duration))
        self._show_progress()
        images = (item.get("album") or {}).get("images") or item.get("images") or []
        if item.get("uri") != getattr(self, "track_uri", None):
            self.track_uri = item.get("uri")
            if self.isVisible() and self.lists.currentIndex() == 2:
                self.load_queue()
        url = images[min(1, len(images) - 1)]["url"] if images else None
        if url != self.art_url:
            self.art_url = url
            if not url:
                self._set_art(None)
            else:
                def got(data, wanted=url):
                    pm = app_pixmap(168)
                    if wanted == self.art_url and pm.loadFromData(data):
                        self._set_art(pm)

                self.run(lambda: self.api.image(url), got, lambda _: None)

    def _set_art(self, pm):
        dpr = max(2.0, self.devicePixelRatioF())
        self.art.setPixmap(rounded(pm or app_pixmap(256), 84, 8, dpr))

    def _set_playing(self, playing):
        self.playing = playing
        self.last_tick = time.monotonic()
        self.play_button.set_kind("pause" if playing else "play")
        self.changed.emit()

    def _show_progress(self):
        if not self.seek_bar.dragging:
            self.seek_bar.setValue(int(self.progress))
        self.elapsed.setText(fmt(self.seek_bar.value()))

    def _tick(self):
        now = time.monotonic()
        if self.playing and self.duration:
            self.progress = min(self.duration, self.progress + (now - self.last_tick) * 1000)
        self.last_tick = now
        self._show_progress()

    # ---------- window ----------
    def rebuild_bar(self):
        old = self.bar
        old.hide()
        self.volume_bar.valueChanged.disconnect(old._mirror_volume)
        self.changed.disconnect(old.sync)
        old.deleteLater()
        self.bar = MiniBar(self, STYLE)
        self.bar.setVisible(self.api.config.get("bar", True))

    def set_bar(self, on):
        self.api.config["bar"] = on
        self.api._save()
        self.bar.setVisible(on)
        self.bar_action.setChecked(on)

    def show_near_tray(self):
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area, full = screen.availableGeometry(), screen.geometry()
        x = area.right() - WIDTH - 11
        y = area.bottom() - HEIGHT - 11
        if area.top() > full.top():  # taskbar on top
            y = area.top() + 12
        if area.left() > full.left():  # taskbar on the left
            x = area.left() + 12
        self.move(x, max(area.top(), y))
        self.show()
        self.raise_()
        self.activateWindow()
        self.refresh()

    def toggle_visible(self):
        # Clicking the tray icon deactivates (and hides) us first; don't instantly reopen.
        if self.isVisible():
            self.hide()
        elif time.monotonic() - self.hidden_at > 0.3:
            self.show_near_tray()

    def showEvent(self, e):
        self.poll_timer.setInterval(2000)
        super().showEvent(e)

    def hideEvent(self, e):
        self.hidden_at = time.monotonic()
        bar_open = getattr(self, "bar", None) and self.bar.isVisible()
        self.poll_timer.setInterval(3000 if bar_open else 15000)
        super().hideEvent(e)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and not self.isActiveWindow():
            QTimer.singleShot(100, self._hide_if_inactive)

    def _hide_if_inactive(self):
        # Stay open during first-time setup, when the user is in the browser copying the ID.
        if (self.pages.currentIndex() == 1 and not self.isActiveWindow()
                and QApplication.activePopupWidget() is None):
            self.hide()


def startup_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --hidden'
    return None


def startup_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, "spleek")
        return True
    except OSError:
        return False


def set_startup(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, "spleek", 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, "spleek")
            except OSError:
                pass


def main():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("spleek.app")
    app = QApplication(sys.argv)
    app.setApplicationName("spleek")
    app.setQuitOnLastWindowClosed(False)

    socket = QLocalSocket()  # single instance
    socket.connectToServer("spleek-single-instance")
    if socket.waitForConnected(200):
        return 0
    QLocalServer.removeServer("spleek-single-instance")
    server = QLocalServer()
    server.listen("spleek-single-instance")

    api = Spotify()
    popup = Popup(api)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), popup.show_near_tray()))

    tray = QSystemTrayIcon(app_icon())
    tray.setToolTip("spleek")
    menu = QMenu()
    menu.setStyleSheet(STYLE)
    menu.addAction("Open spleek", popup.show_near_tray)
    popup.bar = MiniBar(popup, STYLE)
    popup.bar_action = QAction("Taskbar widget", menu, checkable=True)
    popup.bar_action.toggled.connect(popup.set_bar)
    menu.addAction(popup.bar_action)
    menu.addSeparator()
    menu.addAction("Play / pause", popup.toggle_play)
    menu.addAction("Next", lambda: api.logged_in and popup.command(api.next))
    menu.addAction("Previous", lambda: api.logged_in and popup.command(api.previous))
    menu.addSeparator()
    if sys.platform == "win32" and startup_command():
        startup = QAction("Start with Windows", menu, checkable=True)
        startup.setChecked(startup_enabled())
        startup.toggled.connect(set_startup)
        menu.addAction(startup)
    menu.addAction("Disconnect account", popup.disconnect_spotify)

    def quit_app():
        api.cancel_login()
        tray.hide()
        app.quit()

    menu.addAction("Quit", quit_app)
    tray.setContextMenu(menu)

    def activated(reason):
        if reason == QSystemTrayIcon.Trigger:
            popup.toggle_visible()
        elif reason == QSystemTrayIcon.MiddleClick:
            popup.toggle_play()

    tray.activated.connect(activated)

    def tooltip():
        item = (popup.state or {}).get("item")
        tray.setToolTip(f"spleek · {item['name']}"[:120] if item else "spleek")

    tip = QTimer(interval=3000, timeout=tooltip)
    tip.start()
    tray.show()
    popup.set_bar(api.config.get("bar", True))
    if "--hidden" not in sys.argv:
        popup.show_near_tray()
    return app.exec()
