"""Download a URL with yt-dlp (or take a local file) into a job folder.

Job folder layout:
  <out>/<slug>/source.mp4   video
  <out>/<slug>/audio.wav    16 kHz mono, for Whisper
  <out>/<slug>/subs.*.json3 YouTube captions if available (word timing on auto captions)
  <out>/<slug>/job.json     metadata
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import common


def is_url(s: str) -> bool:
    return s.startswith(("http://", "https://", "www."))


def ytdlp_base() -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings"]
    cfg = common.load_config()
    if cfg.get("ffmpeg"):
        cmd += ["--ffmpeg-location", str(Path(cfg["ffmpeg"]).parent)]
    # YouTube needs a JS runtime; yt-dlp uses deno by default, Node works too.
    if USE_NODE_JS and not shutil.which("deno") and shutil.which("node"):
        cmd += ["--js-runtimes", "node"]
    return cmd


USE_NODE_JS = True


def fetch_meta(url: str) -> dict:
    global USE_NODE_JS
    r = subprocess.run([*ytdlp_base(), "-J", url], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0 and "no such option" in r.stderr:  # older yt-dlp
        USE_NODE_JS = False
        r = subprocess.run([*ytdlp_base(), "-J", url], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(r.stderr[-2000:], file=sys.stderr)
        sys.exit("[ingest] yt-dlp could not read this URL.")
    return json.loads(r.stdout)


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py ingest")
    ap.add_argument("source", help="YouTube/other URL or a local video file")
    ap.add_argument("--out", default="clips", help="output root folder (default ./clips)")
    ap.add_argument("--name", help="job folder name (default: from the video title)")
    ap.add_argument("--lang", help="caption language to fetch, e.g. id or en (default: original)")
    ap.add_argument("--max-height", type=int, default=1080)
    ap.add_argument("--section", help="only download part, e.g. 10:00-25:00")
    ap.add_argument("--chat", action="store_true",
                    help="also download the live chat replay (streams; used by `signals`, can take minutes)")
    a = ap.parse_args(argv)

    out_root = Path(a.out).expanduser().resolve()
    ffmpeg = common.tool("ffmpeg")
    meta: dict = {}

    if is_url(a.source):
        meta = fetch_meta(a.source)
        name = a.name or common.slugify(meta.get("title") or meta.get("id") or "video")
        job = out_root / name
        job.mkdir(parents=True, exist_ok=True)
        fmt = (f"bv*[height<={a.max_height}][ext=mp4]+ba[ext=m4a]/"
               f"bv*[height<={a.max_height}]+ba/b[height<={a.max_height}]/b")
        cmd = [*ytdlp_base(), "-f", fmt, "--merge-output-format", "mp4",
               "-o", str(job / "source.%(ext)s"), a.source]
        if a.section:
            cmd[-1:-1] = ["--download-sections", f"*{a.section}", "--force-keyframes-at-cuts"]
        common.run(cmd)
        # Captions are a separate, non-fatal call (rate limits shouldn't kill the job).
        langs = f"{a.lang}.*,{a.lang}" if a.lang else ".*-orig,en.*"
        common.run([*ytdlp_base(), "--skip-download", "--write-subs", "--write-auto-subs",
                    "--sub-langs", langs, "--sub-format", "json3", "-o", str(job / "subs.%(ext)s"),
                    a.source], check=False)
        if a.chat and "live_chat" in (meta.get("subtitles") or {}):
            print("[ingest] downloading live chat replay (long streams take several minutes)")
            common.run([*ytdlp_base(), "--skip-download", "--write-subs", "--sub-langs", "live_chat",
                        "-o", str(job / "chat.%(ext)s"), a.source], check=False)
        src = next(job.glob("source.*"))
        if src.suffix != ".mp4":
            src.rename(job / "source.mp4")
    else:
        p = Path(a.source).expanduser().resolve()
        if not p.exists():
            sys.exit(f"[ingest] file not found: {p}")
        name = a.name or common.slugify(p.stem)
        job = out_root / name
        job.mkdir(parents=True, exist_ok=True)
        dst = job / "source.mp4"
        if p.suffix.lower() == ".mp4":
            if not dst.exists():
                shutil.copy2(p, dst)
        else:
            common.run([ffmpeg, "-y", "-i", p, "-c:v", "copy", "-c:a", "aac", dst], check=False)
            if not dst.exists():
                common.run([ffmpeg, "-y", "-i", p, *common.encoder_args(), "-c:a", "aac", dst])
        meta = {"title": p.stem}

    src = job / "source.mp4"
    info = common.ffprobe_info(src)
    if info["has_audio"]:
        common.run([ffmpeg, "-y", "-loglevel", "error", "-i", src, "-vn", "-ac", "1", "-ar", "16000",
                    "-c:a", "pcm_s16le", job / "audio.wav"])
    job_meta = {
        "source": a.source, "title": meta.get("title"), "channel": meta.get("channel") or meta.get("uploader"),
        "language": a.lang or meta.get("language"), "duration": info["duration"],
        "width": info.get("width"), "height": info.get("height"), "fps": info.get("fps"),
        "subs": [p.name for p in job.glob("subs.*.json3")],
        "heatmap": meta.get("heatmap"), "chapters": meta.get("chapters"),
        "has_chat": any(job.glob("*.live_chat.json")),
    }
    (job / "job.json").write_text(json.dumps(job_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[ingest] job ready: {job}")
    print(f"  {info.get('width')}x{info.get('height')} {info['duration']:.0f}s, "
          f"captions: {', '.join(job_meta['subs']) or 'none'}")
