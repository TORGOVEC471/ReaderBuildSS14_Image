"""Проверка и установка обновлений из GitHub Releases (без интерфейса)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from config import BASE_DIR
from logger import logger
from version import APP_VERSION

API_URL = "https://api.github.com/repos/TORGOVEC471/ReaderBuildSS14_Image/releases/latest"
EXE_NAME = "ReaderBuildSS14.exe"
STATE_FILE = BASE_DIR / "update.json"
TEMP_PREFIX = "ReaderBuildSS14_update_"


def parse_version(text: str) -> tuple:
    """'v1.0.10' -> (1, 0, 10). Сравнивать строки нельзя: '1.0.10' < '1.0.9'."""
    core = str(text).strip().lstrip("vV").split("-")[0]
    return tuple(int(part) for part in core.split("."))


def pick_asset(assets: list) -> dict | None:
    """Сначала сам .exe, затем .zip. Архивы .rar Python распаковать не умеет."""
    by_name = {a.get("name", "").lower(): a for a in assets}
    if EXE_NAME.lower() in by_name:
        return by_name[EXE_NAME.lower()]
    return next((a for name, a in by_name.items() if name.endswith(".zip")), None)


def check_for_update(current: str = APP_VERSION, timeout: float = 5) -> dict | None:
    """Возвращает сведения о новой версии или None, если обновляться не на что.

    Бросает OSError, если нет интернета или GitHub недоступен.
    """
    request = urllib.request.Request(API_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"ReaderBuildSS14/{current}",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        release = json.load(response)

    tag = release.get("tag_name", "")
    if parse_version(tag) <= parse_version(current):
        return None

    return {
        "version": tag.lstrip("vV"),
        "notes": release.get("body") or "",
        "page": release.get("html_url"),
        "asset": pick_asset(release.get("assets", [])),
    }


# --- Отложенное напоминание ---

def snooze(days: int) -> None:
    try:
        STATE_FILE.write_text(json.dumps({"snooze_until": time.time() + days * 86400}), encoding="utf-8")
    except OSError as e:
        logger.warning(f"Не удалось сохранить отсрочку обновления: {e}")


def is_snoozed() -> bool:
    try:
        return time.time() < json.loads(STATE_FILE.read_text(encoding="utf-8"))["snooze_until"]
    except (OSError, ValueError, KeyError, TypeError):
        return False


# --- Скачивание и установка ---

def download(asset: dict, progress=None) -> Path:
    """Скачивает файл в новую временную папку и проверяет размер и SHA-256."""
    folder = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX))
    target = folder / Path(asset["name"]).name
    digest = hashlib.sha256()
    done, total = 0, asset.get("size") or 0
    try:
        request = urllib.request.Request(asset["browser_download_url"],
                                         headers={"User-Agent": "ReaderBuildSS14"})
        with urllib.request.urlopen(request, timeout=30) as response, open(target, "wb") as out:
            while chunk := response.read(256 * 1024):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(100, done * 100 // total))

        if total and done != total:
            raise OSError("Файл скачан не полностью")
        expected = asset.get("digest") or ""
        if expected.startswith("sha256:") and expected[7:] != digest.hexdigest():
            raise OSError("Контрольная сумма не совпала")
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return target


def extract_exe(downloaded: Path) -> Path:
    """Из zip берётся только .exe, чтобы не затереть data.json и Saves/ пользователя."""
    if downloaded.suffix.lower() != ".zip":
        return downloaded
    result = downloaded.parent / EXE_NAME
    with zipfile.ZipFile(downloaded) as archive:
        member = next((n for n in archive.namelist()
                       if n.rsplit("/", 1)[-1].lower() == EXE_NAME.lower()), None)
        if member is None:
            raise OSError(f"В архиве нет {EXE_NAME}")
        with archive.open(member) as src, open(result, "wb") as out:
            shutil.copyfileobj(src, out)
    downloaded.unlink()
    return result


def replace_exe(new_exe: Path, current_exe: Path) -> None:
    """Запущенный .exe в Windows нельзя перезаписать, но можно переименовать."""
    old = current_exe.with_name(current_exe.name + ".old")
    old.unlink(missing_ok=True)
    os.replace(current_exe, old)
    try:
        shutil.move(new_exe, current_exe)
    except BaseException:
        current_exe.unlink(missing_ok=True)
        os.replace(old, current_exe)  # откат: остаёмся на прежней версии
        raise


def install(downloaded: Path) -> None:
    """Подменяет .exe и запускает новую версию. После вызова нужно закрыть программу."""
    current = Path(sys.executable)
    try:
        replace_exe(extract_exe(downloaded), current)
    finally:
        shutil.rmtree(downloaded.parent, ignore_errors=True)
    # Иначе новый процесс PyInstaller унаследует временную папку старого
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([str(current)], cwd=str(current.parent), env=env)


def cleanup_old() -> None:
    """Удаляет прежний .exe после обновления (если занят, получится при следующем запуске)."""
    if not getattr(sys, "frozen", False):
        return
    old = Path(sys.executable + ".old")
    try:
        old.unlink(missing_ok=True)
    except OSError as e:
        logger.info(f"Старая версия пока не удалена: {e}")
