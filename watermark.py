"""Optional moving text watermark using FFmpeg."""
import subprocess
import tempfile
from pathlib import Path


def add_moving_watermark(input_file, output_file, watermark_text,
                         video_codec="libx264", video_bitrate=None):
    # Use a UTF-8 text file and disable expansion so punctuation, percent signs,
    # Unicode, and FFmpeg expression-like text are rendered literally.
    source = str(Path(input_file).resolve())
    target = str(Path(output_file).resolve())
    reencode_codec = "libvpx-vp9" if video_codec.lower().startswith("vp") else "libx264"
    bitrate_option = ["-b:v", f"{video_bitrate}k"] if video_bitrate else ["-crf", "22"]
    with tempfile.TemporaryDirectory(prefix="yt-watermark-") as folder:
        Path(folder, "watermark.txt").write_text(watermark_text, encoding="utf-8")
        command = [
            "ffmpeg", "-nostdin", "-i", source,
            "-vf", "drawtext=textfile=watermark.txt:expansion=none:font=Verdana:"
                   "fontcolor=white:fontsize=24:x='mod(t*0.5,w)':y='mod(t*0.2,h)'",
            "-c:v", reencode_codec, *bitrate_option,
            "-g", "60", "-bufsize", "10M",
            "-maxrate", f"{video_bitrate}k" if video_bitrate else "1M",
            "-c:a", "copy", "-map_metadata", "0", "-map_chapters", "0", target,
        ]
        try:
            subprocess.run(command, cwd=folder, check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, text=True)
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"FFmpeg watermark failed: {exc.stderr[-1500:]}") from exc
