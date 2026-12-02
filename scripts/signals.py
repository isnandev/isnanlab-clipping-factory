"""Find candidate moments in long videos from engagement signals, so you only read
the transcript around the peaks instead of hours of text.

Signals (each optional, combined as z-scores):
  chat      live chat messages per window (chat.live_chat.json, from ingest --chat)
  laughs    chat laugh/hype tokens per window (wkwk, lol, 😂, ...)
  heatmap   YouTube "most replayed" (saved in job.json by ingest when available)
  loudness  audio energy (screams, music stings, crowd noise)
  hype      hype words in the transcript

Writes signals.json (per-window scores) and signals.txt (top peaks with transcript excerpts).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import wave
from pathlib import Path

import common

BIN = 5  # seconds
LAUGH = re.compile(r"(wk){2,}|(kw){2,}|w{3,}k|ha(ha)+|he(he)+|lol|lmao|xd|😂|🤣|ngakak|anjir|anjay|kocak|gokil",
                   re.I)
HYPE = re.compile(r"\b(anjir|anjay|anjing|astaga|ya ampun|gila|woi+|wah+|buset|mampus|gokil|kocak|haha+|"
                  r"wkwk\w*|omg|oh my god|what|no way|holy|wow|insane|crazy|let'?s go)\b", re.I)


def zscore(xs: list[float]) -> list[float]:
    if not xs:
        return xs
    m = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs)) or 1.0
    return [(x - m) / sd for x in xs]


def smooth(xs: list[float], k: int) -> list[float]:
    out = []
    for i in range(len(xs)):
        w = xs[max(0, i - k):i + k + 1]
        out.append(sum(w) / len(w))
    return out


def chat_bins(path: Path, n: int) -> tuple[list[float], list[float]]:
    msgs, laughs = [0.0] * n, [0.0] * n
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            r = d.get("replayChatItemAction", {})
            t = int(r.get("videoOffsetTimeMsec", -1))
            if t < 0:
                continue
            b = min(n - 1, t // 1000 // BIN)
            for act in r.get("actions", []):
                item = act.get("addChatItemAction", {}).get("item", {})
                rend = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
                if not rend:
                    continue
                msgs[b] += 1
                text = "".join(run.get("text") or run.get("emoji", {}).get("shortcuts", [""])[0]
                               for run in rend.get("message", {}).get("runs", []))
                if LAUGH.search(text):
                    laughs[b] += 1
    return msgs, laughs


def loudness_bins(path: Path, n: int) -> list[float]:
    import numpy as np

    out = [0.0] * n
    with wave.open(str(path), "rb") as f:
        sr = f.getframerate()
        for b in range(n):
            buf = f.readframes(sr * BIN)
            if not buf:
                break
            a = np.frombuffer(buf, np.int16).astype(np.float32) / 32768.0
            # 1 s RMS peak inside the bin: catches short screams better than the bin mean
            secs = [a[i:i + sr] for i in range(0, len(a), sr) if len(a[i:i + sr])]
            out[b] = max(20 * math.log10(float(np.sqrt(np.mean(s ** 2))) + 1e-6) for s in secs)
    return out


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="cf.py signals")
    ap.add_argument("job")
    ap.add_argument("--top", type=int, default=25, help="how many peaks to list")
    ap.add_argument("--gap", type=float, default=90, help="min seconds between peaks")
    ap.add_argument("--before", type=float, default=60, help="excerpt seconds before a peak")
    ap.add_argument("--after", type=float, default=40, help="excerpt seconds after a peak")
    a = ap.parse_args(argv)

    job = Path(a.job).expanduser().resolve()
    meta = json.loads((job / "job.json").read_text(encoding="utf-8"))
    n = int(meta["duration"] // BIN) + 1
    words = json.loads((job / "transcript.json").read_text(encoding="utf-8"))["words"] \
        if (job / "transcript.json").exists() else []

    sig: dict[str, list[float]] = {}
    weights = {"chat": 0.35, "laughs": 0.2, "heatmap": 0.3, "loudness": 0.2, "hype": 0.1}
    chat = next(job.glob("*.live_chat.json"), None)
    if chat:
        sig["chat"], sig["laughs"] = chat_bins(chat, n)
    if meta.get("heatmap"):
        hm = [0.0] * n
        for h in meta["heatmap"]:
            for b in range(int(h["start_time"] // BIN), min(n, int(h["end_time"] // BIN) + 1)):
                hm[b] = max(hm[b], h["value"])
        sig["heatmap"] = hm
    if (job / "audio.wav").exists():
        sig["loudness"] = loudness_bins(job / "audio.wav", n)
    if words:
        hype = [0.0] * n
        for w in words:
            if HYPE.search(w["w"]):
                hype[min(n - 1, int(w["s"] // BIN))] += 1
        sig["hype"] = [min(h, 3.0) for h in hype]  # one word repeated 8x shouldn't dominate
    if not sig:
        raise SystemExit("[signals] nothing to score: run ingest (with --chat) and transcribe first")

    # Chat lags the moment by ~5-15 s, so shift chat-based signals earlier.
    for k in ("chat", "laughs"):
        if k in sig:
            sig[k] = sig[k][2:] + [0.0, 0.0]
    z = {k: zscore(smooth(v, 2)) for k, v in sig.items()}
    wsum = sum(weights[k] for k in z)
    score = [sum(weights[k] * z[k][i] for k in z) / wsum for i in range(n)]

    order = sorted(range(n), key=lambda i: -score[i])
    peaks: list[int] = []
    for i in order:
        if all(abs(i - p) * BIN >= a.gap for p in peaks):
            peaks.append(i)
        if len(peaks) >= a.top:
            break

    (job / "signals.json").write_text(json.dumps(
        {"bin_sec": BIN, "signals": list(sig), "score": [round(s, 3) for s in score]}), encoding="utf-8")

    lines = [f"# Peaks for {meta.get('title') or job.name}",
             f"# signals used: {', '.join(sig)}  (score = weighted z-score; >1.5 is strong)", ""]
    for rank, p in enumerate(peaks, 1):
        t = p * BIN
        parts = "  ".join(f"{k}={z[k][p]:+.1f}" for k in z)
        lines.append(f"## #{rank}  peak {common.fmt_ts(t)}  score {score[p]:+.2f}   {parts}")
        s0, s1 = t - a.before, t + a.after
        cur, cur_t = [], None
        for w in words:
            if s0 <= w["s"] <= s1:
                if cur_t is None or w["s"] - cur_t >= 10:
                    if cur:
                        lines.append("   " + "".join(cur).strip())
                    cur, cur_t = [f"[{common.fmt_ts(w['s'])}] "], w["s"]
                cur.append(w["w"])
        if cur:
            lines.append("   " + "".join(cur).strip())
        lines.append("")
    (job / "signals.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"[signals] {len(peaks)} peaks from {', '.join(sig)}")
    print(f"  read: {job / 'signals.txt'}")
