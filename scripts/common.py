"""Shared helpers for isnanlab-clipping-factory. Standard library only, so it
works before any dependency is installed and on Windows, macOS and Linux."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_DIR = SKILL_DIR / "remotion-template"


def state_dir() -> Path:
    """Where the venv, models, Remotion workspace and config live.
    Override with CLIPPING_FACTORY_HOME."""
    env = os.environ.get("CLIPPING_FACTORY_HOME")
    d = Path(env).expanduser() if env else Path.home() / ".isnanlab-clipping-factory"
    d.mkdir(parents=True, exist_ok=True)
    return d


def venv_dir() -> Path:
    return state_dir() / "venv"


def venv_python() -> Path:
    v = venv_dir()
    return v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def config_path() -> Path:
    return state_dir() / "config.json"


def load_config() -> dict:
    p = config_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def save_config(cfg: dict) -> None:
    config_path().write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def system_info() -> dict:
    mach = platform.machine().lower()
    return {
        "os": {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux"),
        "arch": "arm64" if mach in ("arm64", "aarch64") else "x64" if mach in ("x86_64", "amd64") else mach,
        "python": platform.python_version(),
    }


def which(name: str) -> str | None:
    return shutil.which(name)


def tool(name: str) -> str:
    """Resolve ffmpeg / ffprobe: config first, then PATH."""
    cfg = load_config()
    p = cfg.get(name)
    if p and Path(p).exists():
        return p
    found = which(name)
    if found:
        return found
    sys.exit(f"[clipping-factory] {name} not found. Run: python cf.py setup")


def run(cmd: list, cwd: str | Path | None = None, check: bool = True, quiet: bool = False,
        capture: bool = False) -> subprocess.CompletedProcess:
    cmd = [str(c) for c in cmd]
    if not quiet:
        print("  $ " + " ".join(_q(c) for c in cmd), flush=True)
    r = subprocess.run(cmd, cwd=str(cwd) if cwd else None, text=True, encoding="utf-8",
                       errors="replace", capture_output=capture or quiet)
    if check and r.returncode != 0:
        if r.stderr:
            print(r.stderr[-3000:], file=sys.stderr)
        sys.exit(f"[clipping-factory] command failed ({r.returncode}): {cmd[0]}")
    return r


def _q(s: str) -> str:
    return f'"{s}"' if (" " in s or not s) else s


def ffprobe_info(path: Path) -> dict:
    r = run([tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_format",
             "-show_streams", path], quiet=True)
    data = json.loads(r.stdout)
    v = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    info = {"duration": float(data["format"].get("duration", 0)), "has_audio":
            any(s.get("codec_type") == "audio" for s in data["streams"])}
    if v:
        w, h = int(v["width"]), int(v["height"])
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = abs(int(float(sd["rotation"])))
        if rot in (90, 270):
            w, h = h, w
        num, _, den = v.get("avg_frame_rate", "30/1").partition("/")
        fps = float(num) / float(den or 1) if float(den or 1) else 30.0
        info.update(width=w, height=h, fps=fps or 30.0)
    return info


def encoder_args(cfg: dict | None = None) -> list[str]:
    """Video encoder args picked by setup (hardware if it works, else libx264)."""
    enc = (cfg or load_config()).get("encoder", "libx264")
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"]
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", "22", "-look_ahead", "0"]
    if enc == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "20", "-qp_p", "22"]
    if enc == "h264_videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", "8M", "-allow_sw", "1"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]


def slugify(text: str, maxlen: int = 40) -> str:
    s = re.sub(r"[^\w\s-]", "", text, flags=re.UNICODE).strip().lower()
    s = re.sub(r"[\s_-]+", "-", s)
    return (s[:maxlen].strip("-")) or "clip"


def fmt_ts(sec: float) -> str:
    m, s = divmod(max(sec, 0), 60)
    h, m = divmod(int(m), 60)
    return f"{h:d}:{m:02d}:{s:04.1f}" if h else f"{m:02d}:{s:04.1f}"


def parse_ts(v) -> float:
    """Accept seconds (number or str) or [hh:]mm:ss(.ms)."""
    if isinstance(v, (int, float)):
        return float(v)
    parts = [float(p) for p in str(v).strip().split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec
