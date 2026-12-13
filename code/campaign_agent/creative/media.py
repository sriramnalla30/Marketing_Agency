"""Ad images and video frames as small JPEGs. A file that cannot be read is skipped, never fatal."""
from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import tempfile
from pathlib import Path

LONGEST_SIDE = 768
MAX_IMAGES = 3
MAX_FRAMES = 3
MAX_WINDOWS = 8  # frames when every played stretch has to be seen
VIDEO_SUFFIXES = (".mp4", ".mov", ".webm")
DURATION = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
TIMEOUT_S = 60
LOUDEST = re.compile(r"max_volume: (-?\d+(?:\.\d+)?) dB")
SILENT_DB = -60.0  # nothing in the track comes above this: it is there and it is silent


def tools_missing() -> list[str]:
    """What has to be installed before any picture or video can be looked at."""
    missing = []
    try:
        import PIL.Image  # noqa: F401
    except ImportError:
        missing.append("Pillow")
    try:
        import imageio_ffmpeg

        imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, OSError, RuntimeError):
        missing.append("imageio-ffmpeg")
    return missing


class MediaLibrary:
    def __init__(self, dataset_dir: Path | str, cache_dir: Path | str):
        self.dataset_dir, self.cache_dir = Path(dataset_dir), Path(cache_dir)

    def shots(self, paths, windows=None, keep_top: float | None = None, *, max_images: int = MAX_IMAGES,
              every_window: bool = False, missed: list | None = None) -> list[tuple[str, bytes]]:
        """[(label, jpeg)]. `windows` are the (start_ms, end_ms) stretches of a video that actually played;
        `keep_top` is the percentage of the height that will be served, counted from the top. Whatever could not
        be shown is described in `missed`."""
        missed = [] if missed is None else missed
        found, images = [], 0
        for relative in paths or []:
            name = str(relative).rsplit("/", 1)[-1]
            path = self._resolve(relative)
            if path is None:
                missed.append(f"{name} was not found under the media folder")
                continue
            if path.suffix.lower() in VIDEO_SUFFIXES:
                for second in self._seconds(path, windows, every_window, missed):
                    data = _top(self._cached(path, second), keep_top)
                    if data:
                        found.append((_clock(second), data))
                    else:
                        missed.append(f"no frame at {_clock(second)} of {name}")
            elif images < max_images:
                data = _top(self._cached(path, None), keep_top)
                if data:
                    images += 1
                    found.append((f"image {images}", data))
                else:
                    missed.append(f"{name} could not be read")
            else:
                missed.append(f"{name} is beyond the first {max_images} images")
        return found

    def sound(self, paths) -> str | None:
        """What the ad's video tracks hold: "audible", "silent" or "none" (no audio track). None when there is no
        video, or one that cannot be measured."""
        heard = []
        for relative in paths or []:
            if not str(relative).lower().endswith(VIDEO_SUFFIXES):
                continue
            path = self._resolve(relative)
            result = self._ffmpeg(["-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"]) if path else None
            said = result.stderr.decode("utf-8", "replace") if result else ""
            loudest = LOUDEST.search(said)
            if loudest:
                heard.append("silent" if float(loudest.group(1)) <= SILENT_DB else "audible")
            else:
                heard.append("none" if "Video:" in said and "Audio:" not in said else None)
        if "audible" in heard:
            return "audible"
        if not heard or None in heard:
            return None
        return "silent" if "silent" in heard else "none"

    def _resolve(self, relative: str) -> Path | None:
        root = (self.dataset_dir / "media").resolve()
        path = (self.dataset_dir / relative).resolve()
        return path if path.is_relative_to(root) and path.is_file() else None

    def _seconds(self, path: Path, windows, every_window: bool, missed: list) -> list[float]:
        if windows:
            if len(windows) == 1:  # one stretch: look near its start, middle and end, not only the middle
                (start, end), = windows
                return sorted({round((start + (end - start) * part) / 1000, 1) for part in (0.25, 0.5, 0.75)})
            middles = sorted({round((start + end) / 2000, 1) for start, end in windows})
            limit = MAX_WINDOWS if every_window else MAX_FRAMES
            if len(middles) <= limit:
                return middles
            if every_window:
                missed.append(f"{len(middles) - limit} played stretches of {path.name} were not sampled")
            # evenly spread, always with the first and the last stretch
            return [middles[round(i * (len(middles) - 1) / (limit - 1))] for i in range(limit)]
        length = self._duration(path)
        if not length:
            missed.append(f"the length of {path.name} could not be read")
            return [0.5]
        return sorted({round(min(t, max(length - 0.2, 0)), 1) for t in (0.5, length * 0.5, length * 0.9)})

    def _duration(self, path: Path) -> float | None:
        result = self._ffmpeg(["-i", str(path)])
        match = DURATION.search(result.stderr.decode("utf-8", "replace")) if result else None
        if not match:
            return None
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    def _ffmpeg(self, arguments: list):
        try:
            import imageio_ffmpeg

            return subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), *arguments], capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=TIMEOUT_S, check=False)
        except (ImportError, OSError, RuntimeError, subprocess.SubprocessError):
            return None

    def _cached(self, path: Path, second: float | None) -> bytes | None:
        name = f"{path.relative_to((self.dataset_dir / 'media').resolve()).as_posix()}@{second}:{path.stat().st_size}"
        target = self.cache_dir / f"{hashlib.sha256(name.encode()).hexdigest()}.jpg"
        try:
            return target.read_bytes()
        except OSError:
            pass
        data = self._frame(path, second) if second is not None else self._shrink(path)
        if data:
            self._store(target, data)
        return data

    def _frame(self, path: Path, second: float) -> bytes | None:
        result = self._ffmpeg(["-loglevel", "error", "-ss", f"{second:.3f}", "-i", str(path), "-frames:v", "1",
                               "-f", "image2pipe", "-vcodec", "png", "pipe:1"])
        return self._shrink(io.BytesIO(result.stdout)) if result and result.stdout else None

    @staticmethod
    def _shrink(source) -> bytes | None:
        try:
            from PIL import Image

            with Image.open(source) as image:
                image = image.convert("RGB")
                image.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
                output = io.BytesIO()
                image.save(output, "JPEG", quality=85)
                return output.getvalue()
        except ImportError:
            return None
        except (OSError, ValueError, Image.DecompressionBombError):
            return None

    def _store(self, target: Path, data: bytes) -> None:
        temporary = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            os.replace(temporary, target)
        except OSError:
            if temporary:
                Path(temporary).unlink(missing_ok=True)


def _top(data: bytes | None, percent: float | None) -> bytes | None:
    """The picture as it is served when only its top part is cleared. A crop that fails shows nothing."""
    if data is None or percent is None:
        return data
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            output = io.BytesIO()
            image.crop((0, 0, image.width, round(image.height * percent / 100))).save(output, "JPEG", quality=92)
            return output.getvalue()
    except ImportError:
        return None
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _clock(second: float) -> str:
    minutes, rest = divmod(second, 60)
    return f"{int(minutes):02d}:{rest:04.1f}"
