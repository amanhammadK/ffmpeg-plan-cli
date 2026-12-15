"""Tests for JSON/TOML loading, pure-Python TOML fallback, and built-in presets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ffmpeg_plan.loader import (
    ProfileLoadError,
    get_preset,
    list_presets,
    load_profile,
    load_profile_text,
    serialize_preset,
)
from ffmpeg_plan.toml_parser import TOMLDecodeError, parse_toml_fallback
from ffmpeg_plan.validator import validate_profile


def test_all_builtin_presets_roundtrip_json_and_toml_and_validate() -> None:
    presets = list_presets()
    assert len(presets) >= 7
    for name in presets:
        profile = get_preset(name)
        report = validate_profile(profile)
        assert report.valid, f"Preset {name} failed validation: {report.errors}"

        # Round-trip TOML through both stdlib/loader and fallback parser
        toml_text = serialize_preset(name, fmt="toml")
        loaded_toml = load_profile_text(toml_text, fmt="toml")
        assert loaded_toml == profile

        fallback_dict = parse_toml_fallback(toml_text)
        assert fallback_dict["mode"] == profile.mode

        # Round-trip JSON
        json_text = serialize_preset(name, fmt="json")
        loaded_json = load_profile_text(json_text, fmt="json")
        assert loaded_json == profile


def test_toml_fallback_handles_nested_tables_arrays_escapes_and_comments() -> None:
    doc = """
    # Media profile comment
    name = "quoted \\"demo\\""
    mode = 'hls_ladder'
    input = "clips/my clip.mov"
    output = "dist/hls"
    overwrite = true
    extra_input_args = [
      "-threads",
      "4",
    ]

    [video]
    codec = "libx264"
    preset = "fast"

    [hls]
    segment_duration = 6
    gop_seconds = 2.0
    fps = 30

    [[hls.renditions]]
    name = "720p"
    height = 720
    video_bitrate_kbps = 2800

    [[hls.renditions]]
    name = "480p"
    height = 480
    video_bitrate_kbps = 1400
    """
    parsed = parse_toml_fallback(doc)
    assert parsed["name"] == 'quoted "demo"'
    assert parsed["mode"] == "hls_ladder"
    assert parsed["overwrite"] is True
    assert parsed["extra_input_args"] == ["-threads", "4"]
    assert parsed["hls"]["gop_seconds"] == 2.0
    assert len(parsed["hls"]["renditions"]) == 2
    assert parsed["hls"]["renditions"][0]["height"] == 720


def test_toml_fallback_rejects_malformed_syntax() -> None:
    with pytest.raises(TOMLDecodeError):
        parse_toml_fallback("[unclosed")
    with pytest.raises(TOMLDecodeError):
        parse_toml_fallback("not_an_assignment")
    with pytest.raises(TOMLDecodeError):
        parse_toml_fallback('key = "unterminated')


def test_load_profile_from_disk_and_overrides(tmp_path: Path) -> None:
    cfg = tmp_path / "web.json"
    cfg.write_text(
        json.dumps(
            {
                "mode": "web_mp4",
                "input": "in.mov",
                "output": "out.mp4",
                "video": {"codec": "libx264", "height": 720, "crf": 22},
            }
        ),
        encoding="utf-8",
    )
    profile = load_profile(cfg, input_override="override.mov", output_override="final.mp4")
    assert profile.name == "web"
    assert profile.input_path == "override.mov"
    assert profile.output_path == "final.mp4"
    assert profile.video.height == 720


def test_load_profile_rejects_unknown_keys_and_bad_types() -> None:
    with pytest.raises(ProfileLoadError, match="Unknown top-level"):
        load_profile_text('{"mode": "web_mp4", "input": "a.mp4", "output": "b.mp4", "bogus": 1}')

    with pytest.raises(ProfileLoadError, match="Invalid or missing 'mode'"):
        load_profile_text('{"mode": "magic_transcode", "input": "a.mp4", "output": "b.mp4"}')

    with pytest.raises(ProfileLoadError, match="must be an integer"):
        load_profile_text(
            '{"mode": "web_mp4", "input": "a.mp4", "output": "b.mp4", "video": {"height": "720p"}}'
        )
