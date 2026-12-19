#!/bin/bash
# Double-click from Finder. Keep a dedicated Python environment in this checkout.
set -e
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
trap 'echo; echo "Launch failed. Review the message above."; read -r -p "Press Return to close..."' ERR

if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
    echo "FFmpeg and FFprobe are required. Install them with: brew install ffmpeg"
    false
fi

if [[ ! -x .venv/bin/python ]]; then
    python_cmd=""
    # Prefer an active/current Python, but also check common Apple Silicon and
    # python.org paths if the first interpreter lacks Tk.
    for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import tkinter, sys; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; then
            python_cmd="$candidate"
            break
        fi
    done
    if [[ -z "$python_cmd" ]]; then
        echo "Install Python 3.10+ with Tkinter support (for example from python.org), then reopen Launch.command."
        false
    fi
    "$python_cmd" -m venv .venv
fi

.venv/bin/python -c 'import tkinter' || {
    echo "The local .venv Python does not have Tkinter. Recreate it with a Tk-enabled Python."
    false
}
export PATH="$PWD/.venv/bin:$PATH"
if ! .venv/bin/python -c 'import yt_dlp, yt_dlp_ejs' >/dev/null 2>&1 || ! command -v deno >/dev/null 2>&1; then
    echo "Installing yt-dlp and its YouTube JavaScript support (first launch only)..."
    .venv/bin/python -m pip install -r requirements.txt
fi

.venv/bin/python main.py
