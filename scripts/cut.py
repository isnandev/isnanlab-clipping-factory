"""Cut clips listed in <job>/clips.json and reframe them to 1080x1920.

clips.json (written by the agent after reading transcript.txt / signals.txt):
{
  "clips": [
    {"id": 1, "start": "03:12.4", "end": "04:01.0", "title": "Short punchy title",
     "hook": "first-line hook text", "score": 88, "reason": "why it works", "layout": "auto"}
  ]
}
start/end accept seconds or [hh:]mm:ss(.s). layout: auto | crop | fit | split.
Optional "facecam": [x, y, w, h] (face box in source pixels) forces split layout.

Each clip gets <job>/clips/NN-slug/ with:
  vertical.mp4    1080x1920, 30 fps, no captions yet
  captions.json   word captions relative to the clip (Remotion Caption format)
  clip.json       resolved times, title, hook, layout
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import common

OUT_W, OUT_H, FPS = 1080, 1920, 30
SAMPLE_FPS = 4
SPLIT_TOP_H = 760  # facecam panel height in split layout; gameplay gets the rest
DET_W = 640


# ---------------------------------------------------------------- face tracking
def load_detector(cfg: dict):
    import cv2

    if cfg.get("face_backend") == "yunet" and cfg.get("yunet_model"):
        det = cv2.FaceDetectorYN.create(cfg["yunet_model"], "", (DET_W, 360), 0.6, 0.3, 50)

        def detect(img):
            h, w = img.shape[:2]
            det.setInputSize((w, h))
            _, faces = det.detect(img)
            return [] if faces is None else [(f[0], f[1], f[2], f[3]) for f in faces]
        return detect

    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def detect(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return [tuple(r) for r in casc.detectMultiScale(g, 1.1, 5, minSize=(30, 30))]
    return detect


def sample_frames(src: Path, start: float, dur: float, src_w: int, src_h: int):
    import numpy as np

    dh = int(round(src_h * DET_W / src_w / 2) * 2)
    cmd = [common.tool("ffmpeg"), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
           "-vf", f"fps={SAMPLE_FPS},scale={DET_W}:{dh}", "-f", "rawvideo", "-pix_fmt", "bgr24", "pipe:1"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size = DET_W * dh * 3
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        yield np.frombuffer(buf, np.uint8).reshape(dh, DET_W, 3)
    p.wait()


def face_track(src: Path, start: float, dur: float, info: dict, cfg: dict) -> tuple[list, float, list]:
    """Return per-sample face center x (detector pixels, or None), hit ratio, and
    every face box seen per sample (for facecam detection)."""
    detect = load_detector(cfg)
    xs, prev, boxes = [], None, []
    for img in sample_frames(src, start, dur, info["width"], info["height"]):
        faces = detect(img)
        boxes.append([tuple(float(v) for v in f) for f in faces])
        if not faces:
            xs.append(None)
            continue
        big = max(f[2] * f[3] for f in faces)
        cands = [f for f in faces if f[2] * f[3] >= 0.6 * big]  # ignore small background faces
        if prev is not None:
            f = min(cands, key=lambda f: abs(f[0] + f[2] / 2 - prev))  # stick with current speaker
        else:
            f = max(cands, key=lambda f: f[2] * f[3])
        prev = f[0] + f[2] / 2
        xs.append(prev)
    hits = sum(x is not None for x in xs)
    return xs, (hits / len(xs) if xs else 0.0), boxes


def find_facecam(boxes: list, det_w: int, det_h: int) -> tuple | None:
    """A streamer facecam is a face that stays in one place, away from the frame center,
    in most samples (game characters move). Returns the median box (detector px) or None."""
    if not boxes:
        return None
    cell = 40
    buckets: dict[tuple, list] = {}
    for frame in boxes:
        seen = set()
        for b in frame:
            key = (int((b[0] + b[2] / 2) // cell), int((b[1] + b[3] / 2) // cell))
            if key not in seen:
                buckets.setdefault(key, []).append(b)
                seen.add(key)
    if not buckets:
        return None
    # merge neighbouring cells so a face sitting on a cell edge counts once
    best_key = max(buckets, key=lambda k: sum(len(buckets.get((k[0] + i, k[1] + j), []))
                                               for i in (-1, 0, 1) for j in (-1, 0, 1)))
    group = [b for i in (-1, 0, 1) for j in (-1, 0, 1) for b in buckets.get((best_key[0] + i, best_key[1] + j), [])]
    if len(group) < 0.45 * len(boxes):
        return None
    med = [sorted(v)[len(v) // 2] for v in zip(*[g[:4] for g in group])]
    cx, cy = med[0] + med[2] / 2, med[1] + med[3] / 2
    central = abs(cx - det_w / 2) < det_w * 0.2 and abs(cy - det_h / 2) < det_h * 0.25
    small = med[2] < det_w * 0.2
    return tuple(med) if (small and not central) else None


def split_regions(face: tuple, sw: int, sh: int, top_h: int) -> tuple[tuple, tuple]:
    """Source-pixel crops for the top (facecam) and bottom (gameplay) panels."""
    fx, fy, fw, fh = face
    ar_top = OUT_W / top_h
    h = min(sh, fh * 2.6)
    w = min(sw, h * ar_top)
    h = w / ar_top
    cx, cy = fx + fw / 2, fy + fh / 2 + fh * 0.15
    x = max(0, min(sw - w, cx - w / 2))
    y = max(0, min(sh - h, cy - h / 2))
    top = tuple(int(v) // 2 * 2 for v in (w, h, x, y))
    bh = sh
    bw = min(sw, bh * OUT_W / (OUT_H - top_h))
    bot = tuple(int(v) // 2 * 2 for v in (bw, bh, (sw - bw) / 2, 0))
    return top, bot


def stabilize(xs: list, frame_w: float) -> list[tuple[float, float]]:
    """Fill gaps, median-smooth, then hold the virtual camera still until the face
    leaves a dead zone for 0.5 s; then cut to it. Returns [(time_sec, center_x)]."""
    if not any(x is not None for x in xs):
        return [(0.0, frame_w / 2)]
    filled, last = [], next(x for x in xs if x is not None)
    for x in xs:
        last = x if x is not None else last
        filled.append(last)
    k = 2
    med = [sorted(filled[max(0, i - k):i + k + 1])[len(filled[max(0, i - k):i + k + 1]) // 2]
           for i in range(len(filled))]
    dead, hold = 0.07 * frame_w, int(SAMPLE_FPS * 0.5)
    cur, out, away = med[0], [(0.0, med[0])], 0
    for i, x in enumerate(med):
        away = away + 1 if abs(x - cur) > dead else 0
        if away >= hold:
            cur = sum(med[i - hold + 1:i + 1]) / hold
            out.append((round((i - hold + 1) / SAMPLE_FPS, 3), cur))
            away = 0
    return out


# ---------------------------------------------------------------- ffmpeg
def render_vertical(src: Path, clip_dir: Path, start: float, dur: float, info: dict, layout: str,
                    cfg: dict, facecam: list | None = None) -> str:
    sw, sh = info["width"], info["height"]
    target_ratio = OUT_W / OUT_H
    det_h = int(round(sh * DET_W / sw / 2) * 2)
    scale = sw / DET_W
    xs = boxes = None
    if facecam:  # given in source pixels by the user / clips.json
        layout = "split"
    if layout in ("auto", "split", "crop") and not facecam and sw / sh > target_ratio * 1.15:
        xs, ratio, boxes = face_track(src, start, dur, info, cfg)
        cam = find_facecam(boxes, DET_W, det_h)
        if cam:
            facecam = [v * scale for v in cam]
        if layout == "auto":
            layout = "split" if cam else ("crop" if ratio >= 0.35 else "fit")
            print(f"  faces in {ratio:.0%} of samples, facecam {'found' if cam else 'none'} -> {layout}")
    elif layout == "auto":
        layout = "fit"  # already (nearly) vertical
    if layout == "split" and not facecam:
        print("  no facecam found, using fit")
        layout = "fit"
    tail = f"setsar=1,fps={FPS},format=yuv420p[v]"
    if layout == "split":
        top_h = SPLIT_TOP_H
        (tw, th, tx, ty), (bw, bh, bx, by) = split_regions(tuple(facecam), sw, sh, top_h)
        graph = (f"[0:v]split[a][b];[a]crop={tw}:{th}:{tx}:{ty},scale={OUT_W}:{top_h}:flags=lanczos[t];"
                 f"[b]crop={bw}:{bh}:{bx}:{by},scale={OUT_W}:{OUT_H - top_h}:flags=lanczos[g];"
                 f"[t][g]vstack,{tail}")
    elif layout == "crop":
        if xs is None:
            xs, _, _ = face_track(src, start, dur, info, cfg)
        cw = int(round(sh * target_ratio / 2) * 2)
        keys = stabilize(xs, DET_W)

        def to_x(cx: float) -> int:
            x = cx * scale - cw / 2
            return int(max(0, min(sw - cw, x)) // 2 * 2)
        (clip_dir / "crop_cmds.txt").write_text(
            "".join(f"{t:.3f} crop x {to_x(cx)};\n" for t, cx in keys), encoding="utf-8")
        graph = (f"[0:v]sendcmd=f=crop_cmds.txt,crop={cw}:{sh}:{to_x(keys[0][1])}:0,"
                 f"scale={OUT_W}:{OUT_H}:flags=lanczos,{tail}")
    else:
        graph = (f"[0:v]split[a][b];[a]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
                 f"crop={OUT_W}:{OUT_H},boxblur=20:2,eq=brightness=-0.08[bg];"
                 f"[b]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease[fg];"
                 f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{tail}")
    # cwd = clip_dir so sendcmd's relative path never meets a Windows drive colon
    cmd = [common.tool("ffmpeg"), "-y", "-v", "error", "-stats", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
           "-i", str(src), "-filter_complex", graph, "-map", "[v]", "-map", "0:a?",
           *common.encoder_args(cfg), "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
           "-movflags", "+faststart", "vertical.mp4"]
    r = subprocess.run(cmd, cwd=clip_dir)
    if r.returncode != 0 and cfg.get("encoder") != "libx264":
        print("  hardware encoder failed, retrying with libx264")
        i = cmd.index("-c:v")
        cmd[i:i + len(common.encoder_args(cfg))] = common.encoder_args({"encoder": "libx264"})
        r = subprocess.run(cmd, cwd=clip_dir)
    if r.returncode != 0:
        sys.exit(f"[cut] ffmpeg failed for {clip_dir.name}")
    return layout


# ---------------------------------------------------------------- main
def snap(words: list, start: float, end: float) -> tuple[float, float]:
    """Snap to word boundaries so clips never start or end mid-word."""
    inside = [w for w in words if w["e"] > start - 0.3 and w["s"] < end + 0.3]
    if not inside:
        return start, end
    s = max(0.0, inside[0]["s"] - 0.15)
    e = inside[-1]["e"] + 0.25
    return s, e


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py cut")
    ap.add_argument("job")
    ap.add_argument("--layout", choices=["auto", "crop", "fit", "split"], help="override every clip's layout")
    ap.add_argument("--facecam", help="facecam face box in source pixels x,y,w,h (forces split layout)")
    ap.add_argument("--only", help="comma-separated clip ids to process")
    a = ap.parse_args(argv)

    job = Path(a.job).expanduser().resolve()
    cfg = common.load_config()
    spec = json.loads((job / "clips.json").read_text(encoding="utf-8"))
    clips = spec["clips"] if isinstance(spec, dict) else spec
    words = json.loads((job / "transcript.json").read_text(encoding="utf-8"))["words"] \
        if (job / "transcript.json").exists() else []
    src = job / "source.mp4"
    info = common.ffprobe_info(src)
    only = {int(x) for x in a.only.split(",")} if a.only else None

    for n, c in enumerate(clips, 1):
        cid = int(c.get("id", n))
        if only and cid not in only:
            continue
        start, end = common.parse_ts(c["start"]), common.parse_ts(c["end"])
        start, end = snap(words, start, end)
        end = min(end, info["duration"])
        dur = end - start
        if dur <= 1:
            print(f"[cut] skip clip {cid}: too short")
            continue
        clip_dir = job / "clips" / f"{cid:02d}-{common.slugify(c.get('title', 'clip'), 32)}"
        clip_dir.mkdir(parents=True, exist_ok=True)
        print(f"[cut] clip {cid}: {common.fmt_ts(start)} -> {common.fmt_ts(end)} ({dur:.1f}s)  {clip_dir.name}")
        facecam = c.get("facecam") or (
            [float(v) for v in a.facecam.split(",")] if a.facecam else None)
        layout = render_vertical(src, clip_dir, start, dur, info, a.layout or c.get("layout", "auto"), cfg,
                                 facecam)

        caps = [{"text": w["w"], "startMs": int(round((max(w["s"], start) - start) * 1000)),
                 "endMs": int(round((min(w["e"], end) - start) * 1000)),
                 "timestampMs": int(round(((w["s"] + w["e"]) / 2 - start) * 1000)), "confidence": None}
                for w in words if w["e"] > start and w["s"] < end]
        (clip_dir / "captions.json").write_text(json.dumps(caps, ensure_ascii=False), encoding="utf-8")
        meta = {**c, "id": cid, "start_sec": round(start, 3), "end_sec": round(end, 3),
                "duration": round(dur, 3), "layout": layout}
        (clip_dir / "clip.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[cut] done. Next: python cf.py render \"{job}\"")
