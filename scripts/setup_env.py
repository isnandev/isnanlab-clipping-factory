"""Cross-platform setup and doctor. Standard library only.

Installs into a private state dir (default ~/.isnanlab-clipping-factory):
  venv/      Python 3.12 managed by uv (faster-whisper / mlx-whisper, OpenCV, yt-dlp)
  models/    YuNet face detector
  remotion/  Remotion workspace copied from the skill's remotion-template
  config.json  resolved tool paths and choices

Nothing needs admin rights unless you pass --system (then it may call
winget / brew / apt-get / dnf / pacman, which can prompt for a password).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import common

YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
LINUX_CHROME_LIBS_APT = ["libnss3", "libdbus-1-3", "libatk1.0-0", "libgbm-dev", "libasound2t64",
                         "libxrandr2", "libxkbcommon-dev", "libxfixes3", "libxcomposite1",
                         "libxdamage1", "libatk-bridge2.0-0", "libpango-1.0-0", "libcairo2", "libcups2"]


def log(msg: str) -> None:
    print(f"[setup] {msg}", flush=True)


def sh(cmd, check=True, **kw):
    print("  $ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=check, **kw)


# ---------------------------------------------------------------- uv / venv
def find_uv() -> list[str] | None:
    if shutil.which("uv"):
        return [shutil.which("uv")]
    home = Path.home()
    for p in (home / ".local/bin/uv", home / ".local/bin/uv.exe", home / ".cargo/bin/uv",
              home / ".cargo/bin/uv.exe"):
        if p.exists():
            return [str(p)]
    r = subprocess.run([sys.executable, "-m", "uv", "--version"], capture_output=True)
    if r.returncode == 0:
        return [sys.executable, "-m", "uv"]
    return None


def ensure_uv() -> list[str]:
    uv = find_uv()
    if uv:
        return uv
    log("uv not found, installing it (user-level, no admin)")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--quiet", "uv"])
    if r.returncode != 0:
        log("pip install failed (externally managed Python?), using the official uv installer")
        if os.name == "nt":
            sh(["powershell", "-ExecutionPolicy", "ByPass", "-NoProfile", "-c",
                "irm https://astral.sh/uv/install.ps1 | iex"], check=False)
        else:
            sh(["sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"], check=False)
    uv = find_uv()
    if not uv:
        sys.exit("Could not install uv. Install it manually (https://docs.astral.sh/uv/) and rerun setup.")
    return uv


def ensure_venv(uv: list[str]) -> None:
    vp = common.venv_python()
    if vp.exists():
        log(f"venv ok: {common.venv_dir()}")
        return
    log("creating Python 3.12 venv (uv downloads Python if needed)")
    sh([*uv, "venv", "--python", "3.12", str(common.venv_dir())])


def pip_install(uv: list[str], pkgs: list[str]) -> bool:
    r = sh([*uv, "pip", "install", "--python", str(common.venv_python()), *pkgs], check=False)
    return r.returncode == 0


def venv_check(code: str) -> tuple[bool, str]:
    r = subprocess.run([str(common.venv_python()), "-c", code], capture_output=True, text=True)
    return r.returncode == 0, (r.stdout or r.stderr).strip()


# ---------------------------------------------------------------- ffmpeg
def system_install(pkg_by_mgr: dict[str, str]) -> bool:
    os_name = common.system_info()["os"]
    if os_name == "windows" and shutil.which("winget"):
        p = pkg_by_mgr.get("winget")
        return bool(p) and sh(["winget", "install", "-e", "--id", p, "--accept-source-agreements",
                               "--accept-package-agreements"], check=False).returncode == 0
    if os_name == "macos" and shutil.which("brew"):
        p = pkg_by_mgr.get("brew")
        return bool(p) and sh(["brew", "install", p], check=False).returncode == 0
    sudo = [] if hasattr(os, "geteuid") and os.geteuid() == 0 else ["sudo"]
    for mgr, args in (("apt-get", ["install", "-y"]), ("dnf", ["install", "-y"]),
                      ("pacman", ["-S", "--noconfirm"])):
        if shutil.which(mgr) and pkg_by_mgr.get(mgr):
            return sh([*sudo, mgr, *args, *pkg_by_mgr[mgr].split()], check=False).returncode == 0
    return False


def ensure_ffmpeg(uv: list[str], use_system: bool, cfg: dict) -> None:
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not (ff and fp) and use_system:
        log("installing ffmpeg with the system package manager")
        system_install({"winget": "Gyan.FFmpeg", "brew": "ffmpeg", "apt-get": "ffmpeg",
                        "dnf": "ffmpeg", "pacman": "ffmpeg"})
        ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not (ff and fp):
        log("ffmpeg not on PATH, using static-ffmpeg inside the venv (no admin needed)")
        pip_install(uv, ["static-ffmpeg"])
        ok, out = venv_check("from static_ffmpeg import run;"
                             "a,b=run.get_or_fetch_platform_executables_else_raise();print(a);print(b)")
        if ok:
            lines = out.splitlines()
            ff, fp = lines[-2], lines[-1]
    if not (ff and fp):
        sys.exit("ffmpeg could not be installed. Install ffmpeg manually, or rerun with --system.")
    cfg["ffmpeg"], cfg["ffprobe"] = ff, fp
    log(f"ffmpeg: {ff}")


def probe_encoder(cfg: dict) -> None:
    os_name = common.system_info()["os"]
    cands = ["h264_videotoolbox"] if os_name == "macos" else ["h264_nvenc", "h264_qsv", "h264_amf"]
    for enc in cands + ["libx264"]:
        args = common.encoder_args({"encoder": enc})
        r = subprocess.run([cfg["ffmpeg"], "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                            "color=c=black:s=640x360:r=30:d=0.5", *args, "-f", "null", "-"],
                           capture_output=True)
        if r.returncode == 0:
            cfg["encoder"] = enc
            log(f"video encoder: {enc}")
            return
    cfg["encoder"] = "libx264"


# ---------------------------------------------------------------- python deps
def ensure_python_deps(uv: list[str], whisper: bool, cfg: dict) -> None:
    info = common.system_info()
    log("installing Python packages: numpy, opencv-python-headless, yt-dlp")
    if not pip_install(uv, ["numpy", "opencv-python-headless", "yt-dlp[default]"]):
        sys.exit("Failed to install base Python packages.")
    cfg["transcriber"] = "youtube"
    if not whisper:
        log("skipping Whisper (--no-whisper): transcripts will come from YouTube subtitles")
        return
    if info["os"] == "macos" and info["arch"] == "arm64":
        log("Apple Silicon: installing mlx-whisper")
        if pip_install(uv, ["mlx-whisper"]) and venv_check("import mlx_whisper")[0]:
            cfg["transcriber"] = "mlx"
            return
    log("installing faster-whisper")
    if pip_install(uv, ["faster-whisper"]) and venv_check("import faster_whisper")[0]:
        cfg["transcriber"] = "faster-whisper"
    else:
        log("faster-whisper failed to install; falling back to YouTube subtitles")


def ensure_face_model(cfg: dict) -> None:
    models = common.state_dir() / "models"
    models.mkdir(exist_ok=True)
    dst = models / "face_detection_yunet_2023mar.onnx"
    if not dst.exists() or dst.stat().st_size < 100_000:
        log("downloading YuNet face detector (~230 KB)")
        try:
            urllib.request.urlretrieve(YUNET_URL, dst)
        except Exception as e:  # noqa: BLE001
            log(f"YuNet download failed ({e}); will use OpenCV Haar cascade instead")
    ok = False
    if dst.exists():
        ok, _ = venv_check(f"import cv2;cv2.FaceDetectorYN.create({str(dst)!r},'',(320,320))")
    cfg["face_backend"] = "yunet" if ok else "haar"
    cfg["yunet_model"] = str(dst) if ok else None
    log(f"face tracking: {cfg['face_backend']}")


# ---------------------------------------------------------------- remotion
def node_version() -> int:
    node = shutil.which("node")
    if not node:
        return 0
    r = subprocess.run([node, "--version"], capture_output=True, text=True)
    try:
        return int(r.stdout.strip().lstrip("v").split(".")[0])
    except ValueError:
        return 0


def sync_template(dst: Path) -> None:
    src = common.TEMPLATE_DIR
    for p in src.rglob("*"):
        if "node_modules" in p.parts:
            continue
        rel = p.relative_to(src)
        t = dst / rel
        if p.is_dir():
            t.mkdir(parents=True, exist_ok=True)
        else:
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, t)


def ensure_remotion(use_system: bool, cfg: dict) -> None:
    cfg["remotion"] = False
    nv = node_version()
    if nv < 18:
        log("Node.js 18+ not found: Remotion disabled, renders will use ffmpeg captions. "
            "Install Node (https://nodejs.org) and rerun setup to enable it.")
        return
    npm, npx = shutil.which("npm"), shutil.which("npx")
    info = common.system_info()
    if info["os"] == "linux":
        if Path("/etc/alpine-release").exists():
            log("Alpine Linux is not supported by Remotion: using ffmpeg captions")
            return
        if use_system and shutil.which("apt-get"):
            log("installing Chrome Headless Shell libraries for Remotion")
            sudo = [] if os.geteuid() == 0 else ["sudo"]
            sh([*sudo, "apt-get", "install", "-y", *LINUX_CHROME_LIBS_APT], check=False)
    ws = common.state_dir() / "remotion"
    ws.mkdir(exist_ok=True)
    sync_template(ws)
    log(f"installing Remotion into {ws} (first time takes a few minutes)")
    if sh([npm, "install", "--no-audit", "--no-fund", "--loglevel", "error"], cwd=ws,
          check=False).returncode != 0:
        log("npm install failed: Remotion disabled, renders will use ffmpeg captions")
        return
    if sh([npx, "remotion", "browser", "ensure"], cwd=ws, check=False).returncode != 0:
        log("Chrome Headless Shell download failed: Remotion disabled")
        if info["os"] == "linux":
            log("On Debian/Ubuntu, rerun with --system to install the needed libraries.")
        return
    cfg["remotion"] = True
    cfg["remotion_dir"] = str(ws)
    log("Remotion ready")


# ---------------------------------------------------------------- doctor
def doctor(verbose: bool = True) -> dict:
    cfg = common.load_config()
    info = common.system_info()
    rows = [
        ("system", f"{info['os']} {info['arch']} (bootstrap Python {info['python']})", True),
        ("state dir", str(common.state_dir()), True),
        ("venv", str(common.venv_python()), common.venv_python().exists()),
        ("ffmpeg", cfg.get("ffmpeg") or shutil.which("ffmpeg") or "missing",
         bool(cfg.get("ffmpeg") or shutil.which("ffmpeg"))),
        ("encoder", cfg.get("encoder", "?"), "encoder" in cfg),
        ("transcriber", cfg.get("transcriber", "?"), cfg.get("transcriber") not in (None,)),
        ("face tracking", cfg.get("face_backend", "?"), "face_backend" in cfg),
        ("node", f"v{node_version()}" if node_version() else "missing", node_version() >= 18),
        ("remotion", cfg.get("remotion_dir", "disabled (ffmpeg captions)"), bool(cfg.get("remotion"))),
    ]
    if verbose:
        print("\nisnanlab-clipping-factory doctor")
        for k, v, ok in rows:
            print(f"  {'OK ' if ok else '-- '} {k:<14} {v}")
        print()
    return cfg


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py setup")
    ap.add_argument("--no-whisper", action="store_true", help="skip local Whisper (use YouTube subtitles)")
    ap.add_argument("--no-remotion", action="store_true", help="skip Remotion (ffmpeg captions only)")
    ap.add_argument("--system", action="store_true",
                    help="allow system package managers (winget/brew/apt) for ffmpeg and Linux libs")
    a = ap.parse_args(argv)

    cfg = common.load_config()
    uv = ensure_uv()
    ensure_venv(uv)
    ensure_ffmpeg(uv, a.system, cfg)
    probe_encoder(cfg)
    common.save_config(cfg)
    ensure_python_deps(uv, not a.no_whisper, cfg)
    common.save_config(cfg)
    ensure_face_model(cfg)
    common.save_config(cfg)
    if a.no_remotion:
        cfg["remotion"] = False
    else:
        ensure_remotion(a.system, cfg)
    common.save_config(cfg)
    doctor()
