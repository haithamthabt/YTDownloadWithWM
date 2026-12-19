import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from yt_dlp import YoutubeDL
from yt_dlp.extractor.common import InfoExtractor

import downloader as d
from main import DownloaderApp, completion_message, load_watermark_text, save_watermark_text


VIDEO_URL = "https://www.youtube.com/watch?v=abcdefghijk"
PLAYLIST_URL = "https://www.youtube.com/playlist?list=PL123"
MIXED_URL = VIDEO_URL + "&list=PL123"


def video(id, height, fps, codec, size=None):
    return {"format_id": id, "height": height, "fps": fps, "vcodec": codec,
            "acodec": "none", "filesize": size}


def audio(id, abr):
    return {"format_id": id, "vcodec": "none", "acodec": "opus", "abr": abr}


FORMATS = [
    video("low", 720, 60, "vp9", 200),
    video("avc", 1080, 60, "avc1", 400),
    video("vp9", 1080, 60, "vp09.00", None),
    video("slow", 1080, 30, "vp9", 500),
    audio("audio-low", 64),
    audio("audio-best", 128),
]


class FormatTests(unittest.TestCase):
    def test_url_classification(self):
        for url, kind in [
            (VIDEO_URL, "video"), (PLAYLIST_URL, "playlist"),
            (MIXED_URL, "mixed"), ("https://youtu.be/abcdefghijk", "video"),
            ("https://youtu.be/abcdefghijk?list=PL123", "mixed"),
            ("https://youtube.com/shorts/abcdefghijk", "video"),
            ("https://www.youtube.com/watch?list=PL123&v=abcdefghijk", "mixed"),
        ]:
            with self.subTest(url=url):
                self.assertEqual(d.url_kind(url), kind)
        with self.assertRaises(ValueError):
            d.url_kind("https://notyoutube.com/watch?v=abc")

    def test_best_and_manual_formats(self):
        options = d.format_choices(FORMATS)
        self.assertEqual([(v["format_id"], a["format_id"]) for v, a in options],
                         [("vp9", "audio-best"), ("low", "audio-best")])

    def test_original_audio_precedes_higher_bitrate_dub(self):
        original = {**audio("original", 96), "language": "en", "language_preference": 10}
        better_original = {**audio("better-original", 128), "language": "en",
                           "format_note": "English (original)"}
        dub = {**audio("dub", 256), "language": "es", "language_preference": 5,
               "format_note": "Spanish (dubbed) (default)"}
        unlabelled = {**audio("unknown", 320), "language": "fr"}
        formats = [FORMATS[2], original, better_original, dub, unlabelled]
        self.assertEqual(d.format_choices(formats)[0][1]["format_id"], "better-original")
        self.assertEqual(d.audio_track_description(better_original, formats), "en (original)")

    def test_original_language_inference_and_default_fallback(self):
        tagged = {**audio("tagged", 96), "language": "en", "language_preference": 10}
        same_language = {**audio("same", 128), "language": "en"}
        default = {**audio("default", 256), "language": "fr", "language_preference": 5}
        self.assertEqual(d.get_best_audio_format([tagged, same_language, default]), same_language)
        self.assertEqual(d.get_best_audio_format([default, audio("unknown", 320)]), default)
        self.assertIn("original unconfirmed", d.audio_track_description(default))

    def test_original_combined_is_preferred_over_separate_dub(self):
        original = {"format_id": "combined-original", "height": 720, "fps": 30,
                    "vcodec": "avc1", "acodec": "aac", "language_preference": 10}
        dubbed = {**original, "format_id": "combined-dub", "language_preference": 5,
                  "format_note": "Spanish (dubbed)", "height": 1080}
        dub_audio = {**audio("dub", 256), "format_note": "Spanish (dubbed)"}
        choices = d.format_choices([FORMATS[2], original, dubbed, dub_audio])
        self.assertEqual(choices, [(original, None)])

    def test_do_not_substitute_combined_default_for_known_original(self):
        original = {**audio("original", 128), "language_preference": 10}
        combined = {"format_id": "combined", "height": 720, "fps": 30,
                    "vcodec": "avc1", "acodec": "aac", "language_preference": 5}
        with self.assertRaises(ValueError):
            d.format_choices([original, combined])

    def test_never_choose_explicit_dub_or_description(self):
        dub = {**audio("dub", 256), "format_note": "English (auto-dubbed)"}
        desc = {**audio("description", 320), "language": "en-desc"}
        with self.assertRaisesRegex(ValueError, "Dubbed"):
            d.format_choices([FORMATS[2], dub, desc])

    def test_resolution_precedes_fps_and_codec(self):
        formats = FORMATS + [video("4k", 2160, 30, "av01", None)]
        self.assertEqual(d.format_choices(formats)[0][0]["format_id"], "4k")

    def test_combined_fallback(self):
        combined = {"format_id": "combined", "height": 360, "fps": 30,
                    "vcodec": "avc1", "acodec": "aac"}
        self.assertEqual(d.format_choices([combined]), [(combined, None)])

    def test_no_usable_audio(self):
        with self.assertRaises(ValueError):
            d.format_choices([FORMATS[0]])

    def test_mixed_url_choice_is_required(self):
        with self.assertRaises(ValueError):
            d.process_url(MIXED_URL)

    @patch("downloader._extract")
    def test_individual_and_mixed_video_never_fetch_playlist(self, extract):
        extract.return_value = {"title": "Video", "formats": FORMATS}
        for url in (VIDEO_URL, MIXED_URL):
            result = d.process_url(url, playlist=False)
            self.assertFalse(result["is_playlist"])
            self.assertEqual(result["videos"][0]["status"], "ready")
            extract.assert_called_with(url, noplaylist=True)

    @patch("downloader._extract")
    def test_playlist_skips_unavailable_entry_and_reports_bad_video(self, extract):
        extract.side_effect = [
            {"entries": [None, {"url": VIDEO_URL}, {"url": "https://youtu.be/invalid"}]},
            {"title": "Video", "formats": FORMATS},
            ValueError("Unavailable"),
        ]
        result = d.process_url(PLAYLIST_URL)
        self.assertTrue(result["is_playlist"])
        self.assertEqual(len(result["videos"]), 2)
        self.assertEqual(result["videos"][0]["status"], "ready")
        self.assertIn("Unavailable", result["videos"][1]["status"])

    def test_save_settings_default_and_custom(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            self.assertEqual(load_watermark_text(path), d.DEFAULT_WATERMARK)
            save_watermark_text("BTM's: 100% ✓", path)
            self.assertEqual(load_watermark_text(path), "BTM's: 100% ✓")
            save_watermark_text("   ", path)
            self.assertEqual(load_watermark_text(path), d.DEFAULT_WATERMARK)


class WorkflowTests(unittest.TestCase):
    def test_quick_mode_and_manual_mode_use_same_download(self):
        app = object.__new__(DownloaderApp)
        app.emit = Mock()
        app.choose_url = Mock(return_value=(VIDEO_URL, False))
        app.choose_folder = Mock(return_value="/tmp/downloads")
        app.watermark_enabled = Mock()
        app.watermark_enabled.get.return_value = False
        app.remember_text = Mock(return_value=d.DEFAULT_WATERMARK)
        app.clear_results = Mock()
        app.start_worker = lambda work: work()
        item = {"url": VIDEO_URL, "title": "Video", "formats": FORMATS, "status": "ready"}
        app.fetch_result = Mock(return_value={"is_playlist": False, "videos": [item]})
        with patch("main.download_video", return_value=True) as download:
            app.quick_download()
            download.assert_called_once()
            self.assertEqual(download.call_args.args, (VIDEO_URL, "vp9", "audio-best", "/tmp/downloads"))
            self.assertFalse(download.call_args.kwargs["watermark"])
            app.emit.assert_any_call("complete", (1, 1, [], 0, "language unknown (original unconfirmed)"))

    def test_playlist_manual_selection_and_custom_text(self):
        app = object.__new__(DownloaderApp)
        app.emit = Mock()
        app.status = Mock()
        app.playlist = True
        app.choose_folder = Mock(return_value="/tmp/downloads/Videos")
        app.remember_text = Mock(return_value="BTM")
        app.start_worker = lambda work: work()
        def row(url, selected, watermark):
            return {"video": {"url": url, "title": url}, "selected": Mock(get=Mock(return_value=selected)),
                    "watermark": Mock(get=Mock(return_value=watermark)),
                    "combo": Mock(current=Mock(return_value=0)), "choices": d.format_choices(FORMATS)}
        app.rows = [row(VIDEO_URL, True, True), row("skip", False, False)]
        with patch("main.download_video", return_value=True) as download:
            app.download_selected()
            download.assert_called_once()
            self.assertEqual(download.call_args.args[0], VIDEO_URL)
            self.assertEqual(download.call_args.kwargs["watermark_text"], "BTM")
            self.assertTrue(download.call_args.kwargs["watermark"])
            app.emit.assert_any_call("complete", (1, 1, [], 1, "language unknown (original unconfirmed)"))

    def test_stage_status_and_watermark_completion(self):
        app = object.__new__(DownloaderApp)
        app.emit = Mock()
        jobs = [({"url": VIDEO_URL, "title": "Video"}, FORMATS[0], FORMATS[-1], True)]

        def download(*args, **kwargs):
            for phase in ("downloading", "merging", "downloaded", "watermarking", "saving", "saved"):
                kwargs["stage_callback"](phase)
            return True

        with patch("main.download_video", side_effect=download):
            app.run_downloads(jobs, "/tmp", "BTM")
        app.emit.assert_any_call("status", "Download finished — applying watermark… 1 of 1: Video")
        app.emit.assert_any_call("status", "Watermark applied — saving final video (1 of 1: Video)")
        app.emit.assert_any_call("complete", (1, 1, [], 1, "language unknown (original unconfirmed)"))

    def test_completion_banner_messages(self):
        self.assertEqual(completion_message(1, 1, [], 0),
                         ("Download complete! Video saved.", "success"))
        self.assertEqual(completion_message(1, 1, [], 1),
                         ("Download and watermark complete! Video saved.", "success"))
        self.assertEqual(completion_message(3, 3, [], 2)[1], "success")
        self.assertEqual(completion_message(2, 3, ["failure"], 1)[1], "warning")
        self.assertEqual(completion_message(0, 1, ["failure"], 0)[1], "error")

    def test_failure_is_not_reported_as_success(self):
        app = object.__new__(DownloaderApp)
        app.emit = Mock()
        jobs = [({"url": VIDEO_URL, "title": "Video"}, FORMATS[0], FORMATS[-1], False)]
        with patch("main.download_video", side_effect=RuntimeError("Network error")):
            app.run_downloads(jobs, "/tmp", d.DEFAULT_WATERMARK)
        app.emit.assert_any_call("complete", (0, 1, ["Video: Network error"], 0, None))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class IntegrationTests(unittest.TestCase):
    """Real yt-dlp + FFmpeg, using local test streams instead of YouTube."""
    def test_mp4_merge_and_custom_watermark(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            video_path, audio_path = base / "video.mp4", base / "audio.m4a"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x240:r=30",
                            "-t", "1", "-c:v", "libx264", "-an", str(video_path)], check=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440",
                            "-t", "1", "-c:a", "aac", str(audio_path)], check=True)

            class LocalIE(InfoExtractor):
                _VALID_URL = r"fixture:(?P<id>[a-z]+)"

                def _real_extract(self, url):
                    return {"id": "sample", "title": "Local fixture", "duration": 1, "formats": [
                        {"format_id": "v", "url": video_path.as_uri(), "ext": "mp4",
                         "vcodec": "avc1", "acodec": "none", "height": 240, "fps": 30, "tbr": 250},
                        {"format_id": "a", "url": audio_path.as_uri(), "ext": "m4a",
                         "vcodec": "none", "acodec": "aac", "abr": 96},
                    ]}

            def local_ydl(options):
                ydl = YoutubeDL({**options, "quiet": True, "noprogress": True, "enable_file_urls": True},
                                auto_init=False)
                ydl.add_info_extractor(LocalIE())
                return ydl

            output = base / "downloads"
            plain_stages, marked_stages = [], []
            with patch("downloader.YoutubeDL", side_effect=local_ydl):
                self.assertTrue(d.download_video("fixture:sample", "v", "a", output,
                                                 stage_callback=plain_stages.append))
                self.assertTrue(d.download_video("fixture:sample", "v", "a", output,
                                                 watermark=True, watermark_text="BTM's: 100% [✓]",
                                                 stage_callback=marked_stages.append))
            self.assertIn("merging", plain_stages)
            self.assertEqual(plain_stages[-3:], ["downloaded", "saving", "saved"])
            self.assertEqual(marked_stages[-4:], ["downloaded", "watermarking", "saving", "saved"])
            files = sorted(output.glob("*.mp4"))
            self.assertEqual(len(files), 2)
            for file in files:
                info = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(file)]))
                self.assertEqual({s["codec_type"] for s in info["streams"]}, {"video", "audio"})
            self.assertFalse(list(output.glob(".yt-download-*")))
            # The unmarked black frame and marked frame must differ.
            def frame(path):
                return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path),
                                                "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
            self.assertNotEqual(frame(files[0]), frame(files[1]))


if __name__ == "__main__":
    unittest.main()
