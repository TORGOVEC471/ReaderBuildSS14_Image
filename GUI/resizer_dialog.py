"""Окно "Изменитель размера": любой файл -> тот же формат в 256x256."""
import tempfile
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QVBoxLayout
)

from GUI.qt_image_tool import pil_to_qimage
from GUI.styles import btn_style
from img_tools.resizer import load_resized, output_suffix, save_resized
from logger import logger


class ResizerDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Изменитель размера (256x256)")
        self.setMinimumSize(420, 480)
        self.setAcceptDrops(True)
        self.source = None
        self.result = None  # (кадры, длительности, loop)

        layout = QVBoxLayout(self)

        self.preview = QLabel('Перетащите файл сюда,\nвставьте (Ctrl+V) или нажмите "Выбрать файл"')
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumSize(280, 280)
        self.preview.setStyleSheet("background-color: #222222; color: #cccccc; border-radius: 8px;")
        layout.addWidget(self.preview)

        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        method_layout = QHBoxLayout()
        method_layout.addWidget(QLabel("Масштабирование:"))
        self.method = QComboBox()
        self.method.addItems(["Пиксель-арт (чёткие пиксели)", "Сглаживание (фото, рисунки)"])
        self.method.currentIndexChanged.connect(self.process)
        method_layout.addWidget(self.method)
        layout.addLayout(method_layout)

        self.keep_ratio = QCheckBox("Сохранять пропорции (пустые поля прозрачные)")
        self.keep_ratio.setChecked(True)
        self.keep_ratio.toggled.connect(self.process)
        layout.addWidget(self.keep_ratio)

        buttons = QHBoxLayout()
        btn_open = QPushButton("📂 Выбрать файл")
        btn_open.setStyleSheet(btn_style)
        btn_open.clicked.connect(self.choose_file)
        self.btn_save = QPushButton("💾 Сохранить 256x256")
        self.btn_save.setStyleSheet(btn_style)
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self.save)
        buttons.addWidget(btn_open)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        QShortcut(QKeySequence.StandardKey.Paste, self, self.paste)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Выберите картинку", "",
            "Картинки (*.png *.apng *.jpg *.jpeg *.gif *.webp *.bmp *.tif *.tiff *.ico *.tga);;Все файлы (*)")
        if path:
            self.open_file(Path(path))

    def dragEnterEvent(self, event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if files:
            self.open_file(Path(files[0]))

    def paste(self):
        """Ctrl+V: скопированный файл или картинка из буфера (например, скриншот)."""
        data = QApplication.clipboard().mimeData()
        files = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
        if files:
            self.open_file(Path(files[0]))
        elif data.hasImage():
            path = Path(tempfile.gettempdir()) / "clipboard.png"
            if QApplication.clipboard().image().save(str(path), "PNG"):
                self.open_file(path)

    def open_file(self, path: Path):
        self.source = path
        self.process()

    def process(self):
        if not self.source:
            return
        try:
            self.result = load_resized(self.source,
                                       smooth=self.method.currentIndex() == 1,
                                       keep_ratio=self.keep_ratio.isChecked())
        except Exception as e:
            logger.warning(f"Не удалось открыть {self.source}: {e}")
            self.result = None
            self.btn_save.setEnabled(False)
            self.preview.setText("Не удалось открыть файл")
            self.info.setText(str(e))
            return

        frames = self.result[0]
        self.preview.setPixmap(QPixmap.fromImage(pil_to_qimage(frames[0])))
        animated = f", кадров: {len(frames)} (показан первый)" if len(frames) > 1 else ""
        self.info.setText(f"{self.source.name} → 256x256{animated}")
        self.btn_save.setEnabled(True)

    def save(self):
        suffix = output_suffix(self.source.suffix)
        default = self.source.with_name(f"{self.source.stem}_256x256{suffix}")
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", str(default), f"*{suffix}")
        if not path:
            return
        try:
            saved = save_resized(*self.result, Path(path))
        except Exception as e:
            logger.error(f"Не удалось сохранить {path}: {e}")
            QMessageBox.critical(self, "Ошибка", f"Не удалось сохранить:\n{e}")
            return
        QMessageBox.information(self, "Успех", f"Файл сохранён:\n{saved}")
