import pytest
from PIL import Image

from img_tools.resizer import load_resized, save_resized


@pytest.mark.parametrize("ext", ["png", "jpg", "bmp", "gif", "webp", "tiff", "ico", "tga"])
def test_static_formats(tmp_path, ext):
    source = tmp_path / f"a.{ext}"
    Image.new("RGB", (64, 64), "red").save(source)
    out = save_resized(*load_resized(source), tmp_path / f"b.{ext}")
    with Image.open(out) as img:
        assert img.size == (256, 256)


@pytest.mark.parametrize("ext", ["gif", "webp", "png"])
def test_animation_keeps_frames_timing_and_transparency(tmp_path, ext):
    frames = []
    for x in (0, 16):
        frame = Image.new("RGBA", (32, 32))
        frame.paste((255, 0, 0, 255), (x, 0, x + 8, 8))
        frames.append(frame)
    source = tmp_path / f"a.{ext}"
    frames[0].save(source, save_all=True, append_images=frames[1:], duration=[70, 200], loop=0, disposal=2,
                   lossless=True, kmin=1, kmax=1)

    out = save_resized(*load_resized(source), tmp_path / f"b.{ext}")
    result, durations, loop = load_resized(out)
    assert len(result) == 2 and durations == [70, 200] and loop == 0
    # второй кадр: квадрат переехал, след первого не остался
    assert result[1].getpixel((4, 4))[3] == 0
    assert result[1].getpixel((132, 4)) == (255, 0, 0, 255)


def test_keep_ratio_and_stretch(tmp_path):
    source = tmp_path / "a.png"
    Image.new("RGBA", (64, 32), "red").save(source)
    assert load_resized(source)[0][0].getpixel((128, 10))[3] == 0
    assert load_resized(source, keep_ratio=False)[0][0].getpixel((128, 10))[3] == 255
