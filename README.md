# ffmpeg-plan-cli

Declarative FFmpeg encoding-ladder and filtergraph planner and validator.

`ffmpeg-plan` compiles compact JSON or TOML media profiles (HLS adaptive bitrate ladders, progressive web MP4/WebM, lossless clip trims, EBU R128 loudness normalization, thumbnail contact sheets, and GIF/WebP previews) into verified, shell-escaped `ffmpeg` command pipelines. It catches broken codec/container pairings, odd YUV 4:2:0 dimensions, misaligned HLS GOP intervals, and unreasonable bitrates before you spend compute time encoding, and supports `--explain` for a flag-by-flag breakdown of every emitted argument.

Pure Python 3.10+ standard library only. Zero third-party runtime dependencies.

## Architecture

```
JSON / TOML Profile (file, stdin, or built-in preset)
        |
        v
+------------------+     +------------------------------------------+
|  loader.py       | --> |  validator.py                            |
|  JSON / TOML     |     |  - Codec/container compatibility matrix  |
|  schema parser   |     |  - Even-dimension 4:2:0 checks (-2)      |
+------------------+     |  - HLS GOP / segment_duration alignment  |
                         |  - BPPF bitrate, VBV, and CRF bounds     |
                         +------------------------------------------+
                                              |
                                              v
                         +------------------------------------------+
                         |  planner.py + explainer.py               |
                         |  - Filtergraph synthesis (split/scale/   |
                         |    loudnorm/tile/palettegen)             |
                         |  - POSIX / PowerShell safe quoting       |
                         |  - Flag-by-flag explanation table        |
                         +------------------------------------------+
                                              |
                                              v
                         Verified FFmpeg command(s) / JSON / Script
```

## Installation

```bash
pip install git+https://github.com/amanhammadK/ffmpeg-plan-cli.git
```

For local development:

```bash
git clone https://github.com/amanhammadK/ffmpeg-plan-cli.git
cd ffmpeg-plan-cli
pip install -e .
```

## Quick Start

List built-in starter presets and scaffold a TOML profile:

```bash
ffmpeg-plan presets
ffmpeg-plan init hls-ladder --format toml --out hls.toml
```

### Example 1: Plan a Web MP4 with `--explain`

```bash
ffmpeg-plan plan --preset web-mp4 --multiline --explain
```

Sample output:

```text
Profile: web-mp4-720p (mode: web_mp4, shell: posix)
Validation: PASS (0 error(s), 0 warning(s))

Step 1: Encode web MP4 output
Filtergraph: scale=-2:720:flags=lanczos
ffmpeg \
  -hide_banner \
  -loglevel warning \
  -y \
  -i raw_capture.mov \
  -vf scale=-2:720:flags=lanczos \
  -c:v libx264 \
  -preset medium \
  -profile:v high \
  -pix_fmt yuv420p \
  -crf 21 \
  -maxrate 3500k \
  -bufsize 7000k \
  -c:a aac \
  -b:a 128k \
  -ar 48000 \
  -ac 2 \
  -movflags +faststart \
  release/video_720p.mp4

Flag breakdown:
  FLAG                            CATEGORY      MEANING
  ------------------------------  ------------  ----------------------------------------
  ffmpeg                          binary        Invoke the FFmpeg media transcoding CLI.
  -vf scale=-2:720:flags=lanczos  filter        Video filter chain: scale height to 720px with aspect-preserving even width (-2).
  -c:v libx264                    codec         Select encoder 'libx264' for video stream.
  -pix_fmt yuv420p                video         Convert output frames to pixel format 'yuv420p' (4:2:0 for broad playback).
  -crf 21                         rate_control  Set Constant Rate Factor quality target to 21 (lower = higher quality).
  -movflags +faststart            muxer         Apply MP4 muxer flags '+faststart' (moves moov atom to file start for progressive web streaming).
```

### Example 2: Declarative HLS Adaptive Bitrate Ladder (`hls.toml`)

```toml
name = "hls-1080p-ladder"
mode = "hls_ladder"
input = "source.mp4"
output = "dist/hls"

[video]
codec = "libx264"
pixel_format = "yuv420p"
preset = "medium"
profile = "high"

[audio]
codec = "aac"
sample_rate = 48000
channels = 2

[hls]
segment_duration = 6
gop_seconds = 2
fps = 30
playlist_type = "vod"
master_playlist = "master.m3u8"
variant_playlist_pattern = "v%v/index.m3u8"
segment_pattern = "v%v/seg_%03d.ts"

[[hls.renditions]]
name = "1080p"
height = 1080
video_bitrate_kbps = 5000
audio_bitrate_kbps = 192

[[hls.renditions]]
name = "720p"
height = 720
video_bitrate_kbps = 2800
audio_bitrate_kbps = 128

[[hls.renditions]]
name = "480p"
height = 480
video_bitrate_kbps = 1400
audio_bitrate_kbps = 96
```

Validate and export a ready-to-run shell script:

```bash
ffmpeg-plan validate hls.toml --strict
ffmpeg-plan plan hls.toml --format script --multiline > encode_hls.sh
```

### Example 3: Catch Misconfigured Profiles Early

```bash
ffmpeg-plan validate broken.json
```

```text
Profile: broken (mode: hls_ladder)
Validation: FAIL (2 error(s), 1 warning(s))
  [ERROR] INCOMPATIBLE_VIDEO_CODEC (video.codec): Video codec 'libvpx-vp9' is not compatible with container 'hls'.
         Fix: Use one of: h264, hevc, libx264, libx265.
  [ERROR] HLS_GOP_MISALIGNED (hls.gop_seconds): GOP duration (4.0s) does not evenly divide HLS segment_duration (6.0s); segment cuts will drift across variants.
         Fix: Choose a gop_seconds that evenly divides 6s (for example, 2s for 6s segments, or equal to segment_duration).
  [WARNING] NON_MONOTONIC_LADDER (hls.renditions): Higher resolution rendition '1080p' (1080p, 2000 kbps) does not exceed lower rendition '720p' (720p, 3000 kbps).
         Fix: Ensure video bitrates increase strictly with resolution across the ladder.
```

### Example 4: Explain Any Raw FFmpeg Command

```bash
ffmpeg-plan explain -- ffmpeg -ss 00:01:00 -i clip.mp4 -vf scale=-2:720 -c:v libx264 -crf 20 out.mp4
```

## Supported Profile Modes

| Mode | Purpose | Key Checks and Generated Pipeline |
| --- | --- | --- |
| `hls_ladder` | Multi-rendition adaptive HLS encoding | `split` + `scale=-2:H` `filter_complex`, aligned `-g`/`-keyint_min`/`-sc_threshold 0`/`-force_key_frames`, `-var_stream_map`, master playlist, monotonic ladder check |
| `web_mp4` | Progressive web MP4 or WebM output | Codec/container check (`libx264`/`aac` in MP4, `libvpx-vp9`/`libopus` in WebM), even-dimension scaling, `-movflags +faststart`, CRF/VBV bounds |
| `lossless_trim` | Stream-copy clip extraction | Timestamp syntax and ordering, fast input-seeking `-ss`/`-to` before `-i`, `-c copy`, `-avoid_negative_ts make_zero` |
| `loudness_norm` | EBU R128 loudness normalization | Single-pass or 2-pass `loudnorm` (Pass 1 JSON analysis + Pass 2 linear normalization), LUFS/dBTP/LRA range checks |
| `thumbnail_strip` | Contact sheet / sprite image | `fps=1/N,scale=W:-2,tile=CxR`, `-frames:v 1`, JPEG/PNG/WebP quality validation |
| `preview_clip` | Animated GIF or WebP preview | GIF `split` + `palettegen` + `paletteuse` with dither control; WebP `libwebp` quality and compression controls |

## CLI Reference

| Subcommand | Description | Key Flags |
| --- | --- | --- |
| `ffmpeg-plan plan [profile]` | Validate a profile and emit FFmpeg command(s) | `--preset <name>`, `--input`, `--output`, `--shell {posix,powershell}`, `--format {text,command,json,script}`, `--json`, `--multiline`, `--explain`, `--strict` |
| `ffmpeg-plan validate [profile]` | Run validation checks only | `--preset <name>`, `--json`, `--strict`, `--profile-format {json,toml}` |
| `ffmpeg-plan presets` | List or display built-in presets | `--show <name>`, `--format {toml,json}` |
| `ffmpeg-plan init <preset>` | Scaffold a starter JSON or TOML profile | `--format {toml,json}`, `--out <path>` |
| `ffmpeg-plan explain` | Explain raw FFmpeg CLI flags | `--cmd "<command>"`, `--json`, `-- <ffmpeg tokens...>` |

### Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Validation passed and command succeeded |
| `1` | Validation failed (errors found, or warnings under `--strict`) |
| `2` | Invalid CLI usage, missing file, or malformed JSON/TOML profile |

## Development and Testing

```bash
ruff format --check src tests
ruff check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
