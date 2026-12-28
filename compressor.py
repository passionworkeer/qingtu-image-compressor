"""Local batch compression; source files are opened read-only."""
from __future__ import annotations

import csv
import errno
import hashlib
import io
import math
import os
import shutil
import stat
import struct
import tempfile
import threading
import unicodedata
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image, ImageCms, ImageOps, PngImagePlugin, UnidentifiedImageError
from pillow_heif import register_heif_opener

register_heif_opener(thumbnails=False)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".bmp",
                    ".dib", ".tif", ".tiff", ".gif", ".heic", ".heif", ".avif"}
UNSUPPORTED_IMAGES = {".raw", ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf",
                      ".rw2", ".psd", ".svg", ".ico", ".jxl", ".jp2", ".eps"}
SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "DIB", "TIFF", "GIF", "HEIF", "AVIF"}
SYSTEM_DIRECTORIES = {
    ".spotlight-v100", ".trashes", ".fseventsd", ".temporaryitems",
    ".documentrevisions-v100", "$recycle.bin", "system volume information",
    "lost+found",
}
SYSTEM_FILES = {
    ".ds_store", "thumbs.db", "desktop.ini", ".metadata_never_index",
    ".com.apple.timemachine.donotpresent", "icon\r",
}
VALID_SUFFIXES = {
    "JPEG": {".jpg", ".jpeg", ".jpe", ".jfif"}, "PNG": {".png"},
    "WEBP": {".webp"}, "BMP": {".bmp"}, "DIB": {".dib"},
    "TIFF": {".tif", ".tiff"}, "GIF": {".gif"},
    "HEIF": {".heic", ".heif"}, "AVIF": {".avif"},
}
CANONICAL_SUFFIX = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp",
                    "DIB": ".dib", "TIFF": ".tif", "GIF": ".gif", "HEIF": ".heic",
                    "AVIF": ".avif"}
FATAL_IO = {errno.ENOSPC, getattr(errno, "EDQUOT", 122), errno.EROFS}
DEVICE_IO = {
    errno.EIO, getattr(errno, "ENODEV", 19), getattr(errno, "ENXIO", 6),
    getattr(errno, "ESTALE", 116),
}
DEVICE_WINERRORS = {21, 1005, 1117, 1167}  # Not ready, bad volume, I/O device, disconnected.
MIN_QUALITY = 82
MAX_QUALITY = 95
MAX_IMAGE_PIXELS = 120_000_000


class Cancelled(Exception):
    pass


@dataclass
class BatchResult:
    output: Path
    report: Path
    total: int = 0
    processed: int = 0
    compressed: int = 0
    unchanged: int = 0
    other: int = 0
    preserved: int = 0
    errors: int = 0
    skipped: int = 0
    input_bytes: int = 0
    output_bytes: int = 0
    saved_bytes: int = 0
    cancelled: bool = False
    fatal_error: str = ""


def check_cancel(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise Cancelled()


def is_device_io_failure(exc: BaseException) -> bool:
    return getattr(exc, "errno", None) in DEVICE_IO or getattr(exc, "winerror", None) in DEVICE_WINERRORS


def fs_path(path: Path) -> Path:
    """Use extended Windows paths for I/O; keep ordinary paths in UI and reports."""
    if os.name != "nt":
        return path
    text = os.path.abspath(path)
    if text.startswith("\\\\?\\"):
        return Path(text)
    if text.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + text[2:])
    return Path("\\\\?\\" + text)


def is_appledouble_file(path: Path) -> bool:
    """Identify macOS AppleDouble sidecars without hiding a real image by name alone."""
    if not path.name.startswith("._"):
        return False
    try:
        with fs_path(path).open("rb") as handle:
            return handle.read(4) == b"\x00\x05\x16\x07"
    except OSError:
        return False


def is_link_like(entry, info) -> bool:
    """Skip path redirects, while allowing ordinary hydrated cloud files."""
    if entry.is_symlink():
        return True
    tag = getattr(info, "st_reparse_tag", 0)
    return bool(tag & 0x20000000)  # IO_REPARSE_TAG_NAME_SURROGATE: symlink/junction/mount.


def scan_folder(source: Path, cancel: threading.Event, emit: Callable):
    """Iterative walk: never follow symlinks or Windows junctions."""
    pending = [source]
    folders = []
    items = []
    reserved: dict[Path, set[str]] = {}
    while pending:
        check_cancel(cancel)
        folder = pending.pop()
        relative = folder.relative_to(source)
        try:
            with os.scandir(fs_path(folder)) as iterator:
                entries = sorted(iterator, key=lambda e: e.name.casefold())
            reserved[relative] = {name_key(e.name) for e in entries}
        except OSError as exc:
            if is_device_io_failure(exc):
                raise OSError(getattr(exc, "errno", errno.EIO),
                              f"源盘已断开或无法读取：{folder}") from exc
            items.append((relative, "error", str(exc)))
            continue
        for entry in entries:
            check_cancel(cancel)
            rel = relative / entry.name
            try:
                if name_key(entry.name) in SYSTEM_DIRECTORIES and entry.is_dir(follow_symlinks=False):
                    items.append((rel, "system", "系统索引或回收站目录，不读取其中内容"))
                    continue
                info = entry.stat(follow_symlinks=False)
                if is_link_like(entry, info):
                    items.append((rel, "skip", "链接或联接点未跟随，请单独选择实际文件夹"))
                elif entry.is_dir(follow_symlinks=False):
                    folders.append(rel)
                    pending.append(source / rel)
                elif entry.is_file(follow_symlinks=False):
                    items.append((rel, "file", ""))
                else:
                    items.append((rel, "skip", "不是普通文件"))
            except OSError as exc:
                if is_device_io_failure(exc):
                    raise OSError(getattr(exc, "errno", errno.EIO),
                                  f"源盘已断开或无法读取：{source / rel}") from exc
                items.append((rel, "error", str(exc)))
        emit({"type": "scan", "found": len(items)})
    return folders, items, reserved


def name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def shortened_name(stem: str, suffix: str = "", marker: str = "") -> str:
    """Keep generated names below conservative Windows/APFS component limits."""
    proposed = stem + marker + suffix
    if len(proposed.encode("utf-8")) <= 200:
        return proposed
    digest = hashlib.sha256(stem.encode("utf-8")).hexdigest()[:8]
    budget = 185 - len((marker + suffix).encode("utf-8"))
    raw = stem.encode("utf-8")[:max(1, budget)]
    while True:
        try:
            cut = raw.decode("utf-8")
            break
        except UnicodeDecodeError:
            raw = raw[:-1]
    return f"{cut}_{digest}{marker}{suffix}"


def new_output(parent: Path, source_name: str) -> Path:
    base = shortened_name(source_name, marker="_已压缩")
    index = 1
    while True:
        name = base if index == 1 else f"{base} ({index})"
        output = parent / name
        try:
            fs_path(output).mkdir()
            return output
        except FileExistsError:
            index += 1


def reserve_name(name: str, occupied: set[str]) -> str:
    path = Path(name)
    candidate = shortened_name(path.stem, path.suffix)
    index = 1
    while name_key(candidate) in occupied:
        tail = "_压缩" if index == 1 else f"_压缩{index}"
        candidate = shortened_name(path.stem, path.suffix, tail)
        index += 1
    occupied.add(name_key(candidate))
    return candidate


def publish_staged(temporary: Path, destination: Path, cancel: threading.Event,
                   platform_name: str | None = None) -> None:
    platform_name = os.name if platform_name is None else platform_name
    if platform_name == "nt":
        if destination.exists():
            raise FileExistsError(f"输出文件已存在：{destination.name}")
        os.rename(temporary, destination)
        return
    try:
        os.link(temporary, destination)
        temporary.unlink()
    except OSError as link_error:
        fallback_codes = {errno.EPERM, errno.EACCES, errno.EXDEV,
                          getattr(errno, "EOPNOTSUPP", 95), getattr(errno, "ENOTSUP", 95)}
        if link_error.errno not in fallback_codes:
            raise
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        published = True
        try:
            with os.fdopen(descriptor, "wb") as final, temporary.open("rb") as staged:
                while chunk := staged.read(1024 * 1024):
                    check_cancel(cancel)
                    final.write(chunk)
            published = False
            temporary.unlink()
        finally:
            if published:
                destination.unlink(missing_ok=True)


def write_file(destination: Path, cancel: threading.Event, *, data: bytes | None = None,
               source: Path | None = None) -> None:
    """Publish a complete file only. Windows rename refuses an existing target."""
    destination = fs_path(destination)
    source = fs_path(source) if source else None
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".img-", suffix=".part",
                                         delete=False) as out:
            temporary = Path(out.name)
            if data is not None:
                check_cancel(cancel)
                out.write(data)
            else:
                with source.open("rb") as inp:
                    while chunk := inp.read(1024 * 1024):
                        check_cancel(cancel)
                        out.write(chunk)
        check_cancel(cancel)
        publish_staged(temporary, destination, cancel)
        temporary = None
        if source:
            try:
                shutil.copystat(source, destination)
            except OSError:
                pass  # Contents are already safely published; timestamps are best effort.
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def source_identity(info) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size,
            getattr(info, "st_mtime_ns", int(info.st_mtime * 1_000_000_000)),
            getattr(info, "st_ctime_ns", int(info.st_ctime * 1_000_000_000)))


def write_verified(destination: Path, source: Path, initial_info, cancel: threading.Event,
                   *, data: bytes | None = None) -> None:
    """Publish output only when the source stayed unchanged throughout processing."""
    write_file(destination, cancel, data=data, source=source)
    try:
        current = fs_path(source).stat()
        if source_identity(current) != source_identity(initial_info):
            raise OSError(errno.EAGAIN, "源文件在处理期间发生变化，请等待复制完成后重试")
    except Exception:
        fs_path(destination).unlink(missing_ok=True)
        raise


def prepare_image(opened: Image.Image) -> tuple[Image.Image, bytes | None, str]:
    im = ImageOps.exif_transpose(opened)
    has_alpha = "A" in im.getbands() or "transparency" in im.info
    mode = "RGBA" if has_alpha else "RGB"
    profile = im.info.get("icc_profile")
    metadata_note = ""
    if profile:
        try:
            srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            if im.mode == "RGB" and has_alpha:
                im = im.convert("RGBA")  # Materialize PNG tRNS before LittleCMS transforms RGB.
            # CMYK and LAB must be converted with their source profile before RGB conversion.
            if im.mode not in ("RGB", "RGBA", "CMYK", "LAB"):
                im = im.convert(mode)
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                          srgb, outputMode=mode)
            profile = srgb.tobytes()
        except (OSError, ValueError, ImageCms.PyCMSError):
            im = im.convert(mode)
            profile = None
            metadata_note = "无效 ICC 色彩配置已移除"
    elif im.mode != mode:
        im = im.convert(mode)
    # Avoid accidentally carrying EXIF, thumbnails, or PNG text into each trial encode.
    im.info.clear()
    return im, profile, metadata_note


def valid_icc_profile(profile: bytes | None) -> bool:
    if not profile:
        return True
    try:
        ImageCms.ImageCmsProfile(io.BytesIO(profile))
        return True
    except (OSError, ValueError, ImageCms.PyCMSError):
        return False


def check_pixel_limit(image: Image.Image) -> None:
    pixels = image.width * image.height
    if pixels > MAX_IMAGE_PIXELS:
        raise ValueError(f"图片像素总数 {pixels:,} 超过安全上限 {MAX_IMAGE_PIXELS:,}")


def png_colour_info(info) -> PngImagePlugin.PngInfo:
    chunks = PngImagePlugin.PngInfo()
    if "gamma" in info:
        chunks.add(b"gAMA", struct.pack(">I", round(info["gamma"] * 100000)))
    if "chromaticity" in info:
        chunks.add(b"cHRM", struct.pack(">8I", *(round(v * 100000) for v in info["chromaticity"])))
    if "srgb" in info:
        chunks.add(b"sRGB", bytes([info["srgb"]]))
    return chunks


def high_bit_depth(opened: Image.Image, source: Path) -> bool:
    if opened.mode in {"I", "F"} or opened.mode.startswith("I;16"):
        return True
    if opened.info.get("bit_depth", 8) > 8:
        return True
    if opened.format == "TIFF":
        bits = opened.tag_v2.get(258, (8,))
        if max(bits if isinstance(bits, tuple) else (bits,)) > 8:
            return True
    if opened.format == "PNG":
        with source.open("rb") as handle:
            header = handle.read(25)
        return len(header) == 25 and header[24] > 8
    return False


def encode_image(im: Image.Image, fmt: str, quality: int, profile: bytes | None,
                 pnginfo=None) -> bytes:
    options = {"icc_profile": profile} if profile else {}
    if fmt == "JPEG":
        options.update(quality=quality, optimize=True, progressive=True, subsampling=0)
    elif fmt == "WEBP":
        options.update(quality=quality, method=6, exact=True)
    else:
        options.update(optimize=True, compress_level=9, pnginfo=pnginfo)
    with io.BytesIO() as buffer:
        try:
            im.save(buffer, format=fmt, **options)
        except OSError as exc:
            if fmt != "JPEG" or "broken data stream" not in str(exc):
                raise
            # Noisy 4:4:4 images can exceed Pillow's optimized JPEG buffer.
            # Baseline coding uses the same quantization/colour sampling and
            # changes storage efficiency, not the requested pixel quality.
            buffer.seek(0)
            buffer.truncate()
            im.save(buffer, format=fmt, **dict(options, optimize=False, progressive=False))
        return buffer.getvalue()


def _fit_at_size(im: Image.Image, fmt: str, profile: bytes | None, target: int,
                 cancel: threading.Event, pnginfo) -> tuple[bytes | None, int]:
    """Return the best fit, or just the encoded length for the next resize."""
    check_cancel(cancel)
    data = encode_image(im, fmt, MAX_QUALITY, profile, pnginfo)
    if len(data) <= target:
        return data, len(data)
    if fmt not in {"JPEG", "WEBP"}:
        return None, len(data)
    # An oversized photo can be tens of MB. Release it before encoding again.
    del data
    check_cancel(cancel)
    best = encode_image(im, fmt, MIN_QUALITY, profile, pnginfo)
    if len(best) > target:
        return None, len(best)
    low, high = MIN_QUALITY + 1, MAX_QUALITY - 1
    while low <= high:
        check_cancel(cancel)
        middle = (low + high) // 2
        trial = encode_image(im, fmt, middle, profile, pnginfo)
        if len(trial) <= target:
            best, low = trial, middle + 1
        else:
            high = middle - 1
    return best, len(best)


def fit_image(im: Image.Image, fmt: str, profile: bytes | None, target: int,
              cancel: threading.Event, pnginfo=None) -> tuple[bytes, tuple[int, int]]:
    """Search quality first, then resize from original pixels (no repeated JPEG loss)."""
    if fmt == "WEBP":
        check_cancel(cancel)
        with io.BytesIO() as buffer:
            im.save(buffer, format="WEBP", lossless=True, quality=90, method=6,
                    exact=True, **({"icc_profile": profile} if profile else {}))
            lossless = buffer.getvalue()
        if len(lossless) <= target:
            return lossless, im.size
        del lossless
    current = im
    try:
        for _ in range(35):
            data, encoded_size = _fit_at_size(current, fmt, profile, target, cancel, pnginfo)
            if data is not None:
                return data, current.size
            check_cancel(cancel)
            ratio = min(0.90, max(0.10, math.sqrt(target / encoded_size) * 0.95))
            size = tuple(max(1, int(side * ratio)) for side in current.size)
            if size == current.size:
                break
            if current is not im:
                current.close()
            current = im.resize(size, Image.Resampling.LANCZOS)
        raise ValueError("无法在目标大小内生成可用图片，已保留原件")
    finally:
        if current is not im:
            current.close()


def _requires_native_png_trial(opened: Image.Image) -> bool:
    # For an ordinary RGB(A) image, fit_image already tries these exact
    # full-size pixels and color chunks first. Palette, tRNS and ICC inputs
    # may change representation during prepare_image, so try them natively.
    return (opened.mode not in {"RGB", "RGBA"} or "transparency" in opened.info
            or bool(opened.info.get("icc_profile")))


def process_file(source: Path, destination: Path, target: int, occupied: set[str],
                 cancel: threading.Event):
    source = fs_path(source)
    link_info = source.lstat()
    if is_link_like(source, link_info):
        raise ValueError("文件在扫描后变成了链接，已拒绝读取")
    initial_info = source.stat()
    before = initial_info.st_size
    if is_appledouble_file(source):
        return None, "macOS 元数据已跳过", "外接盘的 AppleDouble 元数据，不是真实图片", before, 0
    if name_key(source.name) in SYSTEM_FILES:
        return None, "系统文件已跳过", "操作系统生成的辅助文件，不复制到结果文件夹", before, 0
    ext = source.suffix.lower()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        try:
            opened_context = Image.open(source)
        except UnidentifiedImageError:
            if ext in IMAGE_EXTENSIONS:
                raise
            if ext in UNSUPPORTED_IMAGES:
                return None, "不支持已跳过", "解码器无法确认是有效图片，未复制到结果文件夹", before, 0
            return None, "非图片已跳过", "非图片，不复制到结果文件夹", before, 0
        with opened_context as opened:
            check_pixel_limit(opened)
            original_format = opened.format or ""
            if original_format not in SUPPORTED_FORMATS:
                opened.load()
                write_verified(destination, source, initial_info, cancel)
                return destination, "保留未压缩", f"暂不支持 {original_format or '此'} 图片格式", before, before
            frames = getattr(opened, "n_frames", 1)
            if frames > 1:
                for frame in range(frames):
                    check_cancel(cancel)
                    opened.seek(frame)
                    check_pixel_limit(opened)
                    opened.load()
                write_verified(destination, source, initial_info, cancel)
                note = f"多帧/多页图片（{frames} 帧），保留全部内容"
                if before > target:
                    note += "；超过目标大小"
                return destination, "保留未压缩", note, before, before
            opened.load()
            if before <= target:
                if ext not in VALID_SUFFIXES[original_format]:
                    corrected = reserve_name(destination.stem + CANONICAL_SUFFIX[original_format], occupied)
                    destination = destination.with_name(corrected)
                write_verified(destination, source, initial_info, cancel)
                note = "小于或等于目标，原样复制"
                if ext not in VALID_SUFFIXES[original_format]:
                    note += f"；扩展名修正为 {CANONICAL_SUFFIX[original_format]}"
                return destination, "已达标", note, before, before
            check_cancel(cancel)
            if high_bit_depth(opened, source):
                write_verified(destination, source, initial_info, cancel)
                return destination, "保留未压缩", "高位深图片保留原件，避免降至 8 位导致色阶损失；超过目标大小", before, before
            metadata_note = ""
            pnginfo = png_colour_info(opened.info) if original_format == "PNG" else None
            if original_format == "PNG" and _requires_native_png_trial(opened):
                # Preserve palette, transparency and colour metadata before considering resize.
                with ImageOps.exif_transpose(opened) as native:
                    keep = {key: value for key, value in native.info.items()
                            if key in {"transparency", "icc_profile"}}
                    if not valid_icc_profile(keep.get("icc_profile")):
                        keep.pop("icc_profile", None)
                        metadata_note = "无效 ICC 色彩配置已移除"
                    native.info.clear()
                    native.info.update(keep)
                    native_width, native_height = native.size
                    check_cancel(cancel)
                    lossless = encode_image(native, "PNG", MAX_QUALITY, keep.get("icc_profile"), pnginfo)
                if len(lossless) <= target:
                    if ext != ".png":
                        destination = destination.with_name(reserve_name(destination.stem + ".png", occupied))
                    write_verified(destination, source, initial_info, cancel, data=lossless)
                    note = f"{native_width}×{native_height}；原尺寸无损优化（方向已校正）"
                    if metadata_note:
                        note += f"；{metadata_note}"
                    return destination, "已压缩", note, before, len(lossless)
                del lossless
            check_cancel(cancel)
            im, profile, prepared_note = prepare_image(opened)
            metadata_note = prepared_note or metadata_note
            if profile:
                pnginfo = None  # Pixels/profile were converted to sRGB together.
    try:
        if original_format == "PNG":
            fmt, suffix = "PNG", ".png"
        elif original_format == "WEBP":
            fmt, suffix = "WEBP", ".webp"
        elif im.mode == "RGBA":
            fmt, suffix = "PNG", ".png"
        else:
            fmt, suffix = "JPEG", ".jpg"
        original_size = im.size
        data, size = fit_image(im, fmt, profile, target, cancel, pnginfo)
        if len(data) > target:
            raise ValueError("编码结果超过目标大小")
        same_format = original_format == fmt and (
            (fmt == "JPEG" and ext in {".jpg", ".jpeg", ".jpe", ".jfif"}) or ext == suffix
        )
        if not same_format:
            name = reserve_name(destination.stem + suffix, occupied)
            destination = destination.with_name(name)
        write_verified(destination, source, initial_info, cancel, data=data)
        note = f"{original_size[0]}×{original_size[1]} → {size[0]}×{size[1]}"
        if original_format == "PNG" and original_size == size:
            note += "；原尺寸无损优化（方向已校正）"
        if fmt == "JPEG":
            note += f"；质量 {MIN_QUALITY}–{MAX_QUALITY}，4:4:4 色彩采样"
        elif fmt == "WEBP":
            note += f"；先尝试无损，必要时质量 {MIN_QUALITY}–{MAX_QUALITY}"
        if not same_format:
            note += f"；转为 {fmt}"
        if metadata_note:
            note += f"；{metadata_note}"
        return destination, "已压缩", note, before, len(data)
    finally:
        im.close()


def csv_cell(value):
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def normalize_sources(source) -> tuple[Path, str, list[Path] | None]:
    if isinstance(source, (str, os.PathLike)):
        raw = Path(source).expanduser().absolute()
        try:
            info = fs_path(raw).lstat()
        except FileNotFoundError:
            raise ValueError("请选择存在的图片或文件夹") from None
        if is_link_like(fs_path(raw), info):
            raise ValueError("不能直接处理链接，请选择其实际文件或文件夹")
        path = raw.resolve()
        if fs_path(path).is_dir():
            return path, path.name, None
        if fs_path(path).is_file():
            return path.parent, path.stem, [path]
        raise ValueError("请选择存在的图片或文件夹")
    try:
        raw_paths = [Path(item).expanduser().absolute() for item in source]
        if any(is_link_like(fs_path(path), fs_path(path).lstat()) for path in raw_paths):
            raise ValueError("不能直接处理链接，请选择其实际文件或文件夹")
        paths = list(dict.fromkeys(path.resolve() for path in raw_paths))
    except (TypeError, ValueError, FileNotFoundError):
        raise ValueError("请选择图片或文件夹") from None
    if not paths or any(not fs_path(path).is_file() for path in paths):
        raise ValueError("一次可选择一个文件夹，或同一目录中的一张/多张图片")
    parents = {path.parent for path in paths}
    if len(parents) != 1:
        raise ValueError("多张图片需位于同一个文件夹；也可以选择它们的共同文件夹")
    return paths[0].parent, "所选图片", paths


def run_batch(source, target_bytes: int = 1_000_000,
              cancel: threading.Event | None = None,
              emit: Callable[[dict], None] | None = None,
              output_parent: str | os.PathLike | None = None) -> BatchResult:
    if not isinstance(target_bytes, int) or target_bytes < 10_000:
        raise ValueError("目标大小至少为 0.01 MB")
    root, source_name, selected = normalize_sources(source)
    if root.parent == root:
        raise ValueError("请选择磁盘内的文件夹，不能直接选择磁盘根目录")
    if output_parent is not None:
        destination_parent = Path(output_parent).expanduser().absolute()
        try:
            info = fs_path(destination_parent).lstat()
        except (FileNotFoundError, OSError):
            raise ValueError("导出位置不存在或无法访问，请重新选择") from None
        if is_link_like(fs_path(destination_parent), info) or not fs_path(destination_parent).is_dir():
            raise ValueError("导出位置必须是可访问的实际文件夹")
        destination_parent = destination_parent.resolve()
        if selected is None and (destination_parent == root or destination_parent.is_relative_to(root)):
            raise ValueError("导出位置不能位于源文件夹内部，请选择本机上的其他文件夹")
    else:
        destination_parent = root if selected is not None else root.parent
    cancel = cancel if cancel is not None else threading.Event()
    emit = emit or (lambda event: None)
    if selected is None:
        folders, items, reserved = scan_folder(root, cancel, emit)
    else:
        folders = []
        items = [(path.relative_to(root), "file", "") for path in sorted(selected, key=lambda p: name_key(p.name))]
        reserved = {Path("."): {name_key(entry.name) for entry in fs_path(root).iterdir()}}
    check_cancel(cancel)
    output = new_output(destination_parent, source_name)
    report = output / reserve_name("_压缩报告.csv", reserved.setdefault(Path("."), set()))
    result = BatchResult(output=output, report=report, total=len(items))
    emit({"type": "start", "total": result.total, "output": str(output)})
    with fs_path(report).open("x", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["原文件", "输出文件", "状态", "原大小(字节)", "新大小(字节)",
                         "目标大小(字节)", "说明"])
        try:
            for folder in folders:
                check_cancel(cancel)
                try:
                    fs_path(output / folder).mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    result.errors += 1
                    writer.writerow([csv_cell(folder), "", "异常", 0, 0, target_bytes, csv_cell(exc)])
                    if exc.errno in FATAL_IO:
                        result.fatal_error = f"无法创建目录，任务已停止：{exc}"
                        break
            for relative, kind, detail in items:
                if result.fatal_error:
                    break
                check_cancel(cancel)
                emit({"type": "current", "path": str(relative)})
                src, dst = root / relative, output / relative
                before = after = 0
                if kind != "file":
                    status = "系统目录已跳过" if kind == "system" else "跳过" if kind == "skip" else "异常"
                    note = detail
                    if kind == "system":
                        result.other += 1
                    else:
                        result.skipped += kind == "skip"
                        result.errors += kind == "error"
                    shown_dst = ""
                else:
                    try:
                        before = fs_path(src).stat().st_size
                        dst, status, note, before, after = process_file(
                            src, dst, target_bytes, reserved.setdefault(relative.parent, set()), cancel)
                        shown_dst = str(dst.relative_to(output)) if dst is not None else ""
                        if status == "已压缩":
                            result.compressed += 1
                        elif status == "已达标":
                            result.unchanged += 1
                        elif status == "保留未压缩":
                            result.preserved += 1
                        elif status == "不支持已跳过":
                            result.skipped += 1
                        else:
                            result.other += 1
                    except Cancelled:
                        raise
                    except Exception as exc:
                        result.errors += 1
                        status, shown_dst = "异常", ""
                        note = f"{type(exc).__name__}: {exc}；异常文件已跳过，未复制到结果文件夹"
                        if getattr(exc, "errno", None) in FATAL_IO:
                            result.fatal_error = f"写入失败，任务已停止：{exc}"
                        elif is_device_io_failure(exc):
                            result.fatal_error = f"存储设备已断开或读写失败，任务已停止：{exc}"
                result.processed += 1
                result.input_bytes += before
                result.output_bytes += after
                if shown_dst:
                    result.saved_bytes += max(0, before - after)
                row = [relative, shown_dst, status, before, after, target_bytes, note]
                writer.writerow([csv_cell(value) for value in row])
                handle.flush()
                emit({"type": "file", "path": str(relative), "output": shown_dst, "status": status,
                      "before": before, "after": after, "note": note, "done": result.processed,
                      "total": result.total, "saved": result.saved_bytes})
                if result.fatal_error:
                    break
        except Cancelled:
            result.cancelled = True
        finally:
            summary = f"已处理 {result.processed}/{result.total}；压缩 {result.compressed}；已达标 {result.unchanged}；非图片已跳过 {result.other}；保留未压缩 {result.preserved}；异常 {result.errors}；跳过 {result.skipped}"
            end_status = "处理失败，副本未完整" if result.fatal_error else "已取消，副本不完整" if result.cancelled else "处理结束"
            writer.writerow(["【任务汇总】", "", end_status,
                             result.input_bytes, result.output_bytes, target_bytes, summary])
    return result
