"""Интерфейс обновления: проверка в фоне, окно с выбором, прогресс скачивания."""
import sys

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QMessageBox, QProgressDialog

import updater
from logger import logger
from version import APP_VERSION

POSTPONE = {"1 день": 1, "3 дня": 3, "1 неделю": 7, "1 месяц": 30}


class CheckThread(QThread):
    done = pyqtSignal(object, str)  # (информация или None, текст ошибки)

    def run(self):
        try:
            self.done.emit(updater.check_for_update(), "")
        except Exception as e:
            self.done.emit(None, str(e))


class DownloadThread(QThread):
    progress = pyqtSignal(int)
    done = pyqtSignal(object, str)

    def __init__(self, asset, parent=None):
        super().__init__(parent)
        self.asset = asset

    def run(self):
        try:
            self.done.emit(updater.download(self.asset, self.progress.emit), "")
        except Exception as e:
            self.done.emit(None, str(e))


class UpdateController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.checker = None
        self.manual = False

    def check(self, manual=False):
        """manual=False: тихая проверка при запуске. manual=True: по кнопке."""
        if not manual and updater.is_snoozed():
            return
        if self.checker and self.checker.isRunning():
            self.manual = self.manual or manual
            return
        self.manual = manual
        self.checker = CheckThread(self)
        self.checker.done.connect(self.on_checked)
        self.checker.start()

    def on_checked(self, info, error):
        if error:
            logger.info(f"Проверка обновлений не удалась: {error}")
            if self.manual:
                QMessageBox.warning(self.window, "Обновление",
                                    "Не удалось проверить обновления. Проверьте интернет.")
            return  # при запуске без интернета ничего не показываем
        if info is None:
            if self.manual:
                QMessageBox.information(self.window, "Обновление",
                                        f"У вас последняя версия ({APP_VERSION}).")
            return
        if QApplication.activeModalWidget() and not self.manual:
            QTimer.singleShot(3000, lambda: self.on_checked(info, ""))
            return
        self.offer(info)

    def offer(self, info):
        box = QMessageBox(self.window)
        box.setWindowTitle("Доступно обновление")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Вышла версия {info['version']} (у вас {APP_VERSION}).")
        if info["notes"]:
            box.setDetailedText(info["notes"])
        update_btn = box.addButton("Обновить", QMessageBox.ButtonRole.AcceptRole)
        later = {box.addButton(f"Через {label}", QMessageBox.ButtonRole.ActionRole): days
                 for label, days in POSTPONE.items()}
        box.addButton("Не сейчас", QMessageBox.ButtonRole.RejectRole)
        box.exec()

        clicked = box.clickedButton()
        if clicked in later:
            updater.snooze(later[clicked])
        elif clicked == update_btn:
            self.start_download(info)

    def start_download(self, info):
        # Из исходников (python main.py) подменять нечего: открываем страницу релиза
        if not (getattr(sys, "frozen", False) and sys.platform == "win32" and info["asset"]):
            QDesktopServices.openUrl(QUrl(info["page"]))
            return

        dialog = QProgressDialog("Скачивание обновления...", "", 0, 100, self.window)
        dialog.setCancelButton(None)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        dialog.setMinimumDuration(0)
        dialog.setValue(0)

        self.downloader = DownloadThread(info["asset"], self)
        self.downloader.progress.connect(dialog.setValue)
        self.downloader.done.connect(lambda path, err: self.finish(dialog, path, err))
        self.downloader.start()

    def finish(self, dialog, path, error):
        dialog.close()
        if not error:
            try:
                updater.install(path)
                QApplication.quit()
                return
            except Exception as e:
                error = str(e)
        logger.error(f"Ошибка обновления: {error}")
        QMessageBox.critical(self.window, "Обновление", f"Не удалось обновить:\n{error}")
