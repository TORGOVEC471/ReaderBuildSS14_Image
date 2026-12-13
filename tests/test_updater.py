import io
import json
import zipfile

import pytest

import updater


def release(monkeypatch, tag, assets=()):
    body = json.dumps({"tag_name": tag, "html_url": "u", "assets": list(assets)}).encode()
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(body))


def test_version_compare(monkeypatch):
    release(monkeypatch, "v1.0.10")
    assert updater.check_for_update("1.0.9")["version"] == "1.0.10"
    assert updater.check_for_update("1.0.10") is None


def test_asset_choice():
    zip_, exe, rar = {"name": "a.zip"}, {"name": "ReaderBuildSS14.exe"}, {"name": "window.rar"}
    assert updater.pick_asset([rar, zip_, exe]) is exe
    assert updater.pick_asset([rar, zip_]) is zip_
    assert updater.pick_asset([rar]) is None


def test_snooze(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "STATE_FILE", tmp_path / "update.json")
    assert not updater.is_snoozed()
    updater.snooze(1)
    assert updater.is_snoozed()


def test_zip_gives_only_exe(tmp_path):
    path = tmp_path / "w.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("data.json", "[]")
        z.writestr("win/ReaderBuildSS14.exe", "new")
    assert updater.extract_exe(path).read_text() == "new"
    assert [p.name for p in tmp_path.iterdir()] == ["ReaderBuildSS14.exe"]


def test_replace_and_rollback(tmp_path):
    current, new = tmp_path / "app.exe", tmp_path / "new.exe"
    current.write_text("old")
    new.write_text("new")
    updater.replace_exe(new, current)
    assert current.read_text() == "new"
    assert (tmp_path / "app.exe.old").read_text() == "old"
    with pytest.raises(OSError):
        updater.replace_exe(tmp_path / "missing.exe", current)
    assert current.read_text() == "new"


def test_bad_checksum_removes_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.tempfile, "mkdtemp", lambda prefix: str(tmp_path / "t"))
    (tmp_path / "t").mkdir()
    monkeypatch.setattr(updater.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"abc"))
    with pytest.raises(OSError):
        updater.download({"name": "x.exe", "size": 3, "digest": "sha256:00",
                          "browser_download_url": "http://x"})
    assert not (tmp_path / "t").exists()
