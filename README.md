# Video Transcoding Workflow

[![License: Commercial](https://img.shields.io/badge/License-Commercial-red.svg)](LICENSE)
[![Node.js 18+](https://img.shields.io/badge/Node.js-18+-green.svg)](https://nodejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.3+-blue.svg)](https://www.typescriptlang.org/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Compatible-green.svg)](https://modelcontextprotocol.io/)
[![ffmpeg](https://img.shields.io/badge/ffmpeg-Required-orange.svg)](https://ffmpeg.org/)

Enterprise-grade multi-resolution video transcoding with ffmpeg, supporting 360p to 4K output with quality prediction, file size estimation, chapter detection, subtitle handling, and format compatibility analysis. Delivered as an MCP server for media processing workflows.

## Features

- **Multi-Resolution Output** — 6 resolutions: 360p, 480p, 720p, 1080p, 1440p, 4K
- **Codec Support** — H.264, H.265/HEVC, VP9, AV1 with efficiency scoring
- **Quality Presets** — Web, mobile, archive, broadcast, and social media optimized settings
- **Quality Prediction** — SSIM, VMAF, and PSNR estimation with letter grades
- **File Size Estimation** — Accurate output size prediction based on duration, bitrate, and codec
- **Chapter Detection** — Automatic scene-based chapter identification
- **Subtitle Handling** — Subtitle track detection and extraction
- **Format Compatibility** — Browser, device, and streaming format analysis
- **Batch Processing** — Generate all applicable resolutions in one workflow
- **MCP Server** — Seamless integration with media automation tools

## Architecture

```
video-transcoding-workflow/
├── src/
│   ├── core.ts            # Resolution configs, quality prediction, format analysis
│   ├── workflow.ts        # Pipeline orchestration
│   ├── activities/
│   │   └── index.ts       # Activity implementations (probe, transcode)
│   ├── llm.ts             # LLM integration (if needed)
│   ├── mcpServer.ts       # MCP tool definitions and routing
│   └── index.ts           # Express server with SSE transport
├── tests/
├── Dockerfile
└── tsconfig.json
```

### Pipeline Flow

```
┌──────────────┐    ┌──────────────┐    ┌──────────────┐    ┌──────────────┐
│    Probe     │ →  │   Analyze    │ →  │  Transcode   │ →  │   Output     │
│   (ffprobe)  │    │   Quality    │    │   (ffmpeg)   │    │   Files      │
│              │    │   Predict    │    │              │    │              │
└──────────────┘    └──────────────┘    └──────────────┘    └──────────────┘
```

## Installation

### Prerequisites

- Node.js 18+
- npm
- ffmpeg and ffprobe installed and in PATH

### Setup

```bash
# Clone the repository
git clone <repository-url>
cd video-transcoding-workflow

# Install dependencies
npm install

# Install ffmpeg (Ubuntu/Debian)
sudo apt-get install ffmpeg

# Copy environment configuration
cp .env.example .env
# Edit .env with your credentials
```

### Docker

```bash
docker build -t video-transcoding-workflow .
docker run -p 8080:8080 --env-file .env video-transcoding-workflow
```

## Usage

### Start the Server

```bash
npm run dev
# or
npm start
```

The server starts on port `8080` by default.

### Health Check

```bash
curl http://localhost:8080/health
```

### MCP Integration

Connect via SSE:

- **SSE Endpoint:** `http://localhost:8080/sse`
- **Message Endpoint:** `http://localhost:8080/message`

## API

### MCP Tools

#### `transcode_video`

Transcodes a video into multiple resolutions using ffmpeg.

**Parameters:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `inputPath` | string | Yes | Path to source video file |
| `outputDir` | string | No | Output directory (default: `output`) |

**Response:**

```json
{
  "input": "/path/to/video.mp4",
  "meta": {
    "width": 1920,
    "height": 1080,
    "codec": "h264",
    "bitrate": 5000,
    "duration": 120,
    "fps": 30
  },
  "qualityPredictions": [
    { "resolution": "720p", "ssimEstimate": 0.92, "vmafEstimate": 85, "qualityGrade": "Good" },
    { "resolution": "1080p", "ssimEstimate": 0.98, "vmafEstimate": 95, "qualityGrade": "Excellent" }
  ],
  "sizeEstimates": [
    { "resolution": "360p", "formatted": "12.5 MB" },
    { "resolution": "720p", "formatted": "45.2 MB" },
    { "resolution": "1080p", "formatted": "85.0 MB" }
  ],
  "recommendedSettings": {
    "label": "Web Optimized",
    "crf": 23,
    "preset": "fast",
    "audioCodec": "aac",
    "audioBitrate": 128
  },
  "formatCompatibility": [
    { "format": "MP4 (H.264/AAC)", "compatible": true, "notes": ["Native browser support"] }
  ],
  "potentialIssues": [],
  "encodingTimeEstimate": "~2m",
  "targetCount": 3
}
```

## Resolution Profiles

| Resolution | Height | Bitrate | Codec | CRF | Use Case |
|------------|--------|---------|-------|-----|----------|
| 360p | 360 | 800 kbps | H.264 | 28 | Mobile/low bandwidth |
| 480p | 480 | 1400 kbps | H.264 | 25 | Standard definition |
| 720p | 720 | 2800 kbps | H.264 | 22 | HD ready |
| 1080p | 1080 | 5000 kbps | H.264 | 20 | Full HD |
| 1440p | 1440 | 8000 kbps | H.264 | 18 | QHD |
| 4K | 2160 | 15000 kbps | H.265 | 18 | Ultra HD |

## Codec Comparison

| Codec | Efficiency | Speed | Max Bitrate | Best For |
|-------|------------|-------|-------------|----------|
| H.264/AVC | 0.70 | 0.90 | 20 Mbps | Compatibility |
| H.265/HEVC | 0.85 | 0.60 | 50 Mbps | 4K/UHD |
| VP9 | 0.82 | 0.65 | 50 Mbps | Web/YouTube |
| AV1 | 0.92 | 0.30 | 60 Mbps | Future-proof |

## Quality Presets

| Preset | Profile | CRF | Preset | Audio | Use Case |
|--------|---------|-----|--------|-------|----------|
| Web | main 4.0 | 23 | fast | AAC 128k | Streaming, progressive download |
| Mobile | baseline 3.0 | 26 | veryfast | AAC 96k | Low bandwidth, battery-friendly |
| Archive | high 5.1 | 18 | slow | FLAC 320k | Lossless preservation |
| Broadcast | high 4.2 | 16 | medium | AAC 256k | Broadcast-spec compliant |
| Social | main 3.1 | 24 | fast | AAC 128k | YouTube, Instagram, TikTok |

## Quality Prediction

### VMAF Grades

| VMAF Score | Grade | Description |
|------------|-------|-------------|
| 90–100 | Excellent | Visually lossless |
| 80–89 | Good | High quality, minor artifacts |
| 70–79 | Fair | Acceptable, some visible issues |
| 50–69 | Below Average | Noticeable degradation |
| <50 | Poor | Significant quality loss |

### PSNR Estimation

Calculated from SSIM: `PSNR = -10 × log₁₀(1 - SSIM)`

## Format Compatibility

| Format | Browser | iOS | Android | Streaming |
|--------|---------|-----|---------|-----------|
| MP4 (H.264/AAC) | Native | Native | Native | HLS/DASH |
| WebM (VP9/Opus) | Chrome/Firefox | No | Limited | No |
| MKV (Universal) | No | No | Native | No |
| HLS (fMP4) | Safari/Chrome | Native | Native | Adaptive |

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `PORT` | No | `8080` | Server port |
| `OPENAI_API_KEY` | No | — | OpenAI API key (optional for metadata) |

## Testing

```bash
npm test
```

## License

MIT License. See [LICENSE](LICENSE) for details.
