"""Tests for codec/container checks, even dimensions, HLS GOP alignment, and bitrate bounds."""

from __future__ import annotations

from ffmpeg_plan.loader import parse_profile_dict
from ffmpeg_plan.validator import parse_timestamp_seconds, validate_profile


def _codes(profile_dict: dict) -> set[str]:
    profile = parse_profile_dict(profile_dict)
    report = validate_profile(profile)
    return {d.code for d in report.diagnostics}


def test_codec_container_incompatibility_mp4_vp9_and_webm_h264() -> None:
    mp4_vp9 = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mov",
            "output": "out.mp4",
            "video": {"codec": "libvpx-vp9", "height": 720, "crf": 30},
            "audio": {"codec": "libvorbis", "bitrate_kbps": 128},
        }
    )
    assert "INCOMPATIBLE_VIDEO_CODEC" in mp4_vp9
    assert "INCOMPATIBLE_AUDIO_CODEC" in mp4_vp9

    webm_h264 = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mov",
            "output": "out.webm",
            "video": {"codec": "libx264", "container": "webm", "height": 720, "crf": 22},
            "audio": {"codec": "aac", "bitrate_kbps": 128},
        }
    )
    assert "INCOMPATIBLE_VIDEO_CODEC" in webm_h264
    assert "INCOMPATIBLE_AUDIO_CODEC" in webm_h264


def test_compatible_webm_vp9_opus_passes_cleanly() -> None:
    profile = parse_profile_dict(
        {
            "mode": "web_mp4",
            "input": "src.mov",
            "output": "out.webm",
            "video": {
                "codec": "libvpx-vp9",
                "container": "webm",
                "height": 720,
                "crf": 31,
                "bitrate_kbps": 0,
                "faststart": False,
            },
            "audio": {"codec": "libopus", "bitrate_kbps": 128},
        }
    )
    report = validate_profile(profile)
    assert report.is_passing(strict=True), report.diagnostics


def test_odd_dimensions_fail_for_yuv420p_and_unsafe_scaling_warns() -> None:
    odd_codes = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mp4",
            "output": "out.mp4",
            "video": {
                "codec": "libx264",
                "width": 1281,
                "height": 721,
                "pixel_format": "yuv420p",
            },
        }
    )
    assert "ODD_DIMENSION" in odd_codes

    unsafe_aspect = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mp4",
            "output": "out.mp4",
            "video": {
                "codec": "libx264",
                "height": 720,
                "pixel_format": "yuv420p",
                "force_even_dimensions": False,
            },
        }
    )
    assert "UNSAFE_ASPECT_SCALING" in unsafe_aspect


def test_hls_gop_alignment_and_ladder_checks() -> None:
    misaligned = _codes(
        {
            "mode": "hls_ladder",
            "input": "src.mp4",
            "output": "dist/hls",
            "hls": {
                "segment_duration": 6,
                "gop_seconds": 4,
                "fps": 30,
                "renditions": [
                    {"name": "1080p", "height": 1080, "video_bitrate_kbps": 5000},
                    {"name": "720p", "height": 720, "video_bitrate_kbps": 2800},
                ],
            },
        }
    )
    assert "HLS_GOP_MISALIGNED" in misaligned

    non_monotonic = _codes(
        {
            "mode": "hls_ladder",
            "input": "src.mp4",
            "output": "dist/hls",
            "hls": {
                "segment_duration": 6,
                "gop_seconds": 2,
                "fps": 30,
                "renditions": [
                    {"name": "1080p", "height": 1080, "video_bitrate_kbps": 2000},
                    {"name": "720p", "height": 720, "video_bitrate_kbps": 3000},
                ],
            },
        }
    )
    assert "NON_MONOTONIC_LADDER" in non_monotonic


def test_bitrate_sanity_bounds_and_vbv_rules() -> None:
    too_low = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mp4",
            "output": "out.mp4",
            "video": {
                "codec": "libx264",
                "height": 1080,
                "bitrate_kbps": 150,
                "maxrate_kbps": 120,
                "bufsize_kbps": 50,
            },
        }
    )
    assert "BITRATE_TOO_LOW" in too_low
    assert "MAXRATE_BELOW_BITRATE" in too_low
    assert "BUFSIZE_TOO_SMALL" in too_low

    too_high = _codes(
        {
            "mode": "web_mp4",
            "input": "src.mp4",
            "output": "out.mp4",
            "video": {
                "codec": "libx264",
                "height": 360,
                "bitrate_kbps": 50000,
                "crf": 99,
            },
            "audio": {"codec": "aac", "bitrate_kbps": 1024},
        }
    )
    assert "BITRATE_TOO_HIGH" in too_high
    assert "CRF_OUT_OF_RANGE" in too_high
    assert "AUDIO_BITRATE_OUT_OF_BOUNDS" in too_high


def test_trim_loudness_thumbnail_and_preview_validations() -> None:
    trim_bad = _codes(
        {
            "mode": "lossless_trim",
            "input": "in.mp4",
            "output": "out.mp4",
            "trim": {"start": "00:05:00", "end": "00:02:00", "duration": "10"},
        }
    )
    assert "CONFLICTING_TRIM_BOUNDS" in trim_bad
    assert "TRIM_END_BEFORE_START" in trim_bad

    loud_bad = _codes(
        {
            "mode": "loudness_norm",
            "input": "in.mp4",
            "output": "out.mp4",
            "loudness": {
                "target_i": -2.0,
                "target_tp": 1.0,
                "two_pass": True,
                "measured_i": -18.2,
            },
        }
    )
    assert "LOUDNESS_TARGET_I_OUT_OF_RANGE" in loud_bad
    assert "LOUDNESS_TARGET_TP_OUT_OF_RANGE" in loud_bad
    assert "PARTIAL_LOUDNORM_MEASUREMENTS" in loud_bad

    thumb_bad = _codes(
        {
            "mode": "thumbnail_strip",
            "input": "in.mp4",
            "output": "sprite.jpg",
            "thumbnail": {"interval_seconds": 0, "columns": 5, "rows": 4, "quality": 99},
        }
    )
    assert "INVALID_THUMBNAIL_INTERVAL" in thumb_bad
    assert "INVALID_JPEG_QUALITY" in thumb_bad

    gif_bad = _codes(
        {
            "mode": "preview_clip",
            "input": "in.mp4",
            "output": "demo.gif",
            "preview": {
                "format": "gif",
                "duration": 45,
                "fps": 25,
                "max_colors": 512,
                "dither": "invalid_dither",
            },
        }
    )
    assert "GIF_DURATION_LONG" in gif_bad
    assert "GIF_FPS_HIGH" in gif_bad
    assert "INVALID_MAX_COLORS" in gif_bad
    assert "INVALID_DITHER" in gif_bad


def test_timestamp_parser_valid_and_invalid() -> None:
    assert parse_timestamp_seconds("75.5") == 75.5
    assert parse_timestamp_seconds("01:30") == 90.0
    assert parse_timestamp_seconds("01:02:03.250") == 3723.25
    assert parse_timestamp_seconds("00:75:00") is None
    assert parse_timestamp_seconds("not-a-time") is None
