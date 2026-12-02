"""Word-level transcript for a job.

Writes:
  transcript.json  {"engine", "language", "words": [{"w": " word", "s": sec, "e": sec}, ...]}
  transcript.txt   readable lines "[mm:ss.s-mm:ss.s] text" for choosing clips

Engines (auto picks the first that works):
  mlx             mlx-whisper on Apple Silicon
  faster-whisper  CPU or NVIDIA GPU, Windows/Linux/macOS
  youtube         YouTube captions downloaded at ingest (no Whisper needed)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import common

MLX_REPOS = {"tiny": "mlx-community/whisper-tiny-mlx", "base": "mlx-community/whisper-base-mlx",
             "small": "mlx-community/whisper-small-mlx", "medium": "mlx-community/whisper-medium-mlx",
             "large-v3": "mlx-community/whisper-large-v3-mlx",
             "large-v3-turbo": "mlx-community/whisper-large-v3-turbo", "turbo": "mlx-community/whisper-large-v3-turbo"}


def load_wav(path: Path):
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as f:
        if f.getframerate() != 16000 or f.getnchannels() != 1 or f.getsampwidth() != 2:
            sys.exit("[transcribe] audio.wav must be 16 kHz mono 16-bit; rerun ingest.")
        data = f.readframes(f.getnframes())
    return np.frombuffer(data, np.int16).astype(np.float32) / 32768.0


def run_faster_whisper(audio: Path, model: str, lang: str | None) -> tuple[list, str]:
    from faster_whisper import WhisperModel
    import ctranslate2

    cuda = ctranslate2.get_cuda_device_count() > 0
    device, ctype = ("cuda", "float16") if cuda else ("cpu", "int8")
    print(f"[transcribe] faster-whisper {model} on {device} ({ctype}); first run downloads the model")
    m = WhisperModel(model, device=device, compute_type=ctype)
    # Pass samples, not a path: faster-whisper's PyAV decoder breaks with some PyAV releases,
    # and ingest already wrote 16 kHz mono PCM.
    segments, info = m.transcribe(load_wav(audio), language=lang, word_timestamps=True, vad_filter=True,
                                  beam_size=5)
    words, t0 = [], time.time()
    for seg in segments:
        for w in seg.words or []:
            words.append({"w": w.word, "s": round(w.start, 3), "e": round(w.end, 3)})
        print(f"  {common.fmt_ts(seg.end)} / {common.fmt_ts(info.duration)}"
              f"  ({time.time() - t0:.0f}s)", end="\r", flush=True)
    print()
    return words, info.language


def run_mlx(audio: Path, model: str, lang: str | None) -> tuple[list, str]:
    import mlx_whisper

    repo = MLX_REPOS.get(model, model)
    print(f"[transcribe] mlx-whisper {repo}")
    res = mlx_whisper.transcribe(str(audio), path_or_hf_repo=repo, word_timestamps=True, language=lang)
    words = [{"w": w["word"], "s": round(w["start"], 3), "e": round(w["end"], 3)}
             for seg in res["segments"] for w in seg.get("words", [])]
    return words, res.get("language", lang or "")


def run_youtube(job: Path) -> tuple[list, str]:
    files = sorted(job.glob("subs.*.json3"), key=lambda p: ("orig" not in p.name, p.name))
    if not files:
        sys.exit("[transcribe] no YouTube captions in this job. Install Whisper (cf.py setup) "
                 "or ingest with --lang <code>.")
    f = files[0]
    lang = f.name.split(".")[1].replace("-orig", "")
    data = json.loads(f.read_text(encoding="utf-8"))
    words = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs or ev.get("aAppend"):
            continue
        start, dur = ev.get("tStartMs", 0), ev.get("dDurationMs", 0)
        parts = [(start + s.get("tOffsetMs", 0), s.get("utf8", "")) for s in segs]
        parts = [(t, txt) for t, txt in parts if txt.strip()]
        if not parts:
            continue
        if len(parts) == 1 and len(parts[0][1].split()) > 1:  # manual captions: whole line
            toks = parts[0][1].split()
            step = dur / len(toks)
            parts = [(start + i * step, " " + t) for i, t in enumerate(toks)]
        for i, (t, txt) in enumerate(parts):
            end = parts[i + 1][0] if i + 1 < len(parts) else start + dur
            txt = txt.replace("\n", " ")
            words.append({"w": txt if txt.startswith(" ") else " " + txt,
                          "s": round(t / 1000, 3), "e": round(max(end, t + 80) / 1000, 3)})
    words.sort(key=lambda w: w["s"])
    for i in range(len(words) - 1):  # no overlaps
        words[i]["e"] = min(words[i]["e"], max(words[i + 1]["s"], words[i]["s"] + 0.05))
    print(f"[transcribe] using YouTube captions {f.name}")
    return words, lang


def to_lines(words: list, max_words: int = 22, gap: float = 0.8) -> list[str]:
    lines, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end_sent = re.search(r"[.!?…]$", w["w"].strip()) is not None
        if nxt is None or end_sent or len(cur) >= max_words or nxt["s"] - w["e"] > gap:
            text = "".join(x["w"] for x in cur).strip()
            lines.append(f"[{common.fmt_ts(cur[0]['s'])}-{common.fmt_ts(cur[-1]['e'])}] {text}")
            cur = []
    return lines


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py transcribe")
    ap.add_argument("job", help="job folder from ingest")
    ap.add_argument("--engine", default="auto", choices=["auto", "faster-whisper", "mlx", "youtube"])
    ap.add_argument("--model", default="small",
                    help="Whisper size: tiny, base, small (default), medium, large-v3, large-v3-turbo")
    ap.add_argument("--lang", help="language code, e.g. id or en (default: auto-detect)")
    a = ap.parse_args(argv)

    job = Path(a.job).expanduser().resolve()
    cfg = common.load_config()
    meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
    lang = a.lang or None
    audio = job / "audio.wav"

    engine = a.engine
    if engine == "auto":
        engine = cfg.get("transcriber", "youtube")
        if engine != "youtube" and not audio.exists():
            engine = "youtube"
    if engine == "faster-whisper":
        words, lang = run_faster_whisper(audio, a.model, lang)
    elif engine == "mlx":
        words, lang = run_mlx(audio, a.model, lang)
    else:
        words, lang = run_youtube(job)

    if not words:
        sys.exit("[transcribe] no speech found.")
    (job / "transcript.json").write_text(json.dumps(
        {"engine": engine, "language": lang, "words": words}, ensure_ascii=False), encoding="utf-8")
    lines = to_lines(words)
    (job / "transcript.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta["language"] = lang
    (job / "job.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[transcribe] {len(words)} words, {len(lines)} lines, language={lang}")
    print(f"  read: {job / 'transcript.txt'}")
