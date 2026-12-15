"""Flag-by-flag explanation engine for FFmpeg command lines and filtergraphs."""

from __future__ import annotations

import re
from collections.abc import Sequence

from .models import FlagExplanation

# Boolean flags that do not consume a following argument
_BOOLEAN_FLAGS = frozenset(
    {
        "-y",
        "-n",
        "-hide_banner",
        "-an",
        "-vn",
        "-sn",
        "-dn",
        "-shortest",
        "-re",
        "-nostdin",
        "-stats",
    }
)

_STREAM_FLAG_RE = re.compile(r"^-(?P<base>[a-zA-Z0-9_]+)(?::(?P<spec>[vasd](?::\d+)?|\d+))?$")


def explain_argv(argv: Sequence[str]) -> tuple[FlagExplanation, ...]:
    """Produce a structured, flag-by-flag breakdown of an FFmpeg argv sequence."""
    tokens = list(argv)
    explanations: list[FlagExplanation] = []
    idx = 0

    if tokens and tokens[0] in {"ffmpeg", "ffmpeg.exe"}:
        explanations.append(
            FlagExplanation(
                flag=tokens[0],
                value=None,
                category="binary",
                description="Invoke the FFmpeg media transcoding CLI.",
            )
        )
        idx = 1

    seen_input = False

    while idx < len(tokens):
        tok = tokens[idx]
        if not tok.startswith("-") or tok == "-":
            explanations.append(
                FlagExplanation(
                    flag="<output>",
                    value=tok,
                    category="output",
                    description=_describe_output(tok),
                )
            )
            idx += 1
            continue

        if tok in _BOOLEAN_FLAGS:
            cat, desc = _describe_boolean_flag(tok)
            explanations.append(
                FlagExplanation(flag=tok, value=None, category=cat, description=desc)
            )
            idx += 1
            continue

        value: str | None = None
        if idx + 1 < len(tokens):
            value = tokens[idx + 1]
            idx += 2
        else:
            idx += 1

        if tok == "-i":
            seen_input = True
            explanations.append(
                FlagExplanation(
                    flag="-i",
                    value=value,
                    category="input",
                    description=f"Read input media stream from '{value}'.",
                )
            )
            continue

        cat, desc = _describe_flag_with_value(tok, value or "", seen_input=seen_input)
        explanations.append(FlagExplanation(flag=tok, value=value, category=cat, description=desc))

    return tuple(explanations)


def _describe_output(target: str) -> str:
    if target in {"-", "NUL", "/dev/null"}:
        return "Discard output stream (used for analysis/measurement pass)."
    if target.endswith(".m3u8"):
        return f"Write HLS variant playlist path pattern '{target}'."
    return f"Write encoded media output to '{target}'."


def _describe_boolean_flag(flag: str) -> tuple[str, str]:
    mapping: dict[str, tuple[str, str]] = {
        "-y": ("global", "Overwrite output files without interactive confirmation."),
        "-n": ("global", "Never overwrite existing output files (exit immediately if present)."),
        "-hide_banner": ("global", "Suppress FFmpeg version and build configuration banner."),
        "-an": ("audio", "Disable audio recording (strip all audio streams from output)."),
        "-vn": ("video", "Disable video recording (strip all video streams from output)."),
        "-sn": ("global", "Disable subtitle stream recording."),
        "-dn": ("global", "Disable data stream recording."),
        "-shortest": ("muxer", "Stop encoding when the shortest input stream ends."),
        "-nostdin": (
            "global",
            "Disable interactive stdin keyboard controls for non-interactive runs.",
        ),
    }
    return mapping.get(flag, ("global", f"Enable FFmpeg option '{flag}'."))


def _describe_stream_spec(spec: str | None) -> str:
    if not spec:
        return ""
    parts = spec.split(":")
    kind_map = {"v": "video", "a": "audio", "s": "subtitle", "d": "data"}
    kind = kind_map.get(parts[0], f"stream {parts[0]}")
    if len(parts) == 2:
        return f" for {kind} stream #{parts[1]}"
    return f" for {kind} stream"


def _describe_flag_with_value(flag: str, value: str, *, seen_input: bool) -> tuple[str, str]:
    match = _STREAM_FLAG_RE.match(flag)
    base = match.group("base") if match else flag.lstrip("-")
    spec = match.group("spec") if match else None
    spec_text = _describe_stream_spec(spec)

    if flag == "-loglevel":
        return ("global", f"Set diagnostic verbosity level to '{value}'.")
    if flag == "-ss":
        if seen_input:
            return (
                "seeking",
                f"Output-seek to timestamp '{value}' (frame-accurate decode before cutting).",
            )
        return (
            "seeking",
            f"Fast input-seek to keyframe nearest timestamp '{value}' before demuxing.",
        )
    if flag == "-to":
        return ("seeking", f"Stop writing output at timestamp '{value}'.")
    if flag == "-t":
        return ("seeking", f"Limit output duration to '{value}' seconds/timestamp.")
    if flag == "-avoid_negative_ts":
        return (
            "muxer",
            f"Shift output timestamps ('{value}') so stream PTS/DTS start cleanly at zero.",
        )
    if base == "c":
        if value == "copy":
            return ("codec", f"Stream-copy packets without re-encoding{spec_text}.")
        return ("codec", f"Select encoder '{value}'{spec_text}.")
    if base == "b":
        if value == "0":
            return (
                "rate_control",
                f"Set target bitrate to 0{spec_text} for unconstrained constant-quality CRF mode.",
            )
        return ("rate_control", f"Set target average bitrate to {value}{spec_text}.")
    if base == "maxrate":
        return ("rate_control", f"Cap maximum VBV bitrate at {value}{spec_text}.")
    if base == "bufsize":
        return ("rate_control", f"Set VBV rate-control buffer window to {value}{spec_text}.")
    if base == "crf":
        return (
            "rate_control",
            f"Set CRF quality target to {value}{spec_text} (lower = higher quality).",
        )
    if base == "preset":
        return ("video", f"Use encoder speed/compression preset '{value}'{spec_text}.")
    if base == "profile":
        return ("video", f"Constrain codec bitstream profile to '{value}'{spec_text}.")
    if base == "level":
        return ("video", f"Target decoder compatibility level '{value}'{spec_text}.")
    if base == "pix_fmt":
        return (
            "video",
            f"Convert output frames to pixel format '{value}' (4:2:0 for broad playback).",
        )
    if base == "g":
        return ("gop", f"Set GOP keyframe interval to {value} frames{spec_text}.")
    if base == "keyint_min":
        return ("gop", f"Enforce minimum distance of {value} frames between keyframes{spec_text}.")
    if base == "sc_threshold":
        if value == "0":
            return (
                "gop",
                f"Disable scene-cut IDR frames{spec_text} to keep HLS segment boundaries aligned.",
            )
        return ("gop", f"Set scene-change detection threshold to {value}{spec_text}.")
    if base == "force_key_frames":
        return ("gop", f"Force IDR keyframes at expression '{value}'{spec_text}.")
    if base == "r":
        return ("video", f"Set output frame rate to {value} fps{spec_text}.")
    if base == "ar":
        return ("audio", f"Resample audio to {value} Hz{spec_text}.")
    if base == "ac":
        return ("audio", f"Set audio channel count to {value}{spec_text}.")
    if base == "movflags":
        if "faststart" in value:
            return (
                "muxer",
                f"Apply MP4 muxer flags '{value}' "
                "(moves moov atom to file start for progressive web streaming).",
            )
        return ("muxer", f"Apply MP4/MOV muxer flags '{value}'.")
    if base == "f":
        return ("muxer", f"Force output container/muxer format to '{value}'.")
    if base == "map":
        return ("routing", f"Map input or filtergraph stream '{value}' into output.")
    if base in {"vf", "af", "filter_complex"}:
        return ("filter", explain_filtergraph(value, kind=base))
    if base == "frames":
        return ("video", f"Stop writing after {value} frame(s){spec_text}.")
    if base == "q":
        return ("rate_control", f"Set quality scale parameter to {value}{spec_text}.")
    if base == "loop":
        loop_desc = (
            "loop infinitely"
            if value == "0"
            else "play once without looping"
            if value == "-1"
            else f"loop {value} time(s)"
        )
        return ("muxer", f"Configure animated image playback to {loop_desc}.")
    if base == "lossless":
        mode = "lossless" if value == "1" else "lossy"
        return ("video", f"Encode animated WebP in {mode} mode (-lossless {value}).")
    if base == "compression_level":
        return ("video", f"Set WebP encoder compression effort to {value} (0=fast, 6=smallest).")
    if base == "hls_time":
        return ("hls", f"Target HLS segment duration of {value} seconds.")
    if base == "hls_playlist_type":
        return ("hls", f"Set HLS playlist type to '{value}' (writes #EXT-X-ENDLIST for vod).")
    if base == "hls_flags":
        return ("hls", f"Enable HLS muxer flags '{value}' (e.g., independent IDR segments).")
    if base == "hls_segment_filename":
        return ("hls", f"Write HLS media segments using path template '{value}'.")
    if base == "master_pl_name":
        return ("hls", f"Generate HLS master multivariant playlist named '{value}'.")
    if base == "var_stream_map":
        return ("hls", f"Group mapped video/audio streams into HLS variants: '{value}'.")
    if base == "tag":
        return ("muxer", f"Set container codec fourCC tag to '{value}'{spec_text}.")
    return ("extra", f"Pass FFmpeg option '{flag}' with value '{value}'.")


def explain_filtergraph(graph: str, kind: str = "vf") -> str:
    """Break down a filtergraph string into a concise human-readable summary."""
    stages = [part.strip() for part in re.split(r"[;,]", graph) if part.strip()]
    summaries: list[str] = []
    for stage in stages:
        # Strip leading/trailing pad labels like [0:v] or [v0out]
        clean = re.sub(r"^(?:\[[^\]]+\])+", "", stage)
        clean = re.sub(r"(?:\[[^\]]+\])+$", "", clean).strip()
        if not clean:
            continue
        if clean.startswith("scale="):
            summaries.append(_explain_scale(clean))
        elif clean.startswith("split"):
            count = clean.split("=", 1)[1] if "=" in clean else "2"
            summaries.append(f"split video into {count} parallel branches")
        elif clean.startswith("fps="):
            summaries.append(f"resample frame rate to {clean.split('=', 1)[1]} fps")
        elif clean.startswith("tile="):
            summaries.append(f"pack frames into {clean.split('=', 1)[1]} sprite grid")
        elif clean.startswith("loudnorm="):
            summaries.append(f"normalize EBU R128 loudness ({clean.split('=', 1)[1]})")
        elif clean.startswith("palettegen"):
            summaries.append(f"compute optimal GIF color palette ({clean})")
        elif clean.startswith("paletteuse"):
            summaries.append(f"remap frames onto generated palette ({clean})")
        elif clean.startswith("yadif"):
            summaries.append("deinterlace video frames with yadif")
        else:
            summaries.append(clean)

    prefix = {
        "vf": "Video filter chain",
        "af": "Audio filter chain",
        "filter_complex": "Complex filtergraph",
    }.get(kind, "Filtergraph")
    if not summaries:
        return f"{prefix}: {graph}"
    return f"{prefix}: " + " -> ".join(summaries) + "."


def _explain_scale(expr: str) -> str:
    body = expr[len("scale=") :]
    dims = body.split(":", 2)
    if len(dims) >= 2:
        w, h = dims[0], dims[1]
        if w == "-2":
            return f"scale height to {h}px with aspect-preserving even width (-2)"
        if h == "-2":
            return f"scale width to {w}px with aspect-preserving even height (-2)"
        if w == "-1":
            return f"scale height to {h}px with aspect-preserving width (-1)"
        if h == "-1":
            return f"scale width to {w}px with aspect-preserving height (-1)"
        return f"scale to {w}x{h}"
    return f"apply {expr}"
