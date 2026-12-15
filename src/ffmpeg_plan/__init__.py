"""Declarative FFmpeg encoding-ladder and filtergraph planner and validator."""

from __future__ import annotations

__version__ = "0.1.0"

from .explainer import explain_argv, explain_filtergraph
from .formatter import render_explanations_text, render_plan, render_validation_text
from .loader import (
    ProfileLoadError,
    get_preset,
    list_presets,
    load_profile,
    load_profile_text,
    parse_profile_dict,
    serialize_preset,
)
from .models import (
    AudioConfig,
    CommandStep,
    Diagnostic,
    ExecutionPlan,
    FlagExplanation,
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
from .planner import build_plan, format_command, quote_arg
from .validator import validate_profile

__all__ = [
    "__version__",
    "AudioConfig",
    "CommandStep",
    "Diagnostic",
    "ExecutionPlan",
    "FlagExplanation",
    "HLSConfig",
    "LoudnessConfig",
    "MediaProfile",
    "PreviewConfig",
    "ProfileLoadError",
    "Rendition",
    "ThumbnailConfig",
    "TrimConfig",
    "ValidationReport",
    "VideoConfig",
    "build_plan",
    "explain_argv",
    "explain_filtergraph",
    "format_command",
    "get_preset",
    "list_presets",
    "load_profile",
    "load_profile_text",
    "parse_profile_dict",
    "quote_arg",
    "render_explanations_text",
    "render_plan",
    "render_validation_text",
    "serialize_preset",
    "validate_profile",
]
