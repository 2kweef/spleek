from PySide6.QtWidgets import QApplication

from spleek.widgets import app_pixmap

app = QApplication([])
if not app_pixmap(256).save("spleek.ico", "ICO"):
    raise SystemExit("Could not write spleek.ico")
