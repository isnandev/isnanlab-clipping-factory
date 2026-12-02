"""Render final clips with word-by-word captions.

Engines:
  remotion  animated TikTok-style captions, hook title card, progress bar (needs Node + setup)
  ffmpeg    burned-in .ass captions with the active word highlighted (works everywhere)

Output: <clip_dir>/final.mp4, and a copy in <job>/final/NN-slug.mp4
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import common
from cut import FPS, OUT_H, OUT_W


def hex_to_ass(color: str) -> str:
    c = color.lstrip("#")
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H00{b}{g}{r}&".upper()


def pages(caps: list, max_words: int = 3, max_ms: int = 1200) -> list[list]:
    out, cur = [], []
    for c in caps:
        if cur and (len(cur) >= max_words or c["endMs"] - cur[0]["startMs"] > max_ms
                    or c["startMs"] - cur[-1]["endMs"] > 400):
            out.append(cur)
            cur = []
        cur.append(c)
        if re.search(r"[.!?,…]$", c["text"].strip()):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def ass_time(ms: int) -> str:
    cs = max(ms, 0) // 10
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_escape(t: str) -> str:
    return t.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def build_ass(caps: list, title: str, accent: str, upper: bool, duration_ms: int) -> str:
    hl = hex_to_ass(accent)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OUT_W}
PlayResY: {OUT_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Arial Black,128,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,2,80,80,560,1
Style: Title,Arial Black,84,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,18,0,8,90,90,230,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if title:
        t = title.upper() if upper else title
        ev.append(f"Dialogue: 1,{ass_time(0)},{ass_time(min(3500, duration_ms))},Title,,0,0,0,,"
                  f"{{\\fad(150,250)}}{ass_escape(t)}")
    for pg in pages(caps):
        for i, w in enumerate(pg):
            s = w["startMs"] if i else pg[0]["startMs"]
            e = pg[i + 1]["startMs"] if i + 1 < len(pg) else w["endMs"]
            if e <= s:
                continue
            parts = []
            for j, x in enumerate(pg):
                txt = ass_escape(x["text"].strip())
                txt = txt.upper() if upper else txt
                parts.append(f"{{\\c{hl}\\fscx108\\fscy108}}{txt}{{\\c&H00FFFFFF&\\fscx100\\fscy100}}"
                             if j == i else txt)
            ev.append(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Cap,,0,0,0,,{' '.join(parts)}")
    return head + "\n".join(ev) + "\n"


def render_ffmpeg(clip_dir: Path, meta: dict, caps: list, a, cfg: dict) -> None:
    dur_ms = int(meta["duration"] * 1000)
    title = (meta.get("hook") or meta.get("title") or "") if a.title else ""
    (clip_dir / "captions.ass").write_text(build_ass(caps, title, a.accent, a.upper, dur_ms), encoding="utf-8-sig")
    cmd = [common.tool("ffmpeg"), "-y", "-v", "error", "-stats", "-i", "vertical.mp4",
           "-vf", "subtitles=captions.ass", *common.encoder_args(cfg), "-c:a", "copy",
           "-movflags", "+faststart", "final.mp4"]
    if subprocess.run(cmd, cwd=clip_dir).returncode != 0:
        i = cmd.index("-c:v")
        cmd[i:i + len(common.encoder_args(cfg))] = common.encoder_args({"encoder": "libx264"})
        if subprocess.run(cmd, cwd=clip_dir).returncode != 0:
            sys.exit(f"[render] ffmpeg failed for {clip_dir.name}")


def render_remotion(clip_dir: Path, meta: dict, caps: list, a, cfg: dict) -> bool:
    ws = Path(cfg.get("remotion_dir", ""))
    npx = shutil.which("npx")
    if not (cfg.get("remotion") and ws.exists() and npx):
        return False
    props = {
        "video": "vertical.mp4", "captions": caps, "fps": FPS,
        "durationInFrames": max(1, int(round(meta["duration"] * FPS))),
        "title": (meta.get("hook") or meta.get("title") or "") if a.title else "",
        "accent": a.accent, "upper": a.upper, "progressBar": a.progress,
    }
    pf = clip_dir / "props.json"
    pf.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    cmd = [npx, "remotion", "render", "src/index.ts", "ClipFactory", str(clip_dir / "final.mp4"),
           f"--props={pf}", f"--public-dir={clip_dir}", "--log=warn", "--overwrite"]
    if a.concurrency:
        cmd.append(f"--concurrency={a.concurrency}")
    print("  $ " + " ".join(cmd), flush=True)
    # Remotion occasionally fails a clip with "No frame found at position" (seen on Windows,
    # not fixed by re-encoding or lower concurrency); the caller falls back to ffmpeg captions.
    return subprocess.run(cmd, cwd=ws).returncode == 0


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py render")
    ap.add_argument("job")
    ap.add_argument("--engine", default="auto", choices=["auto", "remotion", "ffmpeg"])
    ap.add_argument("--only", help="comma-separated clip ids")
    ap.add_argument("--accent", default="#FFD400", help="highlight colour for the active word")
    ap.add_argument("--upper", action="store_true", help="UPPERCASE captions")
    ap.add_argument("--no-title", dest="title", action="store_false", help="no hook title card")
    ap.add_argument("--no-progress", dest="progress", action="store_false", help="no progress bar (remotion)")
    ap.add_argument("--concurrency", help="Remotion render concurrency, e.g. 4 or 50%%")
    a = ap.parse_args(argv)

    job = Path(a.job).expanduser().resolve()
    cfg = common.load_config()
    only = {int(x) for x in a.only.split(",")} if a.only else None
    final_dir = job / "final"
    final_dir.mkdir(exist_ok=True)
    done = []
    for clip_dir in sorted((job / "clips").glob("*/")):
        if not (clip_dir / "vertical.mp4").exists():
            continue
        meta = json.loads((clip_dir / "clip.json").read_text(encoding="utf-8"))
        if only and int(meta["id"]) not in only:
            continue
        caps = json.loads((clip_dir / "captions.json").read_text(encoding="utf-8"))
        print(f"[render] {clip_dir.name}")
        engine = a.engine
        ok = False
        if engine in ("auto", "remotion"):
            ok = render_remotion(clip_dir, meta, caps, a, cfg)
            if not ok:
                if engine == "remotion":
                    sys.exit("[render] Remotion render failed or Remotion is not set up (cf.py doctor).")
                print("  Remotion unavailable or failed, using ffmpeg captions")
        if not ok:
            render_ffmpeg(clip_dir, meta, caps, a, cfg)
        dst = final_dir / f"{clip_dir.name}.mp4"
        shutil.copy2(clip_dir / "final.mp4", dst)
        done.append(dst)
    print(f"\n[render] {len(done)} clip(s) in {final_dir}")
    for d in done:
        print(f"  {d}")
