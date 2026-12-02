# isnanlab-clipping-factory

An agent skill for any AI coding agent that reads `SKILL.md` (Codex, Cursor, Gemini CLI,
OpenCode, GitHub Copilot, Claude Code and others) that turns long videos
(YouTube links, livestream recordings, podcasts, local files) into vertical 9:16 shorts with
face-tracked framing and word-by-word animated captions.

```
long video -> yt-dlp -> Whisper / YouTube captions -> engagement signals -> agent picks moments
           -> ffmpeg cut + reframe (crop / split facecam / fit) -> Remotion or ffmpeg captions -> shorts
```

Works on **Windows, macOS and Linux** (and Docker). No admin rights needed.

## Install

```bash
npx skills add isnandev/isnanlab-clipping-factory
```

Install globally for a specific agent (`-a` takes the agent name, for example `codex`,
`cursor`, `gemini-cli`, `opencode`, `github-copilot`, `claude-code`):

```bash
npx skills add isnandev/isnanlab-clipping-factory -g -a codex
```

Agent without skill support? Clone the repo and point your agent at `SKILL.md`:

```bash
git clone https://github.com/isnandev/isnanlab-clipping-factory
```

No agent at all? Every step except choosing the moments runs from the terminal (see the
commands below); write `clips.json` by hand after reading `transcript.txt` or `signals.txt`.

Then ask your agent something like *"clip this stream into shorts: <youtube url>"*. On first
use the skill runs its own setup:

```bash
python scripts/cf.py setup      # uv + Python 3.12 venv, yt-dlp, faster-whisper, OpenCV, ffmpeg, Remotion
python scripts/cf.py doctor     # shows what is installed and which fallbacks are active
```

Requirements: Python 3.8+ to bootstrap. Node 18+ is optional (enables Remotion captions;
without it captions are burned in with ffmpeg).

## Pipeline commands

| Command | What it does |
|---|---|
| `cf.py ingest <url or file> --lang id --chat` | Download (yt-dlp) or import, extract audio, fetch captions and live chat replay |
| `cf.py transcribe <job>` | Word-level transcript: faster-whisper, mlx-whisper (Apple Silicon) or YouTube captions |
| `cf.py signals <job>` | For long videos: rank peaks by chat activity, chat laughs, heatmap, loudness, hype words |
| *(agent)* | Reads the peaks/transcript and writes `clips.json` with times, hooks and scores |
| `cf.py cut <job>` | Cut on word boundaries and reframe to 1080x1920: `crop` (face tracking), `split` (facecam top, gameplay bottom), `fit` (blurred background) |
| `cf.py render <job>` | Animated captions, hook title card and progress bar with Remotion, or ffmpeg fallback |

Everything installs into `~/.isnanlab-clipping-factory` (set `CLIPPING_FACTORY_HOME` to move it).

## Fallbacks

| Part | First choice | Fallback |
|---|---|---|
| ffmpeg | system ffmpeg | static ffmpeg inside the venv |
| Transcript | faster-whisper / mlx-whisper | YouTube captions |
| Framing | YuNet face tracking | Haar cascade, then center/fit |
| Captions | Remotion | ffmpeg + libass |
| Encoder | NVENC / QSV / AMF / VideoToolbox | libx264 |

## Docker

```bash
docker build -t clipping-factory .
docker run --rm -v "$PWD:/work" clipping-factory ingest "<url>" --out /work/clips
```

## Content rights

Only clip videos you own or have permission to reuse. Many creators allow clippers under
their own rules; check them before posting.

## License

MIT
