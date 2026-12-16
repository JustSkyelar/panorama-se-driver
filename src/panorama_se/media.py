"""Prepare single-frame PNG and animated GIF media for PanoSE_CV."""
import datetime
import hashlib
import os
import shutil
import struct
import subprocess
from pathlib import Path

from .display import MAX_MEDIA
from .wire import field


def encoder() -> str:
    """Prefer explicit configuration, then PATH, then the optional bundled binary."""
    configured = os.environ.get("PANORAMA_SE_FFMPEG")
    if configured:
        return configured
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
    except ImportError as error:
        raise OSError("Install FFmpeg with libx264 or panorama-se[media]") from error
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except RuntimeError as error:
        raise OSError("No usable FFmpeg binary found") from error


def media_header(animated: bool, frames: int) -> bytes:
    fps = 60 if animated else 30
    description = f"Tryx media header v1, fps={fps}, size=2240x1080".encode()
    values = (0x4D584844, description, 3 if animated else 2, 1, fps, 2240, 1080, frames)
    data = b"".join(field(i, v) for i, v in enumerate(values, 1))
    return struct.pack("<I", len(data)) + data


def prepare(source: Path, directory: Path, crop: bool = False) -> tuple[bytes, Path, Path]:
    """Encode into a private, empty temporary directory supplied by the caller."""
    animated = source.suffix.lower() == ".gif"
    if not animated and source.suffix.lower() != ".png":
        raise ValueError("Select a PNG or GIF file")
    if not source.is_file():
        raise FileNotFoundError(source)
    raw = directory / "video.h264"
    fps = 60 if animated else 30
    fit = ("increase,crop=2240:1080" if crop else
           "decrease,pad=2240:1080:(ow-iw)/2:(oh-ih)/2:black")
    # Composite transparency on black before converting to YUV.
    filters = (f"[0:v]fps={fps},scale=2240:1080:force_original_aspect_ratio={fit},"
               f"setsar=1,format=rgba[fg];color=black:s=2240x1080:r={fps}[bg];"
               "[bg][fg]overlay=shortest=1:format=rgb,"
               "scale=out_range=full:out_color_matrix=bt709,format=yuv420p,setsar=0")
    cmd = [encoder(), "-v", "error", "-nostdin", "-progress", "pipe:1",
           "-f", "gif" if animated else "png_pipe"]
    if animated:
        cmd += ["-ignore_loop", "1"]
    cmd += ["-i", str(source.resolve()), "-filter_complex", filters,
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-profile:v", "main", "-level:v", "4.1", "-g", str(fps), "-bf", "0",
            "-x264-params", "aud=1:repeat-headers=1:scenecut=0:weightp=0:ref=3:"
            "fullrange=on:colorprim=bt709:transfer=bt709:colormatrix=bt709"]
    cmd += ["-tune", "animation"] if animated else ["-frames:v", "1"]
    cmd += ["-fs", str(MAX_MEDIA), "-f", "h264", str(raw)]
    output = subprocess.check_output(cmd, text=True, timeout=600)
    counts = [int(line[6:]) for line in output.splitlines() if line.startswith("frame=")]
    if not counts or counts[-1] < 1 or not 0 < raw.stat().st_size < MAX_MEDIA:
        raise ValueError("Empty conversion or media size limit reached")
    target = directory / "media.bin"
    with target.open("wb") as out, raw.open("rb") as stream:
        out.write(media_header(animated, counts[-1]))
        shutil.copyfileobj(stream, out)
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()[:16]
    # Stable timestamp-shaped name for firmware catalogs.
    moment = datetime.datetime(2020, 1, 1) + datetime.timedelta(
        milliseconds=int(digest, 16) % (3650 * 86400000))
    stamp = moment.strftime("%Y-%m-%d_%H-%M-%S-%f")[:-3]
    name = f"{stamp}{source.suffix.lower()}.h264_2240x1080".encode()
    return name, target, raw


def preview(raw: Path, output: Path) -> None:
    if output.suffix.lower() != ".mp4":
        raise ValueError("Preview output must end in .mp4")
    subprocess.run(
        [encoder(), "-nostdin", "-v", "error", "-n", "-i", str(raw),
         "-c:v", "copy", str(output.resolve())],
        check=True, timeout=120,
    )
