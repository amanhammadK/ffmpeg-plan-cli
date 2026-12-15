"""Typed domain models for declarative FFmpeg media profiles, validation, and command plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ProfileMode = Literal[
    "hls_ladder",
    "web_mp4",
    "lossless_trim",
    "loudness_norm",
    "thumbnail_strip",
    "preview_clip",
]

ShellDialect = Literal["posix", "powershell"]
Severity = Literal["error", "warning", "info"]

VALID_MODES: tuple[str, ...] = (
    "hls_ladder",
    "web_mp4",
    "lossless_trim",
    "loudness_norm",
    "thumbnail_strip",
    "preview_clip",
)


@dataclass(frozen=True)
class Rendition:
    """Single output variant in an adaptive bitrate HLS encoding ladder."""

    name: str
    height: int
    video_bitrate_kbps: int
    width: int | None = None
    maxrate_kbps: int | None = None
    bufsize_kbps: int | None = None
    audio_bitrate_kbps: int = 128
    fps: float | None = None
    profile: str | None = None
    level: str | None = None

    def effective_maxrate(self) -> int:
        if self.maxrate_kbps is not None:
            return self.maxrate_kbps
        return round(self.video_bitrate_kbps * 1.07)

    def effective_bufsize(self) -> int:
        if self.bufsize_kbps is not None:
            return self.bufsize_kbps
        return round(self.video_bitrate_kbps * 1.5)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "height": self.height,
            "video_bitrate_kbps": self.video_bitrate_kbps,
            "audio_bitrate_kbps": self.audio_bitrate_kbps,
        }
        if self.width is not None:
            data["width"] = self.width
        if self.maxrate_kbps is not None:
            data["maxrate_kbps"] = self.maxrate_kbps
        if self.bufsize_kbps is not None:
            data["bufsize_kbps"] = self.bufsize_kbps
        if self.fps is not None:
            data["fps"] = self.fps
        if self.profile is not None:
            data["profile"] = self.profile
        if self.level is not None:
            data["level"] = self.level
        return data


@dataclass(frozen=True)
class VideoConfig:
    """Video stream encoding and scaling parameters."""

    codec: str = "libx264"
    container: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    crf: int | None = None
    bitrate_kbps: int | None = None
    maxrate_kbps: int | None = None
    bufsize_kbps: int | None = None
    pixel_format: str = "yuv420p"
    preset: str | None = "medium"
    profile: str | None = None
    level: str | None = None
    gop_seconds: float | None = None
    keyint_min: int | None = None
    force_even_dimensions: bool = True
    faststart: bool = True
    scale_flags: str = "lanczos"
    deinterlace: bool = False


@dataclass(frozen=True)
class AudioConfig:
    """Audio stream encoding parameters."""

    codec: str = "aac"
    bitrate_kbps: int | None = 128
    sample_rate: int | None = 48000
    channels: int | None = 2
    copy: bool = False
    disable: bool = False


@dataclass(frozen=True)
class HLSConfig:
    """HLS adaptive bitrate ladder packaging and segment configuration."""

    segment_duration: float = 6.0
    playlist_type: str = "vod"
    master_playlist: str = "master.m3u8"
    variant_playlist_pattern: str = "stream_%v.m3u8"
    segment_pattern: str = "stream_%v_%03d.ts"
    hls_flags: tuple[str, ...] = ("independent_segments",)
    gop_seconds: float | None = 2.0
    fps: float = 30.0
    renditions: tuple[Rendition, ...] = ()


@dataclass(frozen=True)
class TrimConfig:
    """Lossless clip trim parameters."""

    start: str = "00:00:00"
    end: str | None = None
    duration: str | None = None
    stream_copy: bool = True
    accurate_seek: bool = False
    avoid_negative_ts: str = "make_zero"
    map_all_streams: bool = True


@dataclass(frozen=True)
class LoudnessConfig:
    """EBU R128 loudness normalization parameters."""

    target_i: float = -16.0
    target_tp: float = -1.5
    target_lra: float = 11.0
    two_pass: bool = False
    measured_i: float | None = None
    measured_tp: float | None = None
    measured_lra: float | None = None
    measured_thresh: float | None = None
    target_offset: float | None = None
    keep_video: bool = True


@dataclass(frozen=True)
class ThumbnailConfig:
    """Contact sheet / thumbnail strip sprite parameters."""

    interval_seconds: float = 10.0
    columns: int = 5
    rows: int = 4
    tile_width: int = 320
    tile_height: int | None = None
    format: str = "jpg"
    quality: int = 4
    start: str | None = None


@dataclass(frozen=True)
class PreviewConfig:
    """Animated GIF or WebP preview parameters."""

    format: str = "gif"
    start: str | None = "00:00:00"
    duration: float = 5.0
    fps: float = 12.0
    width: int = 480
    height: int | None = None
    loop: int = 0
    quality: int = 75
    compression_level: int = 4
    dither: str = "sierra2_4a"
    max_colors: int = 256


@dataclass(frozen=True)
class MediaProfile:
    """Complete declarative FFmpeg media profile."""

    name: str
    mode: ProfileMode
    input_path: str
    output_path: str
    overwrite: bool = True
    loglevel: str = "warning"
    video: VideoConfig = field(default_factory=VideoConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    hls: HLSConfig | None = None
    trim: TrimConfig | None = None
    loudness: LoudnessConfig | None = None
    thumbnail: ThumbnailConfig | None = None
    preview: PreviewConfig | None = None
    extra_input_args: tuple[str, ...] = ()
    extra_output_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class Diagnostic:
    """Single validation diagnostic produced during profile verification."""

    code: str
    severity: Severity
    field: str
    message: str
    suggestion: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "severity": self.severity,
            "field": self.field,
            "message": self.message,
        }
        if self.suggestion:
            payload["suggestion"] = self.suggestion
        return payload


@dataclass(frozen=True)
class ValidationReport:
    """Aggregated validation results for a media profile."""

    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == "error")

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == "warning")

    @property
    def infos(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.severity == "info")

    @property
    def valid(self) -> bool:
        return len(self.errors) == 0

    def is_passing(self, strict: bool = False) -> bool:
        if strict:
            return len(self.errors) == 0 and len(self.warnings) == 0
        return self.valid

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "info_count": len(self.infos),
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


@dataclass(frozen=True)
class FlagExplanation:
    """Human-readable explanation for a single FFmpeg CLI flag or token."""

    flag: str
    value: str | None
    category: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "flag": self.flag,
            "value": self.value,
            "category": self.category,
            "description": self.description,
        }


@dataclass(frozen=True)
class CommandStep:
    """Single executable FFmpeg command step within a generated pipeline."""

    step_number: int
    label: str
    argv: tuple[str, ...]
    shell_command: str
    explanations: tuple[FlagExplanation, ...] = ()
    filtergraph: str | None = None

    def to_dict(self, include_explanations: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "step_number": self.step_number,
            "label": self.label,
            "argv": list(self.argv),
            "shell_command": self.shell_command,
        }
        if self.filtergraph is not None:
            payload["filtergraph"] = self.filtergraph
        if include_explanations:
            payload["explanations"] = [e.to_dict() for e in self.explanations]
        return payload


@dataclass(frozen=True)
class ExecutionPlan:
    """Verified FFmpeg execution plan including steps, validation, and explanations."""

    profile_name: str
    mode: ProfileMode
    shell: ShellDialect
    steps: tuple[CommandStep, ...]
    validation: ValidationReport

    def to_dict(self, include_explanations: bool = False) -> dict[str, Any]:
        return {
            "profile_name": self.profile_name,
            "mode": self.mode,
            "shell": self.shell,
            "valid": self.validation.valid,
            "validation": self.validation.to_dict(),
            "steps": [
                step.to_dict(include_explanations=include_explanations) for step in self.steps
            ],
        }
