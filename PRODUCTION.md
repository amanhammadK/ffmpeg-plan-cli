# video-transcoding-workflow

Multi-resolution video transcoding with ffmpeg (360p, 720p, 1080p)

## Quick Start

```bash
npm install && apt-get install ffmpeg
cp .env.example .env
# Edit .env with your credentials
npm run dev
```


## Tools

- **transcode** — Transcode video to multiple resolutions
- **probe** — Get video metadata and format info

## Docker

```bash
docker build -t video-transcoding-workflow .
docker run -p 8080:8080 --env-file .env video-transcoding-workflow
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
