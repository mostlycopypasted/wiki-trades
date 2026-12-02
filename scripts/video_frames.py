#!/usr/bin/env python3
"""Extract still frames from a session recording (YouTube link or local video).

Used by the trading-transcript-ingest skill (step 8) to check the levels and pair
names a Fireflies transcript garbles. The frames are read as images (Read tool).

  python3 scripts/video_frames.py <url-or-file> --at 700 1600 2150 --out DIR
  python3 scripts/video_frames.py <url-or-file> --at 11:40 26:40 --fireflies --offset 306
  python3 scripts/video_frames.py <url-or-file> --every 150 --out DIR

--at accepts seconds or mm:ss. With --fireflies the times are Fireflies transcript
times and are converted to video time (video = fireflies - offset). The offset is
how much later the transcript starts than the video; calibrate it from one frame
(a subtitle or the clock overlay) and then pass it.

No system ffmpeg is needed: if none is on PATH, a bundled one is installed once into
~/.cache/wiki-trades/video/venv (imageio-ffmpeg). YouTube serves split streams
only, so the 720p H.264 video-only stream (-f 136, about 90 MB for 40 min) is
downloaded and remuxed once, then cached under ~/.cache/wiki-trades/video/<id>/.
480p is not legible for the small TAT labels; use the default 720.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

CACHE = Path.home() / ".cache" / "wiki-trades" / "video"


def ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    venv = CACHE / "venv"
    py = venv / "bin" / "python"
    if not py.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-q", "imageio-ffmpeg"], check=True)
    out = subprocess.run(
        [str(py), "-c", "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())"],
        check=True, capture_output=True, text=True)
    return out.stdout.strip()


def parse_time(s: str) -> float:
    if ":" in s:
        parts = [float(p) for p in s.split(":")]
        sec = 0.0
        for p in parts:
            sec = sec * 60 + p
        return sec
    return float(s)


def fetch(source: str, height: int, ff: str) -> Path:
    """Return a seekable local mp4 for a URL or a path."""
    if not re.match(r"^https?://", source):
        p = Path(source).expanduser()
        if not p.exists():
            sys.exit(f"file not found: {p}")
        return p
    m = re.search(r"(?:v=|/live/|youtu\.be/|/shorts/)([\w-]{11})", source)
    vid = m.group(1) if m else re.sub(r"\W+", "_", source)[-40:]
    d = CACHE / vid
    d.mkdir(parents=True, exist_ok=True)
    final = d / f"{height}p.mp4"
    if final.exists() and final.stat().st_size > 1_000_000:
        return final
    raw = d / f"{height}p_raw.mp4"
    fmt = f"bv[height<={height}][vcodec^=avc1]/bv[height<={height}][ext=mp4]"
    cmd = ["yt-dlp", "--no-playlist", "--no-progress", "-f", fmt, "-o", str(raw), source]
    print("downloading:", " ".join(cmd), file=sys.stderr)
    subprocess.run(cmd, check=True)
    subprocess.run([ff, "-v", "error", "-y", "-i", str(raw), "-c", "copy",
                    "-movflags", "+faststart", str(final)], check=True)
    raw.unlink(missing_ok=True)
    return final


def duration(ff: str, video: Path) -> float:
    r = subprocess.run([ff, "-i", str(video)], capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="YouTube URL or local video file")
    ap.add_argument("--at", nargs="+", default=[], help="times: seconds or mm:ss")
    ap.add_argument("--every", type=float, help="also take a frame every N seconds")
    ap.add_argument("--fireflies", action="store_true", help="--at times are Fireflies transcript times")
    ap.add_argument("--offset", type=float, default=0.0,
                    help="seconds: video time = fireflies time - offset (with --fireflies)")
    ap.add_argument("--height", type=int, default=720, help="stream height for URLs (default 720)")
    ap.add_argument("--out", default=".", help="output directory")
    a = ap.parse_args()

    ff = ffmpeg_exe()
    video = fetch(a.source, a.height, ff)
    dur = duration(ff, video)
    times = []
    for t in a.at:
        v = parse_time(t)
        times.append(v - a.offset if a.fireflies else v)
    if a.every:
        t = 0.0
        while t < dur:
            times.append(t)
            t += a.every
    if not times:
        print(f"{video} duration {dur:.1f}s (no --at/--every given)")
        return
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    print(f"video {video} duration {dur:.1f}s")
    for t in sorted(set(round(x, 1) for x in times)):
        if t < 0 or (dur and t > dur):
            print(f"skip {t}s (outside 0-{dur:.0f}s)")
            continue
        dest = out / f"t{int(t):05d}.jpg"
        subprocess.run([ff, "-v", "error", "-ss", str(t), "-i", str(video),
                        "-frames:v", "1", "-q:v", "2", "-y", str(dest)], check=True)
        print(dest)


if __name__ == "__main__":
    main()
