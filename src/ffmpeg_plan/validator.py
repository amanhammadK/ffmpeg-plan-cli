"""Domain validation engine for FFmpeg media profiles.

Checks codec/container compatibility, even-dimension scaling requirements,
HLS GOP/keyframe segment alignment, resolution-aware bitrate sanity bounds,
and mode-specific parameter invariants.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from .models import (
    AudioConfig,
    Diagnostic,
    HLSConfig,
    LoudnessConfig,
    MediaProfile,
    PreviewConfig,
    Rendition,
    ThumbnailConfig,
    TrimConfig,
    ValidationReport,
    VideoConfig,
)

# Container -> allowed normalized video codecs
CONTAINER_VIDEO_CODECS: dict[str, frozenset[str]] = {
    "mp4": frozenset(
        {"libx264", "h264", "libx265", "hevc", "libaom-av1", "libsvtav1", "av1", "mpeg4", "copy"}
    ),
    "m4v": frozenset({"libx264", "h264", "libx265", "hevc", "mpeg4", "copy"}),
    "mov": frozenset(
        {
            "libx264",
            "h264",
            "libx265",
            "hevc",
            "prores",
            "prores_ks",
            "dnxhd",
            "mpeg4",
            "copy",
        }
    ),
    "webm": frozenset(
        {"libvpx", "vp8", "libvpx-vp9", "vp9", "libaom-av1", "libsvtav1", "av1", "copy"}
    ),
    "mkv": frozenset(
        {
            "libx264",
            "h264",
            "libx265",
            "hevc",
            "libvpx",
            "vp8",
            "libvpx-vp9",
            "vp9",
            "libaom-av1",
            "libsvtav1",
            "av1",
            "mpeg4",
            "prores_ks",
            "copy",
        }
    ),
    "ts": frozenset({"libx264", "h264", "libx265", "hevc", "mpeg2video", "copy"}),
    "hls": frozenset({"libx264", "h264", "libx265", "hevc"}),
}

# Container -> allowed normalized audio codecs
CONTAINER_AUDIO_CODECS: dict[str, frozenset[str]] = {
    "mp4": frozenset(
        {"aac", "libfdk_aac", "mp3", "libmp3lame", "ac3", "eac3", "alac", "opus", "libopus", "copy"}
    ),
    "m4v": frozenset({"aac", "libfdk_aac", "ac3", "eac3", "copy"}),
    "m4a": frozenset({"aac", "libfdk_aac", "alac", "copy"}),
    "mov": frozenset(
        {"aac", "libfdk_aac", "alac", "pcm_s16le", "pcm_s24le", "mp3", "libmp3lame", "ac3", "copy"}
    ),
    "webm": frozenset({"libopus", "opus", "libvorbis", "vorbis", "copy"}),
    "ogg": frozenset({"libopus", "opus", "libvorbis", "vorbis", "flac", "copy"}),
    "opus": frozenset({"libopus", "opus", "copy"}),
    "mp3": frozenset({"libmp3lame", "mp3", "copy"}),
    "flac": frozenset({"flac", "copy"}),
    "wav": frozenset({"pcm_s16le", "pcm_s24le", "pcm_f32le", "copy"}),
    "mkv": frozenset(
        {
            "aac",
            "libfdk_aac",
            "libopus",
            "opus",
            "libvorbis",
            "vorbis",
            "libmp3lame",
            "mp3",
            "flac",
            "ac3",
            "eac3",
            "pcm_s16le",
            "pcm_s24le",
            "copy",
        }
    ),
    "ts": frozenset({"aac", "libfdk_aac", "mp3", "libmp3lame", "ac3", "eac3", "copy"}),
    "hls": frozenset({"aac", "libfdk_aac", "mp3", "libmp3lame", "ac3", "eac3"}),
}

# Codecs that require even width & height when encoding YUV 4:2:0
CHROMA_420_PIX_FMTS = frozenset({"yuv420p", "yuv420p10le", "yuv420p12le", "nv12", "p010le"})
CRF_RANGES: dict[str, tuple[int, int]] = {
    "libx264": (0, 51),
    "libx265": (0, 51),
    "libvpx-vp9": (0, 63),
    "libaom-av1": (0, 63),
    "libsvtav1": (0, 63),
}
AUDIO_BITRATE_BOUNDS: dict[str, tuple[int, int]] = {
    "aac": (32, 512),
    "libfdk_aac": (24, 512),
    "libopus": (16, 512),
    "opus": (16, 512),
    "libmp3lame": (32, 320),
    "mp3": (32, 320),
    "libvorbis": (45, 500),
    "vorbis": (45, 500),
    "ac3": (96, 640),
    "eac3": (96, 1536),
}
VALID_LOGLEVELS = frozenset(
    {"quiet", "panic", "fatal", "error", "warning", "info", "verbose", "debug", "trace"}
)
VALID_DITHERS = frozenset(
    {"bayer", "heckbert", "floyd_steinberg", "sierra2", "sierra2_4a", "sierra3", "burkes", "none"}
)
VALID_HLS_PLAYLIST_TYPES = frozenset({"vod", "event"})
VALID_THUMB_FORMATS = frozenset({"jpg", "jpeg", "png", "webp"})
VALID_PREVIEW_FORMATS = frozenset({"gif", "webp"})

_TIMESTAMP_RE = re.compile(
    r"^(?:(?P<h>\d+):)?(?P<m>\d{1,2}):(?P<s>\d{1,2}(?:\.\d+)?)$|^(?P<sec>\d+(?:\.\d+)?)$"
)


def parse_timestamp_seconds(value: str) -> float | None:
    """Parse an FFmpeg timestamp (HH:MM:SS.mmm, MM:SS, or seconds) to float seconds."""
    text = value.strip()
    match = _TIMESTAMP_RE.match(text)
    if not match:
        return None
    if match.group("sec") is not None:
        return float(match.group("sec"))
    hours = int(match.group("h")) if match.group("h") is not None else 0
    minutes = int(match.group("m"))
    seconds = float(match.group("s"))
    if minutes >= 60 or seconds >= 60.0:
        return None
    return hours * 3600.0 + minutes * 60.0 + seconds


def infer_container(profile: MediaProfile) -> str:
    """Infer output container format from explicit config, mode, or output extension."""
    if profile.mode == "hls_ladder":
        return "hls"
    if profile.mode == "preview_clip" and profile.preview is not None:
        return profile.preview.format.lower()
    if profile.mode == "thumbnail_strip" and profile.thumbnail is not None:
        return profile.thumbnail.format.lower()
    if profile.video.container:
        return profile.video.container.lower().lstrip(".")
    suffix = Path(profile.output_path).suffix.lower().lstrip(".")
    return suffix or "mp4"


def validate_profile(profile: MediaProfile) -> ValidationReport:
    """Run all domain validation checks against a MediaProfile."""
    diags: list[Diagnostic] = []

    if profile.loglevel not in VALID_LOGLEVELS:
        diags.append(
            Diagnostic(
                code="INVALID_LOGLEVEL",
                severity="error",
                field="loglevel",
                message=f"Unsupported FFmpeg loglevel '{profile.loglevel}'.",
                suggestion=f"Use one of: {', '.join(sorted(VALID_LOGLEVELS))}.",
            )
        )

    if profile.input_path == profile.output_path:
        diags.append(
            Diagnostic(
                code="INPLACE_OVERWRITE",
                severity="error",
                field="output",
                message="Output path matches input path; FFmpeg cannot safely edit files in place.",
                suggestion="Write to a separate output filename or directory.",
            )
        )

    if profile.mode == "web_mp4":
        _validate_web_video(profile, diags)
    elif profile.mode == "hls_ladder":
        _validate_hls_ladder(profile, diags)
    elif profile.mode == "lossless_trim":
        _validate_lossless_trim(profile, diags)
    elif profile.mode == "loudness_norm":
        _validate_loudness_norm(profile, diags)
    elif profile.mode == "thumbnail_strip":
        _validate_thumbnail_strip(profile, diags)
    elif profile.mode == "preview_clip":
        _validate_preview_clip(profile, diags)

    return ValidationReport(diagnostics=tuple(diags))


def _check_codec_container(
    container: str,
    video_codec: str | None,
    audio: AudioConfig | None,
    diags: list[Diagnostic],
) -> None:
    if video_codec is not None and container in CONTAINER_VIDEO_CODECS:
        allowed_v = CONTAINER_VIDEO_CODECS[container]
        if video_codec.lower() not in allowed_v:
            diags.append(
                Diagnostic(
                    code="INCOMPATIBLE_VIDEO_CODEC",
                    severity="error",
                    field="video.codec",
                    message=(
                        f"Video codec '{video_codec}' is not compatible with container "
                        f"'{container}'."
                    ),
                    suggestion=f"Use one of: {', '.join(sorted(allowed_v))}.",
                )
            )

    if audio is not None and not audio.disable and not audio.copy:
        acodec = audio.codec.lower()
        if container in CONTAINER_AUDIO_CODECS:
            allowed_a = CONTAINER_AUDIO_CODECS[container]
            if acodec not in allowed_a:
                diags.append(
                    Diagnostic(
                        code="INCOMPATIBLE_AUDIO_CODEC",
                        severity="error",
                        field="audio.codec",
                        message=(
                            f"Audio codec '{audio.codec}' is not compatible with container "
                            f"'{container}'."
                        ),
                        suggestion=f"Use one of: {', '.join(sorted(allowed_a))}.",
                    )
                )
            elif container == "mp4" and acodec in {"opus", "libopus"}:
                diags.append(
                    Diagnostic(
                        code="MP4_OPUS_COMPATIBILITY",
                        severity="warning",
                        field="audio.codec",
                        message=(
                            "Opus inside MP4 has limited support in older Safari/QuickTime players."
                        ),
                        suggestion=(
                            "Prefer 'aac' for broadest MP4 web compatibility "
                            "or switch container to 'webm'."
                        ),
                    )
                )


def _check_even_dimensions(
    width: int | None,
    height: int | None,
    pix_fmt: str,
    force_even: bool,
    field_prefix: str,
    diags: list[Diagnostic],
) -> None:
    requires_even = pix_fmt.lower() in CHROMA_420_PIX_FMTS
    if width is not None:
        if width <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_DIMENSION",
                    severity="error",
                    field=f"{field_prefix}.width",
                    message=f"Width must be positive, got {width}.",
                )
            )
        elif requires_even and width % 2 != 0:
            diags.append(
                Diagnostic(
                    code="ODD_DIMENSION",
                    severity="error",
                    field=f"{field_prefix}.width",
                    message=(
                        f"Width {width} is odd, which fails with 4:2:0 pixel format '{pix_fmt}'."
                    ),
                    suggestion=f"Use an even width such as {width + 1} or {max(2, width - 1)}.",
                )
            )
    if height is not None:
        if height <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_DIMENSION",
                    severity="error",
                    field=f"{field_prefix}.height",
                    message=f"Height must be positive, got {height}.",
                )
            )
        elif requires_even and height % 2 != 0:
            diags.append(
                Diagnostic(
                    code="ODD_DIMENSION",
                    severity="error",
                    field=f"{field_prefix}.height",
                    message=(
                        f"Height {height} is odd, which fails with 4:2:0 pixel format '{pix_fmt}'."
                    ),
                    suggestion=f"Use an even height such as {height + 1} or {max(2, height - 1)}.",
                )
            )

    if requires_even and not force_even and ((width is None) != (height is None)):
        diags.append(
            Diagnostic(
                code="UNSAFE_ASPECT_SCALING",
                severity="warning",
                field=f"{field_prefix}.force_even_dimensions",
                message=(
                    "Single-axis scaling with force_even_dimensions=false uses '-1', which can "
                    f"produce odd output dimensions incompatible with '{pix_fmt}'."
                ),
                suggestion=(
                    "Set force_even_dimensions=true so FFmpeg uses '-2' (e.g., scale=-2:720)."
                ),
            )
        )


def _estimate_dimensions(width: int | None, height: int | None) -> tuple[int, int]:
    if width and height:
        return width, height
    if height:
        est_w = round((height * 16 / 9) / 2) * 2
        return max(2, est_w), height
    if width:
        est_h = round((width * 9 / 16) / 2) * 2
        return width, max(2, est_h)
    return 1280, 720


def _check_video_bitrate_bounds(
    *,
    bitrate_kbps: int | None,
    maxrate_kbps: int | None,
    bufsize_kbps: int | None,
    width: int | None,
    height: int | None,
    fps: float,
    codec: str,
    crf: int | None,
    field_prefix: str,
    diags: list[Diagnostic],
) -> None:
    if bitrate_kbps is not None:
        if bitrate_kbps < 0:
            diags.append(
                Diagnostic(
                    code="NEGATIVE_BITRATE",
                    severity="error",
                    field=f"{field_prefix}.bitrate_kbps",
                    message=f"Video bitrate cannot be negative ({bitrate_kbps} kbps).",
                )
            )
        elif bitrate_kbps == 0 and codec.lower() not in {"libvpx-vp9", "vp9", "libaom-av1"}:
            diags.append(
                Diagnostic(
                    code="ZERO_BITRATE",
                    severity="error",
                    field=f"{field_prefix}.bitrate_kbps",
                    message=(
                        f"bitrate_kbps=0 is only valid for constant-quality VP9/AV1, not '{codec}'."
                    ),
                    suggestion=(
                        "Omit bitrate_kbps when using CRF with this codec, "
                        "or set a positive bitrate."
                    ),
                )
            )
        elif bitrate_kbps > 0:
            est_w, est_h = _estimate_dimensions(width, height)
            pixels_per_sec = est_w * est_h * max(fps, 1.0)
            bppf = (bitrate_kbps * 1000.0) / pixels_per_sec

            # Efficiency scaling factor for newer codecs
            efficiency = 1.0
            c_low = codec.lower()
            if c_low in {"libx265", "hevc", "libvpx-vp9", "vp9"}:
                efficiency = 0.7
            elif c_low in {"libaom-av1", "libsvtav1", "av1"}:
                efficiency = 0.55

            min_sane_bppf = 0.015 * efficiency
            max_sane_bppf = 0.85

            if bppf < min_sane_bppf:
                suggested_min = max(100, round((min_sane_bppf * pixels_per_sec) / 1000.0 / 50) * 50)
                diags.append(
                    Diagnostic(
                        code="BITRATE_TOO_LOW",
                        severity="warning",
                        field=f"{field_prefix}.bitrate_kbps",
                        message=(
                            f"Bitrate {bitrate_kbps} kbps for ~{est_w}x{est_h}@{fps:g}fps "
                            f"({bppf:.4f} bppf) is below recommended floor for '{codec}' and "
                            "will likely produce heavy compression artifacts."
                        ),
                        suggestion=(
                            f"Increase bitrate to at least ~{suggested_min} kbps "
                            "or reduce resolution."
                        ),
                    )
                )
            elif bppf > max_sane_bppf:
                suggested_max = round((0.40 * pixels_per_sec) / 1000.0 / 100) * 100
                diags.append(
                    Diagnostic(
                        code="BITRATE_TOO_HIGH",
                        severity="warning",
                        field=f"{field_prefix}.bitrate_kbps",
                        message=(
                            f"Bitrate {bitrate_kbps} kbps for ~{est_w}x{est_h}@{fps:g}fps "
                            f"({bppf:.3f} bppf) is unusually high for delivery encoding."
                        ),
                        suggestion=(
                            f"Consider capping bitrate closer to ~{max(500, suggested_max)} kbps."
                        ),
                    )
                )

    if maxrate_kbps is not None:
        if maxrate_kbps <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_MAXRATE",
                    severity="error",
                    field=f"{field_prefix}.maxrate_kbps",
                    message=f"maxrate_kbps must be positive, got {maxrate_kbps}.",
                )
            )
        elif bitrate_kbps is not None and bitrate_kbps > 0 and maxrate_kbps < bitrate_kbps:
            diags.append(
                Diagnostic(
                    code="MAXRATE_BELOW_BITRATE",
                    severity="error",
                    field=f"{field_prefix}.maxrate_kbps",
                    message=(
                        f"maxrate ({maxrate_kbps} kbps) is lower than target bitrate "
                        f"({bitrate_kbps} kbps)."
                    ),
                    suggestion=(
                        f"Set maxrate_kbps >= {bitrate_kbps} (typically 1.07x to 1.5x bitrate)."
                    ),
                )
            )

    if bufsize_kbps is not None:
        if bufsize_kbps <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_BUFSIZE",
                    severity="error",
                    field=f"{field_prefix}.bufsize_kbps",
                    message=f"bufsize_kbps must be positive, got {bufsize_kbps}.",
                )
            )
        elif maxrate_kbps is not None and maxrate_kbps > 0:
            if bufsize_kbps < maxrate_kbps:
                diags.append(
                    Diagnostic(
                        code="BUFSIZE_TOO_SMALL",
                        severity="warning",
                        field=f"{field_prefix}.bufsize_kbps",
                        message=(
                            f"VBV bufsize ({bufsize_kbps} kbps) is smaller than maxrate "
                            f"({maxrate_kbps} kbps), causing aggressive quality throttling."
                        ),
                        suggestion=(
                            f"Set bufsize_kbps between {maxrate_kbps} and {maxrate_kbps * 2}."
                        ),
                    )
                )
            elif bufsize_kbps > maxrate_kbps * 5:
                diags.append(
                    Diagnostic(
                        code="BUFSIZE_TOO_LARGE",
                        severity="warning",
                        field=f"{field_prefix}.bufsize_kbps",
                        message=(
                            f"VBV bufsize ({bufsize_kbps} kbps) exceeds 5x maxrate "
                            f"({maxrate_kbps} kbps), weakening bitrate capping."
                        ),
                        suggestion=(
                            "Keep bufsize_kbps around 1.5x to 2x maxrate "
                            f"({round(maxrate_kbps * 1.5)}-{maxrate_kbps * 2} kbps)."
                        ),
                    )
                )

    if crf is not None:
        c_low = codec.lower()
        if c_low in CRF_RANGES:
            lo, hi = CRF_RANGES[c_low]
            if not (lo <= crf <= hi):
                diags.append(
                    Diagnostic(
                        code="CRF_OUT_OF_RANGE",
                        severity="error",
                        field=f"{field_prefix}.crf",
                        message=f"CRF {crf} is out of valid range [{lo}, {hi}] for '{codec}'.",
                    )
                )
        if bitrate_kbps is not None and bitrate_kbps > 0 and c_low not in {"libvpx-vp9", "vp9"}:
            diags.append(
                Diagnostic(
                    code="CRF_AND_BITRATE_CONFLICT",
                    severity="warning",
                    field=f"{field_prefix}.crf",
                    message=(
                        f"Both crf ({crf}) and bitrate_kbps ({bitrate_kbps}) are set for "
                        f"'{codec}'; FFmpeg rate control behavior may ignore one setting."
                    ),
                    suggestion=(
                        "Use crf + maxrate/bufsize for capped CRF, or bitrate_kbps alone for ABR."
                    ),
                )
            )


def _check_audio_config(audio: AudioConfig, diags: list[Diagnostic]) -> None:
    if audio.disable or audio.copy:
        return
    codec = audio.codec.lower()
    if audio.bitrate_kbps is not None:
        if audio.bitrate_kbps <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_AUDIO_BITRATE",
                    severity="error",
                    field="audio.bitrate_kbps",
                    message=f"Audio bitrate must be positive, got {audio.bitrate_kbps}.",
                )
            )
        elif codec in AUDIO_BITRATE_BOUNDS:
            lo, hi = AUDIO_BITRATE_BOUNDS[codec]
            if audio.bitrate_kbps < lo or audio.bitrate_kbps > hi:
                diags.append(
                    Diagnostic(
                        code="AUDIO_BITRATE_OUT_OF_BOUNDS",
                        severity="warning",
                        field="audio.bitrate_kbps",
                        message=(
                            f"Audio bitrate {audio.bitrate_kbps} kbps is outside typical range "
                            f"[{lo}, {hi}] kbps for '{audio.codec}'."
                        ),
                        suggestion=(
                            f"Use a bitrate between {lo} and {hi} kbps (e.g., 128 or 192 kbps)."
                        ),
                    )
                )

    if audio.sample_rate is not None and audio.sample_rate not in {
        8000,
        16000,
        22050,
        24000,
        32000,
        44100,
        48000,
        96000,
    }:
        diags.append(
            Diagnostic(
                code="UNUSUAL_SAMPLE_RATE",
                severity="warning",
                field="audio.sample_rate",
                message=f"Sample rate {audio.sample_rate} Hz is non-standard.",
                suggestion="Prefer 48000 Hz for video/HLS or 44100 Hz for audio-only delivery.",
            )
        )

    if audio.channels is not None and not (1 <= audio.channels <= 8):
        diags.append(
            Diagnostic(
                code="INVALID_AUDIO_CHANNELS",
                severity="error",
                field="audio.channels",
                message=f"Audio channel count must be between 1 and 8, got {audio.channels}.",
            )
        )


def _validate_web_video(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    video: VideoConfig = profile.video
    container = infer_container(profile)

    _check_codec_container(container, video.codec, profile.audio, diags)
    _check_even_dimensions(
        video.width,
        video.height,
        video.pixel_format,
        video.force_even_dimensions,
        "video",
        diags,
    )

    fps = video.fps if video.fps is not None else 30.0
    if video.fps is not None and video.fps <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_FPS",
                severity="error",
                field="video.fps",
                message=f"Frame rate must be positive, got {video.fps}.",
            )
        )

    _check_video_bitrate_bounds(
        bitrate_kbps=video.bitrate_kbps,
        maxrate_kbps=video.maxrate_kbps,
        bufsize_kbps=video.bufsize_kbps,
        width=video.width,
        height=video.height,
        fps=fps,
        codec=video.codec,
        crf=video.crf,
        field_prefix="video",
        diags=diags,
    )

    if video.gop_seconds is not None and video.gop_seconds <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_GOP",
                severity="error",
                field="video.gop_seconds",
                message=f"gop_seconds must be positive, got {video.gop_seconds}.",
            )
        )

    if container in {"mp4", "m4v", "mov"} and not video.faststart:
        diags.append(
            Diagnostic(
                code="MISSING_FASTSTART",
                severity="warning",
                field="video.faststart",
                message=(
                    "faststart is disabled for an MP4/MOV web output; "
                    "playback may stall until full download."
                ),
                suggestion="Set video.faststart = true to emit '-movflags +faststart'.",
            )
        )

    _check_audio_config(profile.audio, diags)


def _validate_hls_ladder(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    hls: HLSConfig | None = profile.hls
    if hls is None:
        diags.append(
            Diagnostic(
                code="MISSING_HLS_SECTION",
                severity="error",
                field="hls",
                message="Mode 'hls_ladder' requires an 'hls' configuration section.",
            )
        )
        return

    _check_codec_container("hls", profile.video.codec, profile.audio, diags)

    if profile.video.codec.lower() in {"libx265", "hevc"} and hls.segment_pattern.endswith(".ts"):
        diags.append(
            Diagnostic(
                code="HLS_HEVC_MPEGTS",
                severity="warning",
                field="hls.segment_pattern",
                message=(
                    "Apple HLS requires fMP4 (.m4s) segments with hvc1 tag for HEVC compatibility."
                ),
                suggestion="Use libx264 for MPEG-TS segments or configure fMP4 segments for HEVC.",
            )
        )

    if hls.playlist_type not in VALID_HLS_PLAYLIST_TYPES:
        diags.append(
            Diagnostic(
                code="INVALID_HLS_PLAYLIST_TYPE",
                severity="error",
                field="hls.playlist_type",
                message=f"Unsupported HLS playlist_type '{hls.playlist_type}'.",
                suggestion="Use 'vod' or 'event'.",
            )
        )

    if hls.segment_duration <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_HLS_SEGMENT_DURATION",
                severity="error",
                field="hls.segment_duration",
                message=f"HLS segment_duration must be positive, got {hls.segment_duration}.",
            )
        )
    elif hls.segment_duration < 2.0 or hls.segment_duration > 10.0:
        diags.append(
            Diagnostic(
                code="UNUSUAL_HLS_SEGMENT_DURATION",
                severity="warning",
                field="hls.segment_duration",
                message=(
                    f"HLS segment_duration={hls.segment_duration}s "
                    "is outside standard 2s-10s range."
                ),
                suggestion="Use 4s or 6s segments for standard VOD HLS playback.",
            )
        )

    if hls.fps <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_HLS_FPS",
                severity="error",
                field="hls.fps",
                message=f"HLS fps must be positive, got {hls.fps}.",
            )
        )

    # GOP / keyframe alignment check
    if hls.gop_seconds is not None:
        if hls.gop_seconds <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_GOP",
                    severity="error",
                    field="hls.gop_seconds",
                    message=f"hls.gop_seconds must be positive, got {hls.gop_seconds}.",
                )
            )
        elif hls.segment_duration > 0:
            ratio = hls.segment_duration / hls.gop_seconds
            if not math.isclose(ratio, round(ratio), rel_tol=1e-6, abs_tol=1e-6):
                diags.append(
                    Diagnostic(
                        code="HLS_GOP_MISALIGNED",
                        severity="error",
                        field="hls.gop_seconds",
                        message=(
                            f"GOP duration ({hls.gop_seconds}s) does not evenly divide HLS "
                            f"segment_duration ({hls.segment_duration}s); segment cuts will drift "
                            "across variants."
                        ),
                        suggestion=(
                            f"Choose a gop_seconds that evenly divides {hls.segment_duration:g}s "
                            "(for example, 2s for 6s segments, or equal to segment_duration)."
                        ),
                    )
                )
            if hls.gop_seconds > hls.segment_duration:
                diags.append(
                    Diagnostic(
                        code="HLS_GOP_EXCEEDS_SEGMENT",
                        severity="error",
                        field="hls.gop_seconds",
                        message=(
                            f"GOP duration ({hls.gop_seconds}s) exceeds segment_duration "
                            f"({hls.segment_duration}s); segments will not start on IDR keyframes."
                        ),
                        suggestion=f"Set gop_seconds <= {hls.segment_duration:g}.",
                    )
                )

    if "%v" not in hls.variant_playlist_pattern:
        diags.append(
            Diagnostic(
                code="HLS_MISSING_VARIANT_TOKEN",
                severity="error",
                field="hls.variant_playlist_pattern",
                message=(
                    "variant_playlist_pattern must contain '%v' so variants do not overwrite "
                    "each other."
                ),
                suggestion="Example: 'v%v/index.m3u8' or 'stream_%v.m3u8'.",
            )
        )
    if "%v" not in hls.segment_pattern:
        diags.append(
            Diagnostic(
                code="HLS_MISSING_SEGMENT_TOKEN",
                severity="error",
                field="hls.segment_pattern",
                message="segment_pattern must contain '%v' so variant segments do not collide.",
                suggestion="Example: 'v%v/seg_%03d.ts' or 'stream_%v_%03d.ts'.",
            )
        )

    if not hls.renditions:
        diags.append(
            Diagnostic(
                code="EMPTY_HLS_LADDER",
                severity="error",
                field="hls.renditions",
                message="HLS ladder must define at least one rendition.",
                suggestion=(
                    "Add one or more entries under hls.renditions (e.g., 1080p, 720p, 480p)."
                ),
            )
        )
        return

    seen_names: set[str] = set()
    seen_heights: set[int] = set()
    for idx, rendition in enumerate(hls.renditions):
        prefix = f"hls.renditions[{idx}]"
        if rendition.name in seen_names:
            diags.append(
                Diagnostic(
                    code="DUPLICATE_RENDITION_NAME",
                    severity="error",
                    field=f"{prefix}.name",
                    message=f"Duplicate rendition name '{rendition.name}'.",
                )
            )
        seen_names.add(rendition.name)

        if rendition.height in seen_heights:
            diags.append(
                Diagnostic(
                    code="DUPLICATE_RENDITION_HEIGHT",
                    severity="warning",
                    field=f"{prefix}.height",
                    message=f"Multiple renditions share height {rendition.height}px.",
                )
            )
        seen_heights.add(rendition.height)

        _check_even_dimensions(
            rendition.width,
            rendition.height,
            profile.video.pixel_format,
            profile.video.force_even_dimensions,
            prefix,
            diags,
        )

        r_fps = rendition.fps if rendition.fps is not None else hls.fps
        if rendition.fps is not None and rendition.fps <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_FPS",
                    severity="error",
                    field=f"{prefix}.fps",
                    message=f"Rendition fps must be positive, got {rendition.fps}.",
                )
            )

        _check_video_bitrate_bounds(
            bitrate_kbps=rendition.video_bitrate_kbps,
            maxrate_kbps=rendition.maxrate_kbps,
            bufsize_kbps=rendition.bufsize_kbps,
            width=rendition.width,
            height=rendition.height,
            fps=r_fps if r_fps > 0 else 30.0,
            codec=profile.video.codec,
            crf=None,
            field_prefix=prefix,
            diags=diags,
        )

        if not profile.audio.disable:
            audio_check = AudioConfig(
                codec=profile.audio.codec,
                bitrate_kbps=rendition.audio_bitrate_kbps,
                sample_rate=profile.audio.sample_rate,
                channels=profile.audio.channels,
            )
            _check_audio_config(audio_check, diags)

    # Check bitrate monotonicity with respect to resolution
    by_height: list[Rendition] = sorted(hls.renditions, key=lambda r: r.height)
    for lower, higher in zip(by_height, by_height[1:], strict=False):
        if higher.height > lower.height and higher.video_bitrate_kbps <= lower.video_bitrate_kbps:
            diags.append(
                Diagnostic(
                    code="NON_MONOTONIC_LADDER",
                    severity="warning",
                    field="hls.renditions",
                    message=(
                        f"Higher resolution rendition '{higher.name}' ({higher.height}p, "
                        f"{higher.video_bitrate_kbps} kbps) does not exceed lower rendition "
                        f"'{lower.name}' ({lower.height}p, {lower.video_bitrate_kbps} kbps)."
                    ),
                    suggestion=(
                        "Ensure video bitrates increase strictly with resolution across the ladder."
                    ),
                )
            )


def _validate_lossless_trim(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    trim: TrimConfig | None = profile.trim
    if trim is None:
        diags.append(
            Diagnostic(
                code="MISSING_TRIM_SECTION",
                severity="error",
                field="trim",
                message="Mode 'lossless_trim' requires a 'trim' configuration section.",
            )
        )
        return

    start_sec = parse_timestamp_seconds(trim.start)
    if start_sec is None:
        diags.append(
            Diagnostic(
                code="INVALID_TIMESTAMP",
                severity="error",
                field="trim.start",
                message=f"Invalid start timestamp '{trim.start}'.",
                suggestion="Use seconds (e.g., '75.5') or HH:MM:SS(.mmm) (e.g., '00:01:15.500').",
            )
        )

    if trim.end is not None and trim.duration is not None:
        diags.append(
            Diagnostic(
                code="CONFLICTING_TRIM_BOUNDS",
                severity="error",
                field="trim",
                message="Specify either 'trim.end' or 'trim.duration', not both.",
            )
        )

    if trim.end is not None:
        end_sec = parse_timestamp_seconds(trim.end)
        if end_sec is None:
            diags.append(
                Diagnostic(
                    code="INVALID_TIMESTAMP",
                    severity="error",
                    field="trim.end",
                    message=f"Invalid end timestamp '{trim.end}'.",
                    suggestion="Use seconds or HH:MM:SS(.mmm).",
                )
            )
        elif start_sec is not None and end_sec <= start_sec:
            diags.append(
                Diagnostic(
                    code="TRIM_END_BEFORE_START",
                    severity="error",
                    field="trim.end",
                    message=(
                        f"End timestamp ({trim.end}) must be greater than start ({trim.start})."
                    ),
                )
            )

    if trim.duration is not None:
        dur_sec = parse_timestamp_seconds(trim.duration)
        if dur_sec is None or dur_sec <= 0:
            diags.append(
                Diagnostic(
                    code="INVALID_TRIM_DURATION",
                    severity="error",
                    field="trim.duration",
                    message=(
                        f"Trim duration '{trim.duration}' must be a positive timestamp "
                        "or seconds value."
                    ),
                )
            )

    if trim.stream_copy and trim.accurate_seek:
        diags.append(
            Diagnostic(
                code="STREAM_COPY_ACCURATE_SEEK",
                severity="warning",
                field="trim.accurate_seek",
                message=(
                    "Stream copy (-c copy) can only cut cleanly on keyframes; output seeking "
                    "with accurate_seek=true may freeze initial frames until the next keyframe."
                ),
                suggestion=(
                    "Set accurate_seek=false for fast keyframe copy, "
                    "or stream_copy=false to re-encode."
                ),
            )
        )


def _validate_loudness_norm(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    ln: LoudnessConfig | None = profile.loudness
    if ln is None:
        diags.append(
            Diagnostic(
                code="MISSING_LOUDNESS_SECTION",
                severity="error",
                field="loudness",
                message="Mode 'loudness_norm' requires a 'loudness' configuration section.",
            )
        )
        return

    container = infer_container(profile)
    _check_codec_container(container, None, profile.audio, diags)
    _check_audio_config(profile.audio, diags)

    if profile.audio.disable or profile.audio.copy:
        diags.append(
            Diagnostic(
                code="LOUDNORM_REQUIRES_AUDIO_ENCODE",
                severity="error",
                field="audio",
                message=(
                    "Audio loudness normalization applies a filter and cannot use "
                    "audio.copy or audio.disable."
                ),
                suggestion=(
                    "Set audio.copy=false and audio.disable=false with a target audio codec."
                ),
            )
        )

    if not (-70.0 <= ln.target_i <= -5.0):
        diags.append(
            Diagnostic(
                code="LOUDNESS_TARGET_I_OUT_OF_RANGE",
                severity="error",
                field="loudness.target_i",
                message=(
                    f"Integrated loudness target_i={ln.target_i} LUFS must be in [-70.0, -5.0]."
                ),
                suggestion=(
                    "Standard targets: -16 LUFS (web/podcast), "
                    "-23 LUFS (EBU R128), -24 LKFS (ATSC A/85)."
                ),
            )
        )

    if not (-9.0 <= ln.target_tp <= 0.0):
        diags.append(
            Diagnostic(
                code="LOUDNESS_TARGET_TP_OUT_OF_RANGE",
                severity="error",
                field="loudness.target_tp",
                message=f"True peak target_tp={ln.target_tp} dBTP must be in [-9.0, 0.0].",
                suggestion="Use -1.5 dBTP or -1.0 dBTP to prevent inter-sample clipping.",
            )
        )

    if not (1.0 <= ln.target_lra <= 50.0):
        diags.append(
            Diagnostic(
                code="LOUDNESS_TARGET_LRA_OUT_OF_RANGE",
                severity="error",
                field="loudness.target_lra",
                message=f"Loudness range target_lra={ln.target_lra} LU must be in [1.0, 50.0].",
            )
        )

    measured_fields = [ln.measured_i, ln.measured_tp, ln.measured_lra, ln.measured_thresh]
    provided_count = sum(v is not None for v in measured_fields)
    if 0 < provided_count < 4:
        diags.append(
            Diagnostic(
                code="PARTIAL_LOUDNORM_MEASUREMENTS",
                severity="error",
                field="loudness",
                message=(
                    "Two-pass linear loudnorm requires all four measured values "
                    "(measured_i, measured_tp, measured_lra, measured_thresh) when any is supplied."
                ),
                suggestion=(
                    "Supply all four pass-1 measurements or omit them to generate a 2-step plan."
                ),
            )
        )


def _validate_thumbnail_strip(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    th: ThumbnailConfig | None = profile.thumbnail
    if th is None:
        diags.append(
            Diagnostic(
                code="MISSING_THUMBNAIL_SECTION",
                severity="error",
                field="thumbnail",
                message="Mode 'thumbnail_strip' requires a 'thumbnail' configuration section.",
            )
        )
        return

    if th.interval_seconds <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_THUMBNAIL_INTERVAL",
                severity="error",
                field="thumbnail.interval_seconds",
                message=f"interval_seconds must be positive, got {th.interval_seconds}.",
            )
        )

    if th.columns < 1 or th.rows < 1:
        diags.append(
            Diagnostic(
                code="INVALID_TILE_GRID",
                severity="error",
                field="thumbnail",
                message=(
                    f"Tile grid requires columns >= 1 and rows >= 1, got {th.columns}x{th.rows}."
                ),
            )
        )
    elif th.columns * th.rows > 400:
        diags.append(
            Diagnostic(
                code="OVERSIZED_TILE_GRID",
                severity="warning",
                field="thumbnail",
                message=(
                    f"Tile grid {th.columns}x{th.rows} ({th.columns * th.rows} frames) may exceed "
                    "GPU texture limits or produce a very large sprite sheet."
                ),
                suggestion="Keep total tiles <= 400 or split into multiple sprite sheets.",
            )
        )

    if th.tile_width <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_DIMENSION",
                severity="error",
                field="thumbnail.tile_width",
                message=f"tile_width must be positive, got {th.tile_width}.",
            )
        )
    elif th.tile_width % 2 != 0:
        diags.append(
            Diagnostic(
                code="ODD_DIMENSION",
                severity="warning",
                field="thumbnail.tile_width",
                message=(
                    f"tile_width {th.tile_width} is odd; even widths avoid chroma subsampling "
                    "artifacts in JPEG/WebP."
                ),
                suggestion=f"Use {th.tile_width + 1} or {max(2, th.tile_width - 1)}.",
            )
        )

    if th.tile_height is not None and th.tile_height <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_DIMENSION",
                severity="error",
                field="thumbnail.tile_height",
                message=f"tile_height must be positive, got {th.tile_height}.",
            )
        )

    if th.format not in VALID_THUMB_FORMATS:
        diags.append(
            Diagnostic(
                code="INVALID_THUMBNAIL_FORMAT",
                severity="error",
                field="thumbnail.format",
                message=f"Unsupported thumbnail format '{th.format}'.",
                suggestion=f"Use one of: {', '.join(sorted(VALID_THUMB_FORMATS))}.",
            )
        )

    if th.format in {"jpg", "jpeg"} and not (2 <= th.quality <= 31):
        diags.append(
            Diagnostic(
                code="INVALID_JPEG_QUALITY",
                severity="error",
                field="thumbnail.quality",
                message=(
                    "JPEG qscale quality must be in [2, 31] (lower is higher quality), "
                    f"got {th.quality}."
                ),
            )
        )
    elif th.format == "webp" and not (0 <= th.quality <= 100):
        diags.append(
            Diagnostic(
                code="INVALID_WEBP_QUALITY",
                severity="error",
                field="thumbnail.quality",
                message=f"WebP quality must be in [0, 100], got {th.quality}.",
            )
        )

    if th.start is not None and parse_timestamp_seconds(th.start) is None:
        diags.append(
            Diagnostic(
                code="INVALID_TIMESTAMP",
                severity="error",
                field="thumbnail.start",
                message=f"Invalid start timestamp '{th.start}'.",
            )
        )


def _validate_preview_clip(profile: MediaProfile, diags: list[Diagnostic]) -> None:
    prev: PreviewConfig | None = profile.preview
    if prev is None:
        diags.append(
            Diagnostic(
                code="MISSING_PREVIEW_SECTION",
                severity="error",
                field="preview",
                message="Mode 'preview_clip' requires a 'preview' configuration section.",
            )
        )
        return

    if prev.format not in VALID_PREVIEW_FORMATS:
        diags.append(
            Diagnostic(
                code="INVALID_PREVIEW_FORMAT",
                severity="error",
                field="preview.format",
                message=f"Unsupported preview format '{prev.format}'.",
                suggestion="Use 'gif' or 'webp'.",
            )
        )

    if prev.start is not None and parse_timestamp_seconds(prev.start) is None:
        diags.append(
            Diagnostic(
                code="INVALID_TIMESTAMP",
                severity="error",
                field="preview.start",
                message=f"Invalid start timestamp '{prev.start}'.",
            )
        )

    if prev.duration <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_PREVIEW_DURATION",
                severity="error",
                field="preview.duration",
                message=f"Preview duration must be positive, got {prev.duration}.",
            )
        )
    elif prev.format == "gif" and prev.duration > 30.0:
        diags.append(
            Diagnostic(
                code="GIF_DURATION_LONG",
                severity="warning",
                field="preview.duration",
                message=(
                    f"GIF preview duration of {prev.duration:g}s will produce a very large file."
                ),
                suggestion="Keep GIF previews under 15-30s or switch format to 'webp'.",
            )
        )

    if prev.fps <= 0 or prev.fps > 60:
        diags.append(
            Diagnostic(
                code="INVALID_FPS",
                severity="error",
                field="preview.fps",
                message=f"Preview fps must be in (0, 60], got {prev.fps}.",
            )
        )
    elif prev.format == "gif" and prev.fps > 20:
        diags.append(
            Diagnostic(
                code="GIF_FPS_HIGH",
                severity="warning",
                field="preview.fps",
                message=(
                    f"GIF fps={prev.fps:g} exceeds 20 fps; GIF frame delays quantize to 10ms ticks."
                ),
                suggestion="Use 10-15 fps for smooth, compact GIFs.",
            )
        )

    if prev.width <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_DIMENSION",
                severity="error",
                field="preview.width",
                message=f"Preview width must be positive, got {prev.width}.",
            )
        )
    elif prev.width % 2 != 0:
        diags.append(
            Diagnostic(
                code="ODD_DIMENSION",
                severity="warning",
                field="preview.width",
                message=(
                    f"Preview width {prev.width} is odd; "
                    "even widths are preferred for clean scaling."
                ),
            )
        )

    if prev.height is not None and prev.height <= 0:
        diags.append(
            Diagnostic(
                code="INVALID_DIMENSION",
                severity="error",
                field="preview.height",
                message=f"Preview height must be positive, got {prev.height}.",
            )
        )

    if prev.loop < -1:
        diags.append(
            Diagnostic(
                code="INVALID_LOOP_COUNT",
                severity="error",
                field="preview.loop",
                message=f"Loop count must be >= -1 (0=infinite, -1=no loop), got {prev.loop}.",
            )
        )

    if prev.format == "gif":
        if not (2 <= prev.max_colors <= 256):
            diags.append(
                Diagnostic(
                    code="INVALID_MAX_COLORS",
                    severity="error",
                    field="preview.max_colors",
                    message=f"GIF max_colors must be in [2, 256], got {prev.max_colors}.",
                )
            )
        if prev.dither not in VALID_DITHERS:
            diags.append(
                Diagnostic(
                    code="INVALID_DITHER",
                    severity="error",
                    field="preview.dither",
                    message=f"Unknown paletteuse dither mode '{prev.dither}'.",
                    suggestion=f"Use one of: {', '.join(sorted(VALID_DITHERS))}.",
                )
            )
    elif prev.format == "webp":
        if not (0 <= prev.quality <= 100):
            diags.append(
                Diagnostic(
                    code="INVALID_WEBP_QUALITY",
                    severity="error",
                    field="preview.quality",
                    message=f"WebP quality must be in [0, 100], got {prev.quality}.",
                )
            )
        if not (0 <= prev.compression_level <= 6):
            diags.append(
                Diagnostic(
                    code="INVALID_WEBP_COMPRESSION",
                    severity="error",
                    field="preview.compression_level",
                    message=(
                        f"WebP compression_level must be in [0, 6], got {prev.compression_level}."
                    ),
                )
            )
