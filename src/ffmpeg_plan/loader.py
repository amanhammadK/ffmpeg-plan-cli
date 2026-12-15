"""JSON/TOML media profile loading, schema parsing, serialization, and starter presets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from .models import (
    VALID_MODES,
    AudioConfig,
    HLSConfig,
    LoudnessConfig,
    MediaProfile,
    PreviewConfig,
    ProfileMode,
    Rendition,
    ThumbnailConfig,
    TrimConfig,
    VideoConfig,
)
from .toml_parser import TOMLDecodeError
from .toml_parser import loads as load_toml


class ProfileLoadError(ValueError):
    """Raised when a profile file cannot be read or violates structural schema rules."""


_TOP_LEVEL_KEYS = {
    "name",
    "mode",
    "input",
    "input_path",
    "output",
    "output_path",
    "overwrite",
    "loglevel",
    "video",
    "audio",
    "hls",
    "trim",
    "loudness",
    "thumbnail",
    "preview",
    "extra_input_args",
    "extra_output_args",
}

_PRESETS: dict[str, dict[str, Any]] = {
    "hls-ladder": {
        "name": "hls-1080p-ladder",
        "mode": "hls_ladder",
        "input": "source.mp4",
        "output": "dist/hls",
        "video": {
            "codec": "libx264",
            "pixel_format": "yuv420p",
            "preset": "medium",
            "profile": "high",
        },
        "audio": {
            "codec": "aac",
            "sample_rate": 48000,
            "channels": 2,
        },
        "hls": {
            "segment_duration": 6,
            "gop_seconds": 2,
            "fps": 30,
            "playlist_type": "vod",
            "master_playlist": "master.m3u8",
            "variant_playlist_pattern": "v%v/index.m3u8",
            "segment_pattern": "v%v/seg_%03d.ts",
            "renditions": [
                {
                    "name": "1080p",
                    "height": 1080,
                    "video_bitrate_kbps": 5000,
                    "maxrate_kbps": 5350,
                    "bufsize_kbps": 7500,
                    "audio_bitrate_kbps": 192,
                },
                {
                    "name": "720p",
                    "height": 720,
                    "video_bitrate_kbps": 2800,
                    "maxrate_kbps": 2996,
                    "bufsize_kbps": 4200,
                    "audio_bitrate_kbps": 128,
                },
                {
                    "name": "480p",
                    "height": 480,
                    "video_bitrate_kbps": 1400,
                    "maxrate_kbps": 1498,
                    "bufsize_kbps": 2100,
                    "audio_bitrate_kbps": 96,
                },
            ],
        },
    },
    "web-mp4": {
        "name": "web-mp4-720p",
        "mode": "web_mp4",
        "input": "raw_capture.mov",
        "output": "release/video_720p.mp4",
        "video": {
            "codec": "libx264",
            "container": "mp4",
            "height": 720,
            "crf": 21,
            "maxrate_kbps": 3500,
            "bufsize_kbps": 7000,
            "pixel_format": "yuv420p",
            "preset": "medium",
            "profile": "high",
            "faststart": True,
        },
        "audio": {
            "codec": "aac",
            "bitrate_kbps": 128,
            "sample_rate": 48000,
            "channels": 2,
        },
    },
    "web-webm": {
        "name": "web-webm-vp9-1080p",
        "mode": "web_mp4",
        "input": "raw_capture.mov",
        "output": "release/video_1080p.webm",
        "video": {
            "codec": "libvpx-vp9",
            "container": "webm",
            "height": 1080,
            "crf": 30,
            "bitrate_kbps": 0,
            "pixel_format": "yuv420p",
            "faststart": False,
        },
        "audio": {
            "codec": "libopus",
            "bitrate_kbps": 128,
            "sample_rate": 48000,
            "channels": 2,
        },
    },
    "lossless-trim": {
        "name": "lossless-clip-trim",
        "mode": "lossless_trim",
        "input": "recording.mp4",
        "output": "clip_01.mp4",
        "trim": {
            "start": "00:01:15",
            "end": "00:02:45",
            "stream_copy": True,
            "accurate_seek": False,
            "avoid_negative_ts": "make_zero",
        },
    },
    "loudness-norm": {
        "name": "ebu-r128-loudnorm-2pass",
        "mode": "loudness_norm",
        "input": "podcast_raw.mp4",
        "output": "podcast_norm.mp4",
        "audio": {
            "codec": "aac",
            "bitrate_kbps": 192,
            "sample_rate": 48000,
        },
        "loudness": {
            "target_i": -16.0,
            "target_tp": -1.5,
            "target_lra": 11.0,
            "two_pass": True,
            "keep_video": True,
        },
    },
    "thumbnail-strip": {
        "name": "sprite-contact-sheet",
        "mode": "thumbnail_strip",
        "input": "feature.mp4",
        "output": "preview/thumbnails.jpg",
        "thumbnail": {
            "interval_seconds": 15,
            "columns": 5,
            "rows": 4,
            "tile_width": 320,
            "format": "jpg",
            "quality": 4,
        },
    },
    "preview-gif": {
        "name": "palette-gif-preview",
        "mode": "preview_clip",
        "input": "demo.mp4",
        "output": "preview/teaser.gif",
        "preview": {
            "format": "gif",
            "start": "00:00:05",
            "duration": 5.0,
            "fps": 12,
            "width": 480,
            "loop": 0,
            "dither": "sierra2_4a",
            "max_colors": 256,
        },
    },
    "preview-webp": {
        "name": "animated-webp-preview",
        "mode": "preview_clip",
        "input": "demo.mp4",
        "output": "preview/teaser.webp",
        "preview": {
            "format": "webp",
            "start": "00:00:05",
            "duration": 6.0,
            "fps": 15,
            "width": 640,
            "loop": 0,
            "quality": 75,
            "compression_level": 4,
        },
    },
}


def list_presets() -> tuple[str, ...]:
    """Return all built-in starter preset identifiers."""
    return tuple(_PRESETS.keys())


def get_preset_dict(preset_name: str) -> dict[str, Any]:
    """Return a deep copy of a built-in preset definition dictionary."""
    normalized = preset_name.strip().lower().replace("_", "-")
    if normalized not in _PRESETS:
        available = ", ".join(list_presets())
        raise ProfileLoadError(f"Unknown preset '{preset_name}'. Available presets: {available}")
    return json.loads(json.dumps(_PRESETS[normalized]))


def get_preset(preset_name: str) -> MediaProfile:
    """Return a parsed MediaProfile for a built-in preset."""
    return parse_profile_dict(get_preset_dict(preset_name))


def serialize_preset(preset_name: str, fmt: str = "toml") -> str:
    """Serialize a built-in preset to formatted JSON or TOML."""
    data = get_preset_dict(preset_name)
    fmt_clean = fmt.strip().lower()
    if fmt_clean == "json":
        return json.dumps(data, indent=2) + "\n"
    if fmt_clean == "toml":
        return _dump_toml(data)
    raise ProfileLoadError(f"Unsupported format '{fmt}'. Expected 'json' or 'toml'.")


def load_profile(
    source: str | Path,
    *,
    input_override: str | None = None,
    output_override: str | None = None,
) -> MediaProfile:
    """Load and parse a JSON or TOML media profile from disk."""
    path = Path(source)
    if not path.exists():
        raise ProfileLoadError(f"Profile file not found: {path}")
    if path.is_dir():
        raise ProfileLoadError(f"Expected a profile file, got directory: {path}")

    raw_text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    fmt = "toml" if suffix == ".toml" else "json" if suffix == ".json" else None
    return load_profile_text(
        raw_text,
        fmt=fmt,
        default_name=path.stem,
        input_override=input_override,
        output_override=output_override,
    )


def load_profile_text(
    text: str,
    *,
    fmt: str | None = None,
    default_name: str = "unnamed-profile",
    input_override: str | None = None,
    output_override: str | None = None,
) -> MediaProfile:
    """Load and parse a media profile from raw JSON or TOML text."""
    stripped = text.lstrip()
    if not stripped:
        raise ProfileLoadError("Profile input is empty")

    detected = fmt
    if detected is None:
        detected = "json" if stripped.startswith("{") else "toml"

    if detected == "json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProfileLoadError(f"Invalid JSON profile: {exc}") from exc
    elif detected == "toml":
        try:
            payload = load_toml(text)
        except TOMLDecodeError as exc:
            raise ProfileLoadError(f"Invalid TOML profile: {exc}") from exc
    else:
        raise ProfileLoadError(f"Unsupported profile format '{detected}'. Use 'json' or 'toml'.")

    if not isinstance(payload, dict):
        raise ProfileLoadError("Profile root must be a JSON object or TOML table")

    return parse_profile_dict(
        payload,
        default_name=default_name,
        input_override=input_override,
        output_override=output_override,
    )


def parse_profile_dict(
    data: dict[str, Any],
    *,
    default_name: str = "unnamed-profile",
    input_override: str | None = None,
    output_override: str | None = None,
) -> MediaProfile:
    """Parse and validate structural types of a profile dictionary."""
    unknown = sorted(set(data.keys()) - _TOP_LEVEL_KEYS)
    if unknown:
        raise ProfileLoadError(f"Unknown top-level profile field(s): {', '.join(unknown)}")

    raw_mode = data.get("mode")
    if not isinstance(raw_mode, str) or raw_mode not in VALID_MODES:
        raise ProfileLoadError(
            f"Invalid or missing 'mode': {raw_mode!r}. Expected one of: {', '.join(VALID_MODES)}"
        )
    mode = cast(ProfileMode, raw_mode)

    name = _opt_str(data.get("name"), "name") or default_name
    input_path = (
        input_override
        if input_override is not None
        else _opt_str(data.get("input", data.get("input_path")), "input")
    )
    output_path = (
        output_override
        if output_override is not None
        else _opt_str(data.get("output", data.get("output_path")), "output")
    )
    if not input_path:
        raise ProfileLoadError("Missing required field 'input' (source media path)")
    if not output_path:
        raise ProfileLoadError("Missing required field 'output' (destination path)")

    overwrite = _opt_bool(data.get("overwrite", True), "overwrite")
    loglevel = _opt_str(data.get("loglevel"), "loglevel") or "warning"

    video = _parse_video(data.get("video"))
    audio = _parse_audio(data.get("audio"))
    hls = _parse_hls(data.get("hls")) if "hls" in data or mode == "hls_ladder" else None
    trim = _parse_trim(data.get("trim")) if "trim" in data or mode == "lossless_trim" else None
    loudness = (
        _parse_loudness(data.get("loudness"))
        if "loudness" in data or mode == "loudness_norm"
        else None
    )
    thumbnail = (
        _parse_thumbnail(data.get("thumbnail"))
        if "thumbnail" in data or mode == "thumbnail_strip"
        else None
    )
    preview = (
        _parse_preview(data.get("preview")) if "preview" in data or mode == "preview_clip" else None
    )

    extra_input_args = _opt_str_list(data.get("extra_input_args"), "extra_input_args")
    extra_output_args = _opt_str_list(data.get("extra_output_args"), "extra_output_args")

    return MediaProfile(
        name=name,
        mode=mode,
        input_path=input_path,
        output_path=output_path,
        overwrite=overwrite,
        loglevel=loglevel,
        video=video,
        audio=audio,
        hls=hls,
        trim=trim,
        loudness=loudness,
        thumbnail=thumbnail,
        preview=preview,
        extra_input_args=extra_input_args,
        extra_output_args=extra_output_args,
    )


def _expect_dict(raw: Any, field: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ProfileLoadError(f"Field '{field}' must be an object/table")
    return raw


def _opt_str(val: Any, field: str) -> str | None:
    if val is None:
        return None
    if not isinstance(val, str):
        raise ProfileLoadError(f"Field '{field}' must be a string")
    return val


def _opt_int(val: Any, field: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise ProfileLoadError(f"Field '{field}' must be an integer")
    return val


def _opt_float(val: Any, field: str) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ProfileLoadError(f"Field '{field}' must be a number")
    return float(val)


def _opt_bool(val: Any, field: str) -> bool:
    if not isinstance(val, bool):
        raise ProfileLoadError(f"Field '{field}' must be a boolean")
    return val


def _opt_str_list(val: Any, field: str) -> tuple[str, ...]:
    if val is None:
        return ()
    if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
        raise ProfileLoadError(f"Field '{field}' must be a list of strings")
    return tuple(val)


def _check_keys(data: dict[str, Any], allowed: set[str], section: str) -> None:
    unknown = sorted(set(data.keys()) - allowed)
    if unknown:
        raise ProfileLoadError(f"Unknown field(s) in '{section}': {', '.join(unknown)}")


def _parse_video(raw: Any) -> VideoConfig:
    d = _expect_dict(raw, "video")
    _check_keys(
        d,
        {
            "codec",
            "container",
            "width",
            "height",
            "fps",
            "crf",
            "bitrate_kbps",
            "maxrate_kbps",
            "bufsize_kbps",
            "pixel_format",
            "preset",
            "profile",
            "level",
            "gop_seconds",
            "keyint_min",
            "force_even_dimensions",
            "faststart",
            "scale_flags",
            "deinterlace",
        },
        "video",
    )
    return VideoConfig(
        codec=_opt_str(d.get("codec"), "video.codec") or "libx264",
        container=_opt_str(d.get("container"), "video.container"),
        width=_opt_int(d.get("width"), "video.width"),
        height=_opt_int(d.get("height"), "video.height"),
        fps=_opt_float(d.get("fps"), "video.fps"),
        crf=_opt_int(d.get("crf"), "video.crf"),
        bitrate_kbps=_opt_int(d.get("bitrate_kbps"), "video.bitrate_kbps"),
        maxrate_kbps=_opt_int(d.get("maxrate_kbps"), "video.maxrate_kbps"),
        bufsize_kbps=_opt_int(d.get("bufsize_kbps"), "video.bufsize_kbps"),
        pixel_format=_opt_str(d.get("pixel_format"), "video.pixel_format") or "yuv420p",
        preset=_opt_str(d.get("preset"), "video.preset") if "preset" in d else "medium",
        profile=_opt_str(d.get("profile"), "video.profile"),
        level=_opt_str(d.get("level"), "video.level"),
        gop_seconds=_opt_float(d.get("gop_seconds"), "video.gop_seconds"),
        keyint_min=_opt_int(d.get("keyint_min"), "video.keyint_min"),
        force_even_dimensions=_opt_bool(
            d.get("force_even_dimensions", True), "video.force_even_dimensions"
        ),
        faststart=_opt_bool(d.get("faststart", True), "video.faststart"),
        scale_flags=_opt_str(d.get("scale_flags"), "video.scale_flags") or "lanczos",
        deinterlace=_opt_bool(d.get("deinterlace", False), "video.deinterlace"),
    )


def _parse_audio(raw: Any) -> AudioConfig:
    d = _expect_dict(raw, "audio")
    _check_keys(
        d,
        {"codec", "bitrate_kbps", "sample_rate", "channels", "copy", "disable"},
        "audio",
    )
    return AudioConfig(
        codec=_opt_str(d.get("codec"), "audio.codec") or "aac",
        bitrate_kbps=_opt_int(d.get("bitrate_kbps"), "audio.bitrate_kbps")
        if "bitrate_kbps" in d
        else 128,
        sample_rate=_opt_int(d.get("sample_rate"), "audio.sample_rate")
        if "sample_rate" in d
        else 48000,
        channels=_opt_int(d.get("channels"), "audio.channels") if "channels" in d else 2,
        copy=_opt_bool(d.get("copy", False), "audio.copy"),
        disable=_opt_bool(d.get("disable", False), "audio.disable"),
    )


def _parse_rendition(raw: Any, index: int) -> Rendition:
    prefix = f"hls.renditions[{index}]"
    d = _expect_dict(raw, prefix)
    _check_keys(
        d,
        {
            "name",
            "width",
            "height",
            "video_bitrate_kbps",
            "maxrate_kbps",
            "bufsize_kbps",
            "audio_bitrate_kbps",
            "fps",
            "profile",
            "level",
        },
        prefix,
    )
    height = _opt_int(d.get("height"), f"{prefix}.height")
    if height is None:
        raise ProfileLoadError(f"Missing required integer field '{prefix}.height'")
    vbr = _opt_int(d.get("video_bitrate_kbps"), f"{prefix}.video_bitrate_kbps")
    if vbr is None:
        raise ProfileLoadError(f"Missing required integer field '{prefix}.video_bitrate_kbps'")
    name = _opt_str(d.get("name"), f"{prefix}.name") or f"{height}p"
    abr = _opt_int(d.get("audio_bitrate_kbps"), f"{prefix}.audio_bitrate_kbps")
    return Rendition(
        name=name,
        height=height,
        video_bitrate_kbps=vbr,
        width=_opt_int(d.get("width"), f"{prefix}.width"),
        maxrate_kbps=_opt_int(d.get("maxrate_kbps"), f"{prefix}.maxrate_kbps"),
        bufsize_kbps=_opt_int(d.get("bufsize_kbps"), f"{prefix}.bufsize_kbps"),
        audio_bitrate_kbps=128 if abr is None else abr,
        fps=_opt_float(d.get("fps"), f"{prefix}.fps"),
        profile=_opt_str(d.get("profile"), f"{prefix}.profile"),
        level=_opt_str(d.get("level"), f"{prefix}.level"),
    )


def _parse_hls(raw: Any) -> HLSConfig:
    d = _expect_dict(raw, "hls")
    _check_keys(
        d,
        {
            "segment_duration",
            "playlist_type",
            "master_playlist",
            "variant_playlist_pattern",
            "segment_pattern",
            "hls_flags",
            "gop_seconds",
            "fps",
            "renditions",
        },
        "hls",
    )
    raw_renditions = d.get("renditions", [])
    if not isinstance(raw_renditions, list):
        raise ProfileLoadError("Field 'hls.renditions' must be a list of rendition tables")
    renditions = tuple(_parse_rendition(item, idx) for idx, item in enumerate(raw_renditions))
    seg_dur = _opt_float(d.get("segment_duration"), "hls.segment_duration")
    fps = _opt_float(d.get("fps"), "hls.fps")
    gop = _opt_float(d.get("gop_seconds"), "hls.gop_seconds") if "gop_seconds" in d else 2.0
    hls_flags = (
        _opt_str_list(d.get("hls_flags"), "hls.hls_flags")
        if "hls_flags" in d
        else ("independent_segments",)
    )
    return HLSConfig(
        segment_duration=6.0 if seg_dur is None else seg_dur,
        playlist_type=_opt_str(d.get("playlist_type"), "hls.playlist_type") or "vod",
        master_playlist=_opt_str(d.get("master_playlist"), "hls.master_playlist") or "master.m3u8",
        variant_playlist_pattern=_opt_str(
            d.get("variant_playlist_pattern"), "hls.variant_playlist_pattern"
        )
        or "stream_%v.m3u8",
        segment_pattern=_opt_str(d.get("segment_pattern"), "hls.segment_pattern")
        or "stream_%v_%03d.ts",
        hls_flags=hls_flags,
        gop_seconds=gop,
        fps=30.0 if fps is None else fps,
        renditions=renditions,
    )


def _parse_trim(raw: Any) -> TrimConfig:
    d = _expect_dict(raw, "trim")
    _check_keys(
        d,
        {
            "start",
            "end",
            "duration",
            "stream_copy",
            "accurate_seek",
            "avoid_negative_ts",
            "map_all_streams",
        },
        "trim",
    )
    start_raw = d.get("start", "00:00:00")
    start = (
        str(start_raw)
        if isinstance(start_raw, (int, float)) and not isinstance(start_raw, bool)
        else _opt_str(start_raw, "trim.start")
    )
    end_raw = d.get("end")
    end = (
        str(end_raw)
        if isinstance(end_raw, (int, float)) and not isinstance(end_raw, bool)
        else _opt_str(end_raw, "trim.end")
    )
    dur_raw = d.get("duration")
    duration = (
        str(dur_raw)
        if isinstance(dur_raw, (int, float)) and not isinstance(dur_raw, bool)
        else _opt_str(dur_raw, "trim.duration")
    )
    return TrimConfig(
        start=start or "00:00:00",
        end=end,
        duration=duration,
        stream_copy=_opt_bool(d.get("stream_copy", True), "trim.stream_copy"),
        accurate_seek=_opt_bool(d.get("accurate_seek", False), "trim.accurate_seek"),
        avoid_negative_ts=_opt_str(d.get("avoid_negative_ts"), "trim.avoid_negative_ts")
        or "make_zero",
        map_all_streams=_opt_bool(d.get("map_all_streams", True), "trim.map_all_streams"),
    )


def _parse_loudness(raw: Any) -> LoudnessConfig:
    d = _expect_dict(raw, "loudness")
    _check_keys(
        d,
        {
            "target_i",
            "target_tp",
            "target_lra",
            "two_pass",
            "measured_i",
            "measured_tp",
            "measured_lra",
            "measured_thresh",
            "target_offset",
            "keep_video",
        },
        "loudness",
    )
    target_i = _opt_float(d.get("target_i"), "loudness.target_i")
    target_tp = _opt_float(d.get("target_tp"), "loudness.target_tp")
    target_lra = _opt_float(d.get("target_lra"), "loudness.target_lra")
    return LoudnessConfig(
        target_i=-16.0 if target_i is None else target_i,
        target_tp=-1.5 if target_tp is None else target_tp,
        target_lra=11.0 if target_lra is None else target_lra,
        two_pass=_opt_bool(d.get("two_pass", False), "loudness.two_pass"),
        measured_i=_opt_float(d.get("measured_i"), "loudness.measured_i"),
        measured_tp=_opt_float(d.get("measured_tp"), "loudness.measured_tp"),
        measured_lra=_opt_float(d.get("measured_lra"), "loudness.measured_lra"),
        measured_thresh=_opt_float(d.get("measured_thresh"), "loudness.measured_thresh"),
        target_offset=_opt_float(d.get("target_offset"), "loudness.target_offset"),
        keep_video=_opt_bool(d.get("keep_video", True), "loudness.keep_video"),
    )


def _parse_thumbnail(raw: Any) -> ThumbnailConfig:
    d = _expect_dict(raw, "thumbnail")
    _check_keys(
        d,
        {
            "interval_seconds",
            "columns",
            "rows",
            "tile_width",
            "tile_height",
            "format",
            "quality",
            "start",
        },
        "thumbnail",
    )
    interval = _opt_float(d.get("interval_seconds"), "thumbnail.interval_seconds")
    columns = _opt_int(d.get("columns"), "thumbnail.columns")
    rows = _opt_int(d.get("rows"), "thumbnail.rows")
    tile_width = _opt_int(d.get("tile_width"), "thumbnail.tile_width")
    quality = _opt_int(d.get("quality"), "thumbnail.quality")
    start_raw = d.get("start")
    start = (
        str(start_raw)
        if isinstance(start_raw, (int, float)) and not isinstance(start_raw, bool)
        else _opt_str(start_raw, "thumbnail.start")
    )
    return ThumbnailConfig(
        interval_seconds=10.0 if interval is None else interval,
        columns=5 if columns is None else columns,
        rows=4 if rows is None else rows,
        tile_width=320 if tile_width is None else tile_width,
        tile_height=_opt_int(d.get("tile_height"), "thumbnail.tile_height"),
        format=(_opt_str(d.get("format"), "thumbnail.format") or "jpg").lower(),
        quality=4 if quality is None else quality,
        start=start,
    )


def _parse_preview(raw: Any) -> PreviewConfig:
    d = _expect_dict(raw, "preview")
    _check_keys(
        d,
        {
            "format",
            "start",
            "duration",
            "fps",
            "width",
            "height",
            "loop",
            "quality",
            "compression_level",
            "dither",
            "max_colors",
        },
        "preview",
    )
    start_raw = d.get("start", "00:00:00")
    start = (
        str(start_raw)
        if isinstance(start_raw, (int, float)) and not isinstance(start_raw, bool)
        else _opt_str(start_raw, "preview.start")
    )
    duration = _opt_float(d.get("duration"), "preview.duration")
    fps = _opt_float(d.get("fps"), "preview.fps")
    width = _opt_int(d.get("width"), "preview.width")
    loop = _opt_int(d.get("loop"), "preview.loop")
    quality = _opt_int(d.get("quality"), "preview.quality")
    comp = _opt_int(d.get("compression_level"), "preview.compression_level")
    max_colors = _opt_int(d.get("max_colors"), "preview.max_colors")
    return PreviewConfig(
        format=(_opt_str(d.get("format"), "preview.format") or "gif").lower(),
        start=start,
        duration=5.0 if duration is None else duration,
        fps=12.0 if fps is None else fps,
        width=480 if width is None else width,
        height=_opt_int(d.get("height"), "preview.height"),
        loop=0 if loop is None else loop,
        quality=75 if quality is None else quality,
        compression_level=4 if comp is None else comp,
        dither=_opt_str(d.get("dither"), "preview.dither") or "sierra2_4a",
        max_colors=256 if max_colors is None else max_colors,
    )


def _format_toml_scalar(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(val, list):
        return "[" + ", ".join(_format_toml_scalar(v) for v in val) + "]"
    raise ProfileLoadError(f"Cannot serialize value of type {type(val).__name__} to TOML")


def _dump_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    _emit_toml_table(lines, data, prefix=())
    return "\n".join(lines).rstrip() + "\n"


def _emit_toml_table(lines: list[str], table: dict[str, Any], prefix: tuple[str, ...]) -> None:
    scalars: list[tuple[str, Any]] = []
    subtables: list[tuple[str, dict[str, Any]]] = []
    array_tables: list[tuple[str, list[dict[str, Any]]]] = []

    for key, val in table.items():
        if isinstance(val, dict):
            subtables.append((key, val))
        elif isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
            array_tables.append((key, val))
        else:
            scalars.append((key, val))

    if prefix and (scalars or (not subtables and not array_tables)):
        if lines:
            lines.append("")
        lines.append(f"[{'.'.join(prefix)}]")

    for key, val in scalars:
        lines.append(f"{key} = {_format_toml_scalar(val)}")

    for key, sub in subtables:
        _emit_toml_table(lines, sub, prefix + (key,))

    for key, items in array_tables:
        full_key = ".".join(prefix + (key,))
        for item in items:
            if lines:
                lines.append("")
            lines.append(f"[[{full_key}]]")
            for k, v in item.items():
                lines.append(f"{k} = {_format_toml_scalar(v)}")
