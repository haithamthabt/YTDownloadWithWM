"""YouTube metadata, format selection and downloads."""
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, urlparse
from yt_dlp import YoutubeDL
from watermark import add_moving_watermark

DEFAULT_WATERMARK = "LIMITLESS MEDIA"


def url_kind(url):
    """Classify explicit playlists and video links carrying a playlist ID."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("https", "http") or not (
        host == "youtu.be" or host == "youtube.com" or host.endswith(".youtube.com")
    ):
        raise ValueError("Enter a valid YouTube video or playlist URL.")
    query = parse_qs(parsed.query)
    has_list = bool(query.get("list"))
    has_video = bool(query.get("v")) or (
        host == "youtu.be" and bool(parsed.path.strip("/"))
    ) or parsed.path.startswith(("/shorts/", "/live/", "/embed/"))
    if has_list and has_video:
        return "mixed"
    if has_list or parsed.path.rstrip("/") == "/playlist":
        return "playlist"
    if has_video:
        return "video"
    raise ValueError("Enter a YouTube video or playlist URL.")


def is_playlist(url):
    return url_kind(url) in ("playlist", "mixed")


def _extract(url, **options):
    with YoutubeDL({"quiet": True, **options}) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise ValueError("YouTube did not return video information.")
    return info


def extract_video_info(video_url):
    return _extract(video_url, noplaylist=True).get("formats", [])


def get_video_formats(video_url):
    return extract_video_info(video_url)


def _number(fmt, key):
    return fmt.get(key) or 0


def _has_video(fmt):
    return fmt.get("vcodec") not in (None, "", "none") and not fmt.get("has_drm")


def _has_audio(fmt):
    return fmt.get("acodec") not in (None, "", "none") and not fmt.get("has_drm")


def _codec_family(fmt):
    codec = (fmt.get("vcodec") or "").lower()
    if codec.startswith(("vp9", "vp09")):
        return "vp9"
    if codec.startswith(("avc", "h264")):
        return "avc1"
    if codec.startswith(("av01", "av1")):
        return "av1"
    return codec.split(".")[0]


def _audio_priority(fmt, original_languages=()):
    """yt-dlp marks YouTube original tracks with language_preference=10.

    Keep explicitly dubbed or descriptive audio out of automatic selection.
    Prefer original-language tracks, then YouTube's default, then unlabelled.
    """
    note = (fmt.get("format_note") or "").lower()
    language = (fmt.get("language") or "").lower()
    preference = fmt.get("language_preference")
    if language.endswith("-desc") or any(word in note for word in (
        "descriptive", "audio description", "dubbed", "auto-dub", "dub track",
    )):
        return -1
    if "original" in note or language.endswith("-orig") or preference == 10:
        return 3
    if language and language in original_languages:
        return 3
    if "(default)" in note or preference == 5:
        return 2
    return 1


def _original_languages(formats):
    return {
        f["language"].lower()
        for f in formats
        if _has_audio(f) and f.get("language") and _audio_priority(f) == 3
    }


def get_best_audio_format(formats):
    original_languages = _original_languages(formats)
    candidates = [
        f for f in formats
        if _has_audio(f) and not _has_video(f) and _audio_priority(f, original_languages) >= 1
    ]
    return max(candidates, key=lambda f: (
        _audio_priority(f, original_languages), _number(f, "abr"), _number(f, "tbr")
    ), default=None)


def audio_track_description(fmt, formats=()):
    if not fmt:
        return "Unknown"
    language = fmt.get("language") or "language unknown"
    priority = _audio_priority(fmt, _original_languages(formats))
    label = {3: "original", 2: "default; original unconfirmed",
             1: "original unconfirmed", -1: "dubbed/descriptive"}[priority]
    return f"{language} ({label})"


def _video_rank(fmt):
    # Preserve the existing resolution > FPS > VP9 > AVC1 policy;
    # bitrate and file size break ties. Do not reject AV1-only videos.
    preference = {"vp9": 2, "avc1": 1}
    return (_number(fmt, "height"), _number(fmt, "fps"),
            preference.get(_codec_family(fmt), 0), _number(fmt, "tbr"),
            _number(fmt, "filesize") or _number(fmt, "filesize_approx"))


def get_best_video_format(formats):
    original_languages = _original_languages(formats)
    separate_audio = get_best_audio_format(formats)
    video_only = [f for f in formats if _has_video(f) and not _has_audio(f)]
    combined = [
        f for f in formats
        if _has_video(f) and _has_audio(f) and _audio_priority(f, original_languages) >= 1
    ]
    # Prefer the original audio even if it is only available in a combined format.
    best_combined_priority = max(
        (_audio_priority(f, original_languages) for f in combined), default=0)
    separate_priority = _audio_priority(separate_audio, original_languages) if separate_audio else 0
    if separate_audio and video_only and separate_priority >= best_combined_priority:
        candidates = video_only
    elif separate_priority == 3 and best_combined_priority < 3:
        # A separate original track cannot be paired with a video-only stream.
        # Do not silently substitute the combined stream's different audio.
        return None
    else:
        candidates = [
            f for f in combined if _audio_priority(f, original_languages) == best_combined_priority
        ]
    return max(candidates, key=_video_rank, default=None)


def filter_matching_video_formats(formats, best_video):
    if not best_video:
        return []
    audio = get_best_audio_format(formats)
    original_languages = _original_languages(formats)
    matching = [
        f for f in formats
        if _has_video(f) and (_has_audio(f) == _has_audio(best_video))
        and (_has_audio(f) or audio is not None)
        and (not _has_audio(f) or (
            _audio_priority(f, original_languages) == _audio_priority(best_video, original_languages)
            and _audio_priority(f, original_languages) >= 1
        ))
        and _number(f, "fps") == _number(best_video, "fps")
        and _codec_family(f) == _codec_family(best_video)
    ]
    # Exact file sizes are not available for every valid YouTube format.
    return sorted(matching, key=_video_rank, reverse=True)


def format_choices(formats):
    """Return best-first (video format, optional separate audio format) pairs."""
    audio = get_best_audio_format(formats)
    best = get_best_video_format(formats)
    if not best:
        raise ValueError("No usable video with original or unlabelled audio was found. Dubbed and descriptive tracks are excluded.")
    choices = filter_matching_video_formats(formats, best)
    return [(f, None if _has_audio(f) else audio) for f in choices]


def get_playlist_urls(playlist_url):
    info = _extract(playlist_url, extract_flat=True, ignoreerrors=True,
                    no_warnings=True, noplaylist=False)
    urls = []
    for entry in info.get("entries") or []:
        if not entry:
            continue
        url = entry.get("webpage_url") or entry.get("url")
        if url:
            urls.append(url)
    if not urls:
        raise ValueError("No available videos were found in this playlist.")
    return urls


def process_url(url, output_path=None, watermark=False,
                watermark_text=DEFAULT_WATERMARK, progress_callback=None, *, playlist=None):
    """Fetch titles and formats for a video or playlist without downloading."""
    kind = url_kind(url)
    if playlist is None:
        if kind == "mixed":
            raise ValueError("Choose whether to download the video or the playlist.")
        playlist = kind == "playlist"
    urls = get_playlist_urls(url) if playlist else [url]
    result = {"is_playlist": playlist, "videos": [], "watermark": watermark}
    for video_url in urls:
        video = {"url": video_url, "title": video_url, "formats": [], "status": "pending"}
        try:
            info = _extract(video_url, noplaylist=True)
            video["title"] = info.get("title") or "Unknown Title"
            video["formats"] = info.get("formats") or []
            format_choices(video["formats"])  # Confirm usable formats before marking ready.
            video["status"] = "ready"
        except Exception as exc:
            video["status"] = f"Error: {exc}"
        result["videos"].append(video)
        if progress_callback:
            progress_callback({"type": "video_processed", "video": video,
                               "total_videos": len(urls)})
    return result


def _available_output(output_path, title):
    # Avoid overwriting prior downloads, including different videos with identical titles.
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .") or "downloaded_video"
    # Keep file names within typical filesystem byte limits.
    safe = safe.encode("utf-8")[:200].decode("utf-8", errors="ignore")
    folder = Path(output_path)
    path = folder / f"{safe}.mp4"
    number = 2
    while path.exists():
        path = folder / f"{safe} ({number}).mp4"
        number += 1
    return path


def download_video(video_url, video_format_id, audio_format_id, output_path,
                   watermark=False, watermark_text=DEFAULT_WATERMARK, progress_callback=None,
                   stage_callback=None):
    """Download streams, merge to MP4, optionally watermark, and report processing stages."""
    output_path = Path(output_path).expanduser().resolve()
    output_path.mkdir(parents=True, exist_ok=True)
    info = _extract(video_url, noplaylist=True)
    formats = {f["format_id"]: f for f in info.get("formats", [])}
    if video_format_id not in formats or (audio_format_id and audio_format_id not in formats):
        raise ValueError("Selected format is no longer available. Fetch formats again.")
    video = formats[video_format_id]
    audio = formats[audio_format_id] if audio_format_id else video
    original_languages = _original_languages(formats.values())
    selected_audio_priority = _audio_priority(audio, original_languages)
    if selected_audio_priority < 1:
        raise ValueError("The selected audio is now labelled dubbed or descriptive. Fetch formats again.")
    if selected_audio_priority < 3 and any(
        _has_audio(f) and _audio_priority(f, original_languages) == 3 for f in formats.values()
    ):
        raise ValueError("An original audio track is available instead of the selected track. Fetch formats again.")
    title = info.get("title") or "downloaded_video"
    video_bitrate = _number(video, "vbr") or _number(video, "tbr")
    audio_bitrate = _number(audio, "abr")
    final = _available_output(output_path, title)

    def progress_hook(data):
        if not progress_callback:
            return
        if data.get("status") == "downloading":
            total = data.get("total_bytes") or data.get("total_bytes_estimate")
            if total:
                progress_callback(min(100, 100 * data.get("downloaded_bytes", 0) / total))
        elif data.get("status") == "finished":
            progress_callback(100)

    def notify_stage(stage):
        if stage_callback:
            stage_callback(stage)

    def postprocessor_hook(data):
        if data.get("status") == "started" and data.get("postprocessor") in (
            "Merger", "VideoRemuxer", "FFmpegMerger", "FFmpegVideoRemuxer",
        ):
            notify_stage("merging")

    # Keep intermediate files isolated, and allow yt-dlp to report their real extension.
    with tempfile.TemporaryDirectory(prefix=".yt-download-", dir=output_path) as temp:
        template = str(Path(temp) / "source.%(ext)s")
        metadata = [
            "-metadata", f"audio_bitrate={audio_bitrate}kbps",
            "-metadata", f"video_bitrate={video_bitrate}kbps",
            "-metadata", f"description=Video Bitrate: {video_bitrate}kbps, Audio Bitrate: {audio_bitrate}kbps",
            "-metadata:s:a:0", f"title={title} audio",
            "-metadata:s:a:0", f"bitrate={audio_bitrate}",
            "-metadata:s:v:0", f"title={title} video",
            "-metadata:s:v:0", f"bitrate={video_bitrate}",
            "-map_metadata", "-1",
        ]
        opts = {
            "format": f"{video_format_id}+{audio_format_id}" if audio_format_id else video_format_id,
            "noplaylist": True,
            "outtmpl": template,
            "merge_output_format": "mp4",
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "postprocessor_args": {"Merger+ffmpeg_o": metadata, "VideoRemuxer+ffmpeg_o": metadata},
            "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        }
        notify_stage("downloading")
        with YoutubeDL(opts) as ydl:
            if ydl.download([video_url]):
                raise RuntimeError("yt-dlp reported a download failure.")
        source = Path(temp) / "source.mp4"
        if not source.is_file() or not source.stat().st_size:
            raise RuntimeError("The merged MP4 file was not created.")
        notify_stage("downloaded")
        if watermark:
            notify_stage("watermarking")
            marked = Path(temp) / "watermarked.mp4"
            add_moving_watermark(str(source), str(marked),
                                 watermark_text.strip() or DEFAULT_WATERMARK,
                                 video_bitrate=video_bitrate)
            if not marked.is_file() or not marked.stat().st_size:
                raise RuntimeError("FFmpeg did not create the watermarked video.")
            source = marked
        notify_stage("saving")
        os.replace(source, final)
    notify_stage("saved")
    return True
