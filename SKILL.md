---
name: isnanlab-clipping-factory
description: Turn long videos (YouTube links, podcasts, streams, webinars, local files) into vertical 9:16 short clips with face-tracked framing and word-by-word animated captions, ready for TikTok, Reels and YouTube Shorts. Pipeline is yt-dlp download, Whisper transcript (optional), the agent picks the viral moments, ffmpeg cut and reframe, Remotion or ffmpeg captions. Works on Windows, macOS and Linux. Use this skill whenever the user wants to clip, cut, repurpose or "shorts-ify" a video, find the best or viral moments in a video, make shorts, reels or TikToks from a long video or podcast, add TikTok-style captions to a clip, or set up ffmpeg, Remotion or Whisper for clipping, even if they don't say "clipping factory". Triggers on "bikin klip", "potong video", "jadikan shorts", "clipper", "clip this video", "OpusClip-style".
---

# isnanlab clipping factory

Long video in, ready-to-post vertical shorts out. Scripts do the deterministic work
(download, transcribe, cut, reframe, render); you do the editorial work: picking the
moments, writing hooks and titles, and checking results.

All commands go through one entrypoint. `SKILL` below means this skill's folder.

```
python SKILL/scripts/cf.py <command> ...
```

Use `python3` where `python` is not Python 3. `setup` and `doctor` run on any Python 3.8+;
every other command re-runs itself inside a private Python 3.12 venv, so the user's own
Python version doesn't matter.

## 0. Setup (once per machine)

Run `python SKILL/scripts/cf.py doctor` first. If the venv is missing or a part you need is
missing, run setup:

```
python SKILL/scripts/cf.py setup               # everything, no admin rights needed
python SKILL/scripts/cf.py setup --no-whisper  # skip local Whisper, use YouTube captions
python SKILL/scripts/cf.py setup --no-remotion # skip Node/Remotion, ffmpeg captions only
python SKILL/scripts/cf.py setup --system      # also allow winget / brew / apt for ffmpeg and Linux Chrome libs
```

Setup installs uv, a Python 3.12 venv, yt-dlp, OpenCV, faster-whisper (mlx-whisper on
Apple Silicon), the YuNet face model, ffmpeg if missing (a static build inside the venv),
probes the fastest working H.264 encoder (NVENC, QSV, AMF, VideoToolbox, else libx264),
and installs Remotion plus Chrome Headless Shell if Node 18+ exists. Every part has a
fallback, so a failed part degrades output instead of blocking it. Details and
troubleshooting per OS: `references/platforms.md`.

`--system` can prompt for a password (sudo) and changes the system, so ask the user before
using it. State lives in `~/.isnanlab-clipping-factory` (override with
`CLIPPING_FACTORY_HOME`); the first Whisper run downloads its model (small is about 500 MB).

## 1. Ingest

```
python SKILL/scripts/cf.py ingest "<url or file>" --out clips [--lang id] [--chat] [--section 10:00-40:00]
```

Add `--chat` for livestream recordings: it downloads the live chat replay, the best signal
for where the hype moments are (several minutes for multi-hour streams).

Creates `clips/<slug>/` with `source.mp4`, `audio.wav`, YouTube captions when available
and `job.json`. Pass `--lang` when you know the spoken language; it picks the right
caption track and helps Whisper. Use `--section` for very long streams when the user only
wants part of it. Only download videos the user has the right to reuse (their own
channel, licensed or permitted content); mention this if it is unclear.

## 2. Transcribe

```
python SKILL/scripts/cf.py transcribe clips/<slug> [--model small] [--lang id] [--engine auto]
```

`auto` uses the engine setup chose; falls back to YouTube captions when Whisper isn't
installed. Model guide: `small` is the default balance; `large-v3-turbo` is the most
accurate for Indonesian or noisy audio but slow on CPU; `base` is for quick drafts. Long
CPU runs take roughly 0.3 to 1x the video length with `small`, so run it in the background
for videos over about 20 minutes.

Output: `transcript.json` (word timings) and `transcript.txt` (lines like
`[03:12.4-03:18.9] text`).

## 3. Pick the moments (your job)

For videos under about 45 minutes, read `transcript.txt` (in overlapping chunks of about
600 lines if it is long) and keep a running shortlist.

For longer videos and streams, reading hours of transcript wastes context and misses the
moments the audience actually reacted to. Run signals first and read its output instead:

```
python SKILL/scripts/cf.py signals clips/<slug> [--top 25]
```

`signals.txt` lists peaks ranked by a combined score of live chat activity, chat laughs,
YouTube "most replayed" heatmap, audio loudness and hype words, each with the transcript
from about 60 s before to 40 s after the peak. Peaks are where something happened; the
clip usually starts at the setup a few lines before the peak, not at the peak itself. Open
`transcript.txt` around a peak only when you need more context.

Then write `clips/<slug>/clips.json`:

```json
{
  "clips": [
    {"id": 1, "start": "03:12.4", "end": "04:01.0",
     "title": "Why most startups die in year two",
     "hook": "Nobody tells you this about year two",
     "score": 88, "reason": "Contrarian claim, concrete story, clean payoff",
     "layout": "auto"}
  ]
}
```

What makes a good clip, and why it matters: viewers decide in the first 1 to 3 seconds, so
the clip must open on the strongest line, not on the setup before it.

- Starts on a hook: a bold claim, a question, a surprising number, conflict or an emotional
  beat. Trim warm-up ("so, um, yeah") off the front.
- Stands alone: someone with no context understands it. Avoid clips that depend on
  "as I said earlier".
- Has a payoff: an answer, punchline, lesson or twist before the end. End right after it.
- Length: 20 to 60 s is the sweet spot; up to 90 s only when the story needs it.
- No overlapping clips. Spread picks across the video. Default to 5 to 8 clips unless the
  user asks otherwise; rank by `score` (0 to 100, your honest estimate of shareability).
- `hook` is the on-screen title card for the first 3.5 s: 3 to 9 words, in the video's
  language, curiosity without lying about the content.
- `layout`: `auto` (detect: split if there is a fixed facecam, crop if a face is
  present, otherwise fit), `split` (gaming and stream recordings: facecam on top,
  gameplay below), `crop` (talking heads, podcasts) or `fit` (screen recordings, slides,
  wide group shots; whole frame on a blurred background). If facecam detection misses, add
  `"facecam": [x, y, w, h]` (the face box in source pixels) to the clip.
- For gaming streams, good clips are reactions (screams, jump scares, fails, funny
  deaths, rage, wins) where both the game event and the streamer's reaction are visible.
  Spoken words often lag the game event; start a few seconds before it.

Show the user the shortlist (time range, hook, score, one-line reason) before cutting when
they are around to choose; if they asked for the whole thing end to end, go ahead.

## 4. Cut and reframe

```
python SKILL/scripts/cf.py cut clips/<slug> [--only 1,3] [--layout crop|fit|split]
```

Snaps each clip to word boundaries, tracks faces at 4 fps (YuNet, else Haar), finds a
fixed facecam for split layout, otherwise holds a steady virtual camera that only moves
when the speaker leaves a dead zone, and
writes `clips/NN-title/vertical.mp4` (1080x1920, 30 fps) plus `captions.json`.

## 5. Render captions

```
python SKILL/scripts/cf.py render clips/<slug> [--engine auto|remotion|ffmpeg] [--accent "#FFD400"] [--upper] [--no-title] [--only 1,3]
```

Remotion gives animated TikTok-style captions with the active word highlighted, a hook
title card and a progress bar. If Remotion is not set up or fails, it falls back to
burned-in ffmpeg captions with the same highlight logic. Finals land in
`clips/<slug>/final/`.

To restyle the Remotion look (font, colours, positions, animations), edit
`~/.isnanlab-clipping-factory/remotion/src/Clip.tsx` for a one-off, or
`SKILL/remotion-template/src/Clip.tsx` and rerun setup to make it the default. Preview
with `npx remotion studio src/index.ts` inside that folder.

## 6. Check before handing over

- Extract one frame per clip and look at it, to confirm the face is in frame and captions
  are readable:
  `ffmpeg -v error -ss 5 -i final.mp4 -frames:v 1 check.jpg`
- Confirm captions match the speech near the start and end of one clip.
- Report to the user: each final file path, its duration, hook and score, plus anything
  that fell back (no Whisper, no Remotion, center crop because no face was found).

## Fixing common problems

- Clip starts or ends mid-sentence: adjust `start`/`end` in `clips.json`, rerun `cut --only N` then `render --only N`.
- Wrong person framed in a two-person podcast: use `--layout fit`, or split the clip at the speaker change.
- yt-dlp fails on YouTube: update it (`python SKILL/scripts/cf.py setup` reinstalls the latest), and make sure Node or deno is installed (YouTube needs a JS runtime).
- Bad Indonesian transcription: rerun transcribe with `--lang id --model large-v3-turbo`.
- A clip says "Remotion unavailable or failed, using ffmpeg captions" with a Remotion "No frame found at position" error: a known intermittent Remotion issue on some clips. The ffmpeg result is fine to ship; tell the user that clip has the simpler caption style.
- Captions out of sync after editing times: always rerun `cut` before `render`; `captions.json` is rebuilt by `cut`.
