# YouTube Download and Watermark Tool

A Python-based desktop application that allows you to download YouTube videos with the best available quality and optionally add a moving watermark.

## Features
- Download individual YouTube videos or playlists
- Download Best Quality in one click (plus output-folder selection)
- Fetch formats manually and select individual playlist videos
- Smart format selection based on resolution, FPS, and codec
- Automatic best audio quality selection
- Optional moving text watermark, off by default, with editable wording
- User-friendly GUI interface

## Requirements
- Python 3.10+ with Tkinter
- FFmpeg and FFprobe
- yt-dlp and YouTube JavaScript support (see requirements.txt)

## Installation

1. Clone the repository:
```bash
git clone https://github.com/haithamthabt/YTDownloadWithWM.git
cd YTDownloadWithWM
```

2. Install FFmpeg and FFprobe. On macOS:
   ```bash
   brew install ffmpeg
   ```

3. **On macOS, double-click `Launch.command` in Finder.** The first launch creates a
   local Python virtual environment and installs the download dependencies.
   It uses a Tkinter-enabled Python already installed on your Mac. If Finder
   refuses to open the script, use Terminal once in the checkout:
   ```bash
   chmod +x Launch.command
   ```
   If an installation or startup step fails, the launcher shows the error.

   To run manually (including on Windows or Linux), install FFmpeg and a Python
   with Tkinter, then run these commands in your preferred Python environment:
   ```bash
   python -m pip install -r requirements.txt
   python main.py
   ```

   When YouTube changes its download service, update the launcher environment:
   ```bash
   .venv/bin/python -m pip install -U -r requirements.txt
   ```
   (On other platforms, update the Python environment used to run the app.)

## Usage

1. Paste an individual video URL or a playlist URL. If the URL points to a video
   within a playlist, choose whether to download just that video or the playlist.
2. Leave **Add Watermark** unchecked for an unwatermarked MP4. If checked, the
   default text is **LIMITLESS MEDIA**; edit the text field to change it.
   Custom text is remembered, but the checkbox starts unchecked each launch.
3. Choose one action:
   - **Download Best Quality:** select an output folder. The app automatically
     chooses the best available separate video and audio streams (or a combined
     stream when needed). For playlists, it downloads all available videos.
   - **Fetch Best Video Formats:** view available formats, choose the format,
     select or unselect individual playlist videos, and adjust their watermark
     checkboxes before clicking **Download Video** or **Download Selected Videos**.
4. The in-window status banner shows downloading, merging, watermarking (if enabled), and final completion. Single-video completion also displays the audio track selected.
5. Individual videos are saved directly in the selected folder; playlists use
   the existing `Videos` subfolder. Existing files are not overwritten.

Use the application only to download content you own or have permission to download.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests cover URL classification, format selection, playlist checkboxes, custom text,
download errors, and a real local yt-dlp/FFmpeg merge and watermark. No YouTube
downloads are required for the test suite.

## How It Works

### Video Format Selection
1. **Resolution**: Finds formats with the highest available resolution
2. **FPS**: Among the best resolution, selects formats with the highest FPS
3. **Codec**: Prioritizes VP9 over AVC1 for better quality

### Audio Selection
- Prioritizes the original audio track (based on YouTube metadata), then chooses the highest available bitrate within the preferred track. Explicitly dubbed/descriptive tracks are excluded. If YouTube does not identify the original track, the app uses a non-dubbed/default track and labels it original unconfirmed.
- Merges with the selected video format during download

### Watermarking
- Uses FFmpeg to add a moving text watermark
- Re-encodes the video when a watermark is enabled; otherwise merges/remuxes the selected streams without re-encoding
- Optimized encoding settings for best quality/size ratio

## Project Structure

```
YTDownloadWithWM/
├── main.py          # GUI and main application logic
├── downloader.py    # YouTube download functionality
├── watermark.py     # FFmpeg watermarking implementation
├── Launch.command   # macOS double-click launcher
└── requirements.txt # Python dependencies
```

### Components

#### main.py
- Tkinter-based GUI interface
- Handles user interactions and display
- Manages the download workflow

#### downloader.py
- YouTube video information extraction
- Format filtering and selection
- Download and merge functionality

#### watermark.py
- FFmpeg-based video processing
- Moving watermark implementation
- Video encoding optimization

## License
This project is licensed under the MIT License - see the LICENSE file for details.

## Credits
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) for YouTube download functionality
- [FFmpeg](https://ffmpeg.org/) for video processing
