# SplitVideo

Local web app to split long videos into one hour segments.

## Requirements
- Python 3.9+
- ffmpeg and ffprobe available in PATH

## Setup
```bash
pip install -r requirements.txt
```

## Run
```bash
python app.py
```

The app opens at `http://127.0.0.1:8765`.

## One-click start (Windows)
Double-click `start.bat`. It creates a local venv, installs dependencies,
downloads ffmpeg into `tools/ffmpeg`, then launches the app.

## Use
1. Pick the source video.
2. Pick the destination folder (base).
3. Click "Split Video".

The tool creates a new folder named after the source file inside the destination
folder, and writes MP4 segments there.
