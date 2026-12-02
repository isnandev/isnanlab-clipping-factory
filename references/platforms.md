# Platform notes and troubleshooting

## What setup does on each OS

| Part | Windows | macOS | Linux |
|---|---|---|---|
| uv | pip --user, else official PowerShell installer | pip --user, else curl installer | pip --user, else curl installer |
| Python | uv-managed 3.12 venv | same | same |
| ffmpeg | PATH; `--system`: winget Gyan.FFmpeg; else static-ffmpeg in venv | PATH; `--system`: brew; else static-ffmpeg | PATH; `--system`: apt/dnf/pacman; else static-ffmpeg |
| Encoder | nvenc, qsv, amf, else libx264 | videotoolbox, else libx264 | nvenc, qsv, amf, else libx264 |
| Whisper | faster-whisper (CUDA if present, else CPU int8) | Apple Silicon: mlx-whisper; Intel: faster-whisper | faster-whisper |
| Faces | YuNet (OpenCV), else Haar | same | same |
| Remotion | Node 18+, npm install, Chrome Headless Shell | same | same, plus Chrome libs (`--system` installs them on Debian/Ubuntu); Alpine unsupported, ffmpeg captions used |

State folder: `~/.isnanlab-clipping-factory` (`%USERPROFILE%\.isnanlab-clipping-factory` on
Windows). Set `CLIPPING_FACTORY_HOME` to move it, for example to a bigger disk.

## Linux Chrome libraries (Remotion)

Debian/Ubuntu (what `setup --system` runs):

```
sudo apt-get install -y libnss3 libdbus-1-3 libatk1.0-0 libgbm-dev libasound2t64 libxrandr2 \
  libxkbcommon-dev libxfixes3 libxcomposite1 libxdamage1 libatk-bridge2.0-0 libpango-1.0-0 libcairo2 libcups2
```

On Ubuntu 22.04 and older use `libasound2` instead of `libasound2t64`. Fedora: `nss atk
at-spi2-atk libdrm libxkbcommon libXcomposite libXdamage libXrandr mesa-libgbm pango
alsa-lib cups-libs`.

## Docker

`SKILL/Dockerfile` builds a Debian image with ffmpeg, Node, Python, the Chrome libraries
and a completed setup. Mount your working folder at `/work`:

```
docker build -t clipping-factory SKILL
docker run --rm -v "$PWD:/work" clipping-factory ingest "<url>" --out /work/clips
```

## NVIDIA GPU transcription

faster-whisper uses CUDA automatically when `ctranslate2` sees a GPU. It needs CUDA 12 and
cuDNN 9 libraries; on Windows and Linux the simplest route is
`uv pip install --python <venv python> nvidia-cublas-cu12 nvidia-cudnn-cu12` (Linux) or the
NVIDIA installers (Windows). If CUDA fails, it errors at load; rerun on CPU by hiding the
GPU (`CUDA_VISIBLE_DEVICES=""`).

## Common errors

- `ffmpeg not found`: run setup again; check `doctor`.
- `subtitles` filter error in ffmpeg render: the ffmpeg build lacks libass. Use
  `setup --system` to get a full build, or render with Remotion.
- Remotion `Failed to launch the browser process` on Linux: missing Chrome libs, see above.
- Remotion very slow: pass `--concurrency 50%` or fewer clips with `--only`.
- yt-dlp `Sign in to confirm you're not a bot`: the server IP is blocked by YouTube; use
  `--cookies-from-browser` manually with yt-dlp, or download on a home connection.
