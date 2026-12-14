import os
import sys
import glob
import platform
from datetime import datetime
import logging
from config import BASE_DIR, DATA_FILE
from version import APP_VERSION

ORG_NAME = "TorgovecNoComp"
APP_TITLE = "ReaderBuildSS14"


def _log_startup_info(logger: logging.Logger, log_path) -> None:
    """Пишет стартовую информацию в самое начало лог-файла."""
    is_frozen = getattr(sys, "frozen", False)
    run_mode = "frozen (exe)" if is_frozen else "source (python)"

    lines = [
        "=" * 60,
        f"Запуск {APP_TITLE} v{APP_VERSION}",
        f"Организация: {ORG_NAME}",
        f"Режим запуска: {run_mode}",
        f"ОС: {platform.platform()}",
        f"Python: {platform.python_version()}",
        f"BASE_DIR: {BASE_DIR}",
        f"DATA_FILE: {DATA_FILE}",
        f"Лог-файл: {log_path}",
        "=" * 60,
    ]
    for line in lines:
        logger.info(line)


def setup_logger(logger_name: str = APP_TITLE) -> logging.Logger:
    # 1. Создаем папку Logs, если она не существует
    folder_path_log = BASE_DIR / "Logs"
    folder_path_log.mkdir(exist_ok=True)

    # 2. Формируем уникальное имя файла на основе текущего времени запуска
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_filename = f"app_{timestamp}.log"
    log_path = folder_path_log / log_filename

    # 3. Настраиваем логирование
    logging.basicConfig(
        filename=log_path,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] — %(message)s",
        encoding="utf-8",
        force=True,
    )

    # Получаем логгер ПОСЛЕ базовой настройки
    logger = logging.getLogger(logger_name)

    # 4. Первыми строками пишем информацию о приложении и системе
    _log_startup_info(logger, log_path)

    # 5. Очистка старых файлов: оставляем максимум 5 последних
    log_files = sorted(
        glob.glob(os.path.join(folder_path_log, "app_*.log")),
        key=os.path.getmtime,
    )

    if len(log_files) > 5:
        files_to_delete = log_files[:-5]
        for old_file in files_to_delete:
            try:
                os.remove(old_file)
                logger.info(f"Удален старый лог-файл: {old_file}")
            except Exception as e:
                logger.warning(f"Не удалось удалить файл {old_file}: {e}")

    return logger


logger = setup_logger()

if __name__ == "__main__":
    logger.info("Проверка работы логгера.")
    logger.warning("Это предупреждение (warning).")
    logger.error("Это сообщение об ошибке (error).")
    print("Логирование настроено. Проверьте папку Logs.")