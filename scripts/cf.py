#!/usr/bin/env python3
"""isnanlab-clipping-factory: one entrypoint for the whole pipeline.

    python cf.py setup [--no-whisper] [--no-remotion] [--system]
    python cf.py doctor
    python cf.py ingest <url-or-file> [--out DIR] [--lang id] [--chat]
    python cf.py transcribe <job> [--engine auto|faster-whisper|mlx|youtube] [--model small] [--lang id]
    python cf.py signals <job> [--top 25]        (long videos: find peaks to read)
    python cf.py cut <job> [--layout auto|crop|fit] [--only 1,3]
    python cf.py render <job> [--engine auto|remotion|ffmpeg] [--only 1,3]

`setup` and `doctor` run on any Python 3.8+. Every other command re-runs itself
inside the private venv that setup created (Python 3.12 managed by uv).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

BOOTSTRAP = {"setup", "doctor"}


def in_venv() -> bool:
    try:
        return Path(sys.executable).resolve() == common.venv_python().resolve()
    except OSError:
        return False


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]

    if cmd not in BOOTSTRAP and not in_venv():
        vp = common.venv_python()
        if not vp.exists():
            sys.exit("[clipping-factory] Not set up yet. Run: python cf.py setup")
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        sys.exit(subprocess.call([str(vp), str(Path(__file__).resolve()), cmd, *args], env=env))

    if cmd == "setup":
        import setup_env
        setup_env.main(args)
    elif cmd == "doctor":
        import setup_env
        setup_env.doctor(verbose=True)
    elif cmd == "ingest":
        import ingest
        ingest.main(args)
    elif cmd == "transcribe":
        import transcribe
        transcribe.main(args)
    elif cmd == "signals":
        import signals
        signals.main(args)
    elif cmd == "cut":
        import cut
        cut.main(args)
    elif cmd == "render":
        import render
        render.main(args)
    else:
        sys.exit(f"Unknown command: {cmd}\n{__doc__}")


if __name__ == "__main__":
    main()
