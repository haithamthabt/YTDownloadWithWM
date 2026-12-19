"""Tkinter application for manual and quick YouTube downloads."""
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from downloader import (
    DEFAULT_WATERMARK, audio_track_description, download_video, format_choices, process_url, url_kind,
)
from version_variable import VERSION

SETTINGS_PATH = Path.home() / "Library" / "Application Support" / "YTDownloadWithWM" / "settings.json"


def load_watermark_text(path=SETTINGS_PATH):
    try:
        text = json.loads(path.read_text(encoding="utf-8")).get("watermark_text")
        return text if isinstance(text, str) and text.strip() else DEFAULT_WATERMARK
    except (OSError, ValueError, AttributeError):
        return DEFAULT_WATERMARK


def save_watermark_text(text, path=SETTINGS_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"watermark_text": text.strip() or DEFAULT_WATERMARK},
                               ensure_ascii=False), encoding="utf-8")


def format_description(fmt):
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    estimated = not fmt.get("filesize") and fmt.get("filesize_approx")
    size_label = f"{'~' if estimated else ''}{size / 1024 / 1024:.2f} MB" if size else "Unknown size"
    return (f"{fmt.get('format_note') or fmt.get('format_id')}  |  "
            f"ID: {fmt.get('format_id')}  |  {fmt.get('resolution') or fmt.get('height') or 'N/A'}  |  "
            f"{fmt.get('fps') or 'N/A'} FPS  |  {size_label}")


def completion_message(success, total, failures, watermarked):
    """Keep completion distinct from stream download and watermark processing."""
    if failures or success != total or total == 0:
        if success == 0:
            return f"Download failed — no videos saved ({total} attempted).", "error"
        return (f"Finished with errors — {success} of {total} videos saved; "
                f"{watermarked} watermarked.", "warning")
    if success == 1:
        return ("Download and watermark complete! Video saved." if watermarked
                else "Download complete! Video saved."), "success"
    if watermarked == success:
        return f"Downloads and watermarking complete! {success} videos saved.", "success"
    if watermarked:
        return f"Downloads complete! {success} videos saved; {watermarked} watermarked.", "success"
    return f"Downloads complete! {success} videos saved.", "success"


class DownloaderApp:
    def __init__(self, root):
        self.root = root
        root.title("YouTube Download and Watermark Tool")
        root.geometry("1000x660")
        root.minsize(680, 420)

        self.url = tk.StringVar()
        self.watermark_enabled = tk.BooleanVar(value=False)
        self.watermark_text = tk.StringVar(value=load_watermark_text())
        self.status = tk.StringVar(value="Ready")
        self.rows = []
        self.playlist = False
        self.busy = False
        self.events = queue.Queue()

        top = ttk.Frame(root, padding=16)
        top.pack(fill="x")
        ttk.Label(top, text="YouTube Downloader", font=("Helvetica", 18, "bold")).pack(anchor="w")
        ttk.Label(top, text="YouTube URL").pack(anchor="w", pady=(12, 3))
        self.url_entry = ttk.Entry(top, textvariable=self.url)
        self.url_entry.pack(fill="x")
        self.url_entry.focus_set()

        watermark_row = ttk.Frame(top)
        watermark_row.pack(fill="x", pady=12)
        self.watermark_check = ttk.Checkbutton(
            watermark_row, text="Add Watermark", variable=self.watermark_enabled,
            command=self.update_watermark_toggle,
        )
        self.watermark_check.pack(side="left")
        self.watermark_entry = ttk.Entry(watermark_row, textvariable=self.watermark_text, width=30)
        self.watermark_entry.pack(side="left", padx=(12, 0), fill="x", expand=True)
        # Keep text editable even with the global toggle off: a user can still
        # enable the watermark on selected playlist rows.
        actions = ttk.Frame(top)
        actions.pack(fill="x")
        self.quick_button = ttk.Button(actions, text="Download Best Quality",
                                       command=self.quick_download)
        self.quick_button.pack(side="left")
        self.fetch_button = ttk.Button(actions, text="Fetch Best Video Formats",
                                       command=self.fetch_formats)
        self.fetch_button.pack(side="left", padx=8)
        self.progress = ttk.Progressbar(top, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(12, 4))
        # A persistent in-window notification; do not rely on Terminal output or popups.
        self.status_banner = tk.Label(
            top, textvariable=self.status, font=("Helvetica", 13, "bold"),
            anchor="w", justify="left", wraplength=850, padx=12, pady=10,
            background="#eef2f6", foreground="#202934",
        )
        self.status_banner.pack(fill="x")

        def resize_status(event):
            width = max(100, event.width - 24)
            if int(self.status_banner.cget("wraplength")) != width:
                self.status_banner.configure(wraplength=width)

        self.status_banner.bind("<Configure>", resize_status)

        footer = ttk.Frame(root, padding=(16, 5))
        footer.pack(side="bottom", fill="x")
        ttk.Label(footer, text="2024 Limitless Media - Magid").pack(side="left")
        ttk.Label(footer, text=VERSION).pack(side="right")

        self.results = ttk.Frame(root, padding=(16, 0, 16, 8))
        self.results.pack(fill="both", expand=True)
        self.result_header = ttk.Label(self.results, font=("Helvetica", 12, "bold"))
        self.result_header.pack(anchor="w")
        self.selection_bar = ttk.Frame(self.results)
        self.selection_bar.pack(side="bottom", fill="x", pady=6)
        self.selected_button = ttk.Button(self.selection_bar, text="Download Selected Videos",
                                          command=self.download_selected)
        self.selected_button.pack(side="right")
        self.selected_button.state(["disabled"])
        self.selection_bar.pack_forget()

        content = ttk.Frame(self.results)
        content.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(content, highlightthickness=0)
        scrollbar = ttk.Scrollbar(content, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.video_list = ttk.Frame(self.canvas)
        window_id = self.canvas.create_window((0, 0), window=self.video_list, anchor="nw")
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(window_id, width=event.width))
        self.video_list.bind("<Configure>", lambda event: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self.poll_events)

    def update_watermark_toggle(self):
        for row in self.rows:
            row["watermark"].set(self.watermark_enabled.get())

    def close(self):
        if self.busy and not messagebox.askyesno("Quit", "A download or fetch is in progress. Quit anyway?"):
            return
        self.remember_text()
        self.root.destroy()

    def remember_text(self):
        text = self.watermark_text.get().strip() or DEFAULT_WATERMARK
        try:
            save_watermark_text(text)
        except OSError as exc:
            print(f"Could not save watermark preference: {exc}")
        return text

    def choose_url(self):
        url = self.url.get().strip()
        try:
            kind = url_kind(url)
        except ValueError as exc:
            self.set_status(str(exc))
            return None
        if kind == "mixed":
            answer = messagebox.askyesnocancel(
                "Video or playlist?",
                "This link contains a video and a playlist.\n\n"
                "Yes — entire playlist\nNo — individual video",
                parent=self.root,
            )
            if answer is None:
                self.set_status("Cancelled.")
                return None
            return url, answer
        return url, kind == "playlist"

    def choose_folder(self, playlist):
        folder = filedialog.askdirectory(parent=self.root, title="Select Download Folder", mustexist=True)
        if not folder:
            self.set_status("Download cancelled.")
            return None
        return str(Path(folder) / "Videos") if playlist else folder

    def set_status(self, message, tone="normal"):
        colors = {
            "normal": ("#eef2f6", "#202934"),
            "working": ("#e6efff", "#16427c"),
            "success": ("#dff3e5", "#185b2c"),
            "warning": ("#fff1d6", "#754700"),
            "error": ("#ffe3e3", "#842222"),
        }
        background, foreground = colors[tone]
        self.status_banner.configure(background=background, foreground=foreground)
        self.status.set(message)

    def set_busy(self, busy):
        self.busy = busy
        for widget in (self.fetch_button, self.quick_button, self.url_entry,
                       self.watermark_entry, self.watermark_check):
            widget.state(["disabled"] if busy else ["!disabled"])
        self.selected_button.state(["!disabled"] if not busy and self.rows else ["disabled"])
        for row in self.rows:
            for widget in row["controls"]:
                widget.state(["disabled"] if busy else ["!disabled"])

    def emit(self, event, payload=None):
        self.events.put((event, payload))

    def poll_events(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "status":
                    self.set_status(payload, "working")
                elif event == "progress":
                    self.progress["value"] = payload
                elif event == "results":
                    self.show_results(payload)
                elif event == "error":
                    self.set_status(str(payload), "error")
                    messagebox.showerror("Download error", str(payload), parent=self.root)
                elif event == "complete":
                    success, total, failures, watermarked, audio_summary = payload
                    message, tone = completion_message(success, total, failures, watermarked)
                    if audio_summary:
                        message += f"\nAudio: {audio_summary}"
                    self.set_status(message, tone)
                    if success == total and success > 0:
                        self.progress["value"] = 100
                    if failures:
                        messagebox.showwarning("Some downloads failed",
                                               "\n\n".join(failures[:5]) +
                                               (f"\n\n… and {len(failures)-5} more." if len(failures) > 5 else ""),
                                               parent=self.root)
                elif event == "done":
                    self.set_busy(False)
        except queue.Empty:
            pass
        self.root.after(50, self.poll_events)

    def start_worker(self, work):
        self.set_busy(True)
        self.progress["value"] = 0
        self.set_status("Starting…", "working")

        def run():
            try:
                work()
            except Exception as exc:
                self.emit("error", str(exc))
            finally:
                self.emit("done")

        threading.Thread(target=run, daemon=True).start()

    def clear_results(self):
        for widget in self.video_list.winfo_children():
            widget.destroy()
        self.rows.clear()
        self.result_header.config(text="")
        self.selection_bar.pack_forget()
        self.selected_button.state(["disabled"])

    def fetch_result(self, url, playlist):
        count = 0

        def on_video(data):
            nonlocal count
            count += 1
            self.emit("status", f"Fetching video information ({count}/{data['total_videos']})…")
            self.emit("progress", count / data["total_videos"] * 100)

        self.emit("status", "Fetching available formats…")
        return process_url(url, playlist=playlist, progress_callback=on_video)

    def fetch_formats(self):
        choice = self.choose_url()
        if choice is None:
            return
        self.clear_results()
        self.start_worker(lambda: self.emit("results", self.fetch_result(*choice)))

    def show_results(self, result):
        self.clear_results()
        self.playlist = result["is_playlist"]
        self.result_header.config(text=(
            f"Playlist Videos (Total: {len(result['videos'])})" if self.playlist else "Video Information"
        ))
        for index, video in enumerate(result["videos"], 1):
            frame = ttk.LabelFrame(self.video_list, text=f"Video {index}", padding=8)
            frame.pack(fill="x", pady=4)
            ttk.Label(frame, text=video["title"], wraplength=650).pack(anchor="w")
            if video["status"] != "ready":
                ttk.Label(frame, text=video["status"], wraplength=650, foreground="red").pack(anchor="w")
                continue
            choices = format_choices(video["formats"])
            selected = tk.BooleanVar(value=True)
            checked = tk.BooleanVar(value=self.watermark_enabled.get())
            controls = []
            flags = ttk.Frame(frame)
            flags.pack(fill="x", pady=3)
            if self.playlist:
                select = ttk.Checkbutton(flags, text="Select for Download", variable=selected)
                select.pack(side="left", padx=(0, 12))
                controls.append(select)
            watermark = ttk.Checkbutton(flags, text="Add Watermark", variable=checked)
            watermark.pack(side="left")
            combo = ttk.Combobox(frame, state="readonly",
                                 values=[format_description(fmt) for fmt, _ in choices])
            combo.pack(fill="x")
            combo.current(0)
            audio_label = ttk.Label(frame, wraplength=650)
            audio_label.pack(anchor="w", pady=(4, 0))

            def update_audio_label(event=None, box=combo, options=choices,
                                   info=video, label=audio_label):
                index = box.current()
                if index >= 0:
                    fmt, audio = options[index]
                    label.config(text=f"Audio: {audio_track_description(audio or fmt, info['formats'])}")

            combo.bind("<<ComboboxSelected>>", update_audio_label)
            update_audio_label()
            controls.extend([watermark, combo])
            self.rows.append({"video": video, "selected": selected, "watermark": checked,
                              "choices": choices, "combo": combo, "controls": controls})
        if self.rows:
            self.selected_button.config(text="Download Selected Videos" if self.playlist else "Download Video")
            self.selection_bar.pack(side="bottom", fill="x", pady=6, before=self.results.winfo_children()[-1])
            self.set_status(f"Formats ready for {len(self.rows)} of {len(result['videos'])} video(s).")
        else:
            self.set_status("No downloadable formats were found. See video errors below.")

    def download_selected(self):
        jobs = []
        for row in self.rows:
            if not row["selected"].get():
                continue
            index = row["combo"].current()
            if index < 0:
                self.set_status("Select a video format first.")
                return
            fmt, audio = row["choices"][index]
            jobs.append((row["video"], fmt, audio, row["watermark"].get()))
        if not jobs:
            self.set_status("No videos selected for download.")
            return
        folder = self.choose_folder(self.playlist)
        if folder is not None:
            text = self.remember_text()
            self.start_worker(lambda: self.run_downloads(jobs, folder, text))

    def quick_download(self):
        choice = self.choose_url()
        if choice is None:
            return
        url, playlist = choice
        folder = self.choose_folder(playlist)
        if folder is None:
            return
        enabled = self.watermark_enabled.get()
        text = self.remember_text()
        self.clear_results()

        def work():
            result = self.fetch_result(url, playlist)
            jobs = []
            failures = []
            for video in result["videos"]:
                if video["status"] != "ready":
                    failures.append(f"{video['title']}: {video['status']}")
                    continue
                fmt, audio = format_choices(video["formats"])[0]
                jobs.append((video, fmt, audio, enabled))
            self.run_downloads(jobs, folder, text, failures)
        self.start_worker(work)

    def run_downloads(self, jobs, folder, text, failures=None):
        failures = list(failures or [])
        total = len(jobs) + len(failures)
        success = 0
        watermarked = 0
        audio_summary = None
        self.emit("progress", 0)
        for i, (video, fmt, audio, watermark) in enumerate(jobs, 1):
            audio_description = audio_track_description(audio or fmt, video.get("formats", ()))
            self.emit("status", f"Downloading {i} of {len(jobs)}: {video['title']} — Audio: {audio_description}")

            highest_progress = 0

            def progress(percent):
                nonlocal highest_progress
                # Stream progress may restart when switching from video to audio.
                # Never show completion until the final MP4 is actually saved.
                highest_progress = max(highest_progress, min(percent, 95))
                self.emit("progress", ((i - 1) + highest_progress / 100) / len(jobs) * 100)

            def stage(phase):
                current = f"{i} of {len(jobs)}: {video['title']}"
                messages = {
                    "downloading": f"Downloading {current} — Audio: {audio_description}",
                    "merging": f"Combining video and audio — {current}",
                    "downloaded": f"Download finished — preparing watermark ({current})" if watermark
                                  else f"Download finished — saving ({current})",
                    "watermarking": f"Download finished — applying watermark… {current}",
                    "saving": f"Watermark applied — saving final video ({current})" if watermark
                              else f"Saving final video — {current}",
                    "saved": f"Video downloaded and watermarked — {current}" if watermark
                             else f"Video downloaded — {current}",
                }
                if phase in messages:
                    self.emit("status", messages[phase])

            try:
                downloaded = download_video(
                    video["url"], fmt["format_id"], audio["format_id"] if audio else None,
                    folder, watermark=watermark, watermark_text=text,
                    progress_callback=progress, stage_callback=stage,
                )
                if not downloaded:
                    raise RuntimeError("Download did not complete.")
                success += 1
                if total == 1:
                    audio_summary = audio_description
                if watermark:
                    watermarked += 1
            except Exception as exc:
                failures.append(f"{video['title']}: {exc}")
            self.emit("progress", i / len(jobs) * 100)
        self.emit("complete", (success, total, failures, watermarked, audio_summary))


def main():
    root = tk.Tk()
    DownloaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
