"""Изменение размера любой картинки (в том числе анимированной) без интерфейса."""
from pathlib import Path

from PIL import Image, ImageOps, ImageSequence

TARGET = (256, 256)
# Расширение -> формат Pillow. Всё остальное сохраняется в PNG
FORMATS = {
    ".png": "PNG", ".apng": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".gif": "GIF",
    ".webp": "WEBP", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF",
    ".ico": "ICO", ".tga": "TGA",
}
ANIMATED = {"PNG", "GIF", "WEBP", "TIFF"}


def output_suffix(source_suffix: str) -> str:
    suffix = source_suffix.lower()
    return suffix if suffix in FORMATS else ".png"


def fit_frame(frame: Image.Image, size=TARGET, smooth=False, keep_ratio=True) -> Image.Image:
    """Приводит кадр ровно к size. keep_ratio: не искажать, поля прозрачные."""
    frame = frame.convert("RGBA")
    method = Image.Resampling.LANCZOS if smooth else Image.Resampling.NEAREST
    if not keep_ratio:
        return frame.resize(size, method)

    scale = min(size[0] / frame.width, size[1] / frame.height)
    new_size = (max(1, round(frame.width * scale)), max(1, round(frame.height * scale)))
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.paste(frame.resize(new_size, method),
                 ((size[0] - new_size[0]) // 2, (size[1] - new_size[1]) // 2))
    return canvas


def load_resized(path: Path, smooth=False, keep_ratio=True) -> tuple[list, list, int | None]:
    """Возвращает (кадры 256x256, длительности в мс, число повторов)."""
    frames, durations = [], []
    with Image.open(path) as img:
        loop = img.info.get("loop")
        for frame in ImageSequence.Iterator(img):
            frame.load()  # у webp длительность кадра появляется только после load()
            durations.append(frame.info.get("duration", 100))
            frames.append(fit_frame(ImageOps.exif_transpose(frame), smooth=smooth, keep_ratio=keep_ratio))
            if path.suffix.lower() == ".ico":
                break
    return frames, durations, loop


def save_resized(frames: list, durations: list, loop, target: Path) -> Path:
    fmt = FORMATS.get(target.suffix.lower())
    if fmt is None:
        target, fmt = target.with_suffix(".png"), "PNG"

    first, options = frames[0], {}
    if fmt == "JPEG":  # без прозрачности: поля и прозрачные места становятся белыми
        first = Image.alpha_composite(Image.new("RGBA", first.size, "white"), first).convert("RGB")
        options["quality"] = 95
    elif fmt == "WEBP":
        options["lossless"] = True
        if len(frames) > 1:  # без этого libwebp может потерять прозрачность (чёрный фон)
            options.update(kmin=1, kmax=1)
    elif fmt == "ICO":
        options["sizes"] = [TARGET]

    if len(frames) > 1 and fmt in ANIMATED:
        options.update(save_all=True, append_images=frames[1:])
        if fmt != "TIFF":
            options["duration"] = durations
            # GIF без loop проигрывается один раз: так и оставляем
            if loop is not None:
                options["loop"] = loop
            elif fmt != "GIF":
                options["loop"] = 1
        if fmt == "GIF":
            options["disposal"] = 2

    first.save(target, fmt, **options)
    return target
