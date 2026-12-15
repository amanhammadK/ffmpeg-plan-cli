"""Tests for command generation, filtergraphs, shell quoting, and --explain breakdowns."""

from __future__ import annotations

import shlex

from ffmpeg_plan.explainer import explain_argv, explain_filtergraph
from ffmpeg_plan.loader import get_preset, parse_profile_dict
from ffmpeg_plan.planner import build_plan, quote_arg


def test_web_mp4_generates_even_scale_and_faststart() -> None:
    profile = parse_profile_dict(
        {
            "name": "web-720",
            "mode": "web_mp4",
            "input": "raw footage/interview 01.mov",
            "output": "dist/interview 720p.mp4",
            "video": {
                "codec": "libx264",
                "height": 720,
                "crf": 21,
                "maxrate_kbps": 3500,
                "bufsize_kbps": 7000,
                "pixel_format": "yuv420p",
                "faststart": True,
            },
            "audio": {"codec": "aac", "bitrate_kbps": 128},
        }
    )
    plan = build_plan(profile, shell="posix")
    assert plan.validation.valid
    assert len(plan.steps) == 1
    step = plan.steps[0]
    assert step.filtergraph == "scale=-2:720:flags=lanczos"
    assert "-movflags" in step.argv
    assert "+faststart" in step.argv

    # Verify POSIX shell escaping round-trips identically to argv
    reparsed = shlex.split(step.shell_command)
    assert reparsed == list(step.argv)


def test_hls_ladder_builds_split_filtergraph_gop_and_var_stream_map() -> None:
    profile = get_preset("hls-ladder")
    plan = build_plan(profile, shell="posix")
    assert plan.validation.valid
    step = plan.steps[0]
    assert step.filtergraph is not None
    assert "[0:v]split=3[v0][v1][v2]" in step.filtergraph
    assert "[v0]scale=-2:1080:flags=lanczos[v0out]" in step.filtergraph
    assert "[v1]scale=-2:720:flags=lanczos[v1out]" in step.filtergraph
    assert "[v2]scale=-2:480:flags=lanczos[v2out]" in step.filtergraph

    argv = list(step.argv)
    assert "-g:v:0" in argv and argv[argv.index("-g:v:0") + 1] == "60"
    assert "-sc_threshold:v:0" in argv and argv[argv.index("-sc_threshold:v:0") + 1] == "0"
    assert "-hls_time" in argv and argv[argv.index("-hls_time") + 1] == "6"
    assert "-master_pl_name" in argv and argv[argv.index("-master_pl_name") + 1] == "master.m3u8"
    assert (
        argv[argv.index("-var_stream_map") + 1]
        == "v:0,a:0,name:1080p v:1,a:1,name:720p v:2,a:2,name:480p"
    )


def test_lossless_trim_input_seeking_and_stream_copy() -> None:
    profile = get_preset("lossless-trim")
    plan = build_plan(profile)
    assert plan.validation.valid
    argv = list(plan.steps[0].argv)
    ss_idx = argv.index("-ss")
    to_idx = argv.index("-to")
    i_idx = argv.index("-i")
    assert ss_idx < i_idx and to_idx < i_idx
    assert "-c" in argv and argv[argv.index("-c") + 1] == "copy"
    assert "-avoid_negative_ts" in argv


def test_loudness_norm_two_pass_and_measured_values() -> None:
    profile = get_preset("loudness-norm")
    plan = build_plan(profile, shell="posix")
    assert plan.validation.valid
    assert len(plan.steps) == 2
    assert "print_format=json" in (plan.steps[0].filtergraph or "")
    assert "linear=true" in (plan.steps[1].filtergraph or "")
    assert plan.steps[0].argv[-1] == "-"

    ps_plan = build_plan(profile, shell="powershell")
    assert ps_plan.steps[0].argv[-1] == "NUL"

    measured_profile = parse_profile_dict(
        {
            "mode": "loudness_norm",
            "input": "raw.mp4",
            "output": "norm.mp4",
            "loudness": {
                "target_i": -16,
                "target_tp": -1.5,
                "target_lra": 11,
                "two_pass": True,
                "measured_i": -21.4,
                "measured_tp": -4.2,
                "measured_lra": 7.5,
                "measured_thresh": -31.8,
                "target_offset": 0.4,
            },
        }
    )
    measured_plan = build_plan(measured_profile)
    assert (
        "measured_I=-21.4:measured_TP=-4.2:measured_LRA=7.5:measured_thresh=-31.8:offset=0.4"
        in (measured_plan.steps[1].filtergraph or "")
    )


def test_thumbnail_strip_and_preview_gif_and_webp() -> None:
    thumb_plan = build_plan(get_preset("thumbnail-strip"))
    assert thumb_plan.validation.valid
    assert thumb_plan.steps[0].filtergraph == "fps=1/15,scale=320:-2:flags=lanczos,tile=5x4"
    assert "-frames:v" in thumb_plan.steps[0].argv

    gif_plan = build_plan(get_preset("preview-gif"))
    assert gif_plan.validation.valid
    assert "palettegen=max_colors=256:stats_mode=diff[p]" in (gif_plan.steps[0].filtergraph or "")
    assert "paletteuse=dither=sierra2_4a" in (gif_plan.steps[0].filtergraph or "")

    webp_plan = build_plan(get_preset("preview-webp"))
    assert webp_plan.validation.valid
    assert "libwebp" in webp_plan.steps[0].argv


def test_powershell_quoting_escapes_spaces_and_single_quotes() -> None:
    assert quote_arg("simple_file.mp4", shell="powershell") == "simple_file.mp4"
    assert quote_arg("clip with space.mp4", shell="powershell") == "'clip with space.mp4'"
    assert quote_arg("o'reilly.mp4", shell="powershell") == "'o''reilly.mp4'"


def test_explainer_breaks_down_flags_and_filtergraph() -> None:
    plan = build_plan(get_preset("web-mp4"), include_explanations=True)
    explanations = plan.steps[0].explanations
    flags = {e.flag: e for e in explanations}
    assert "-vf" in flags
    assert "even width (-2)" in flags["-vf"].description
    assert "-movflags" in flags
    assert "moov atom" in flags["-movflags"].description

    raw_explanations = explain_argv(
        ["ffmpeg", "-ss", "00:00:10", "-i", "in.mp4", "-g", "60", "-c:v", "libx264", "out.mp4"]
    )
    assert any(e.flag == "-ss" and "input-seek" in e.description for e in raw_explanations)
    assert any(e.flag == "-g" and "60 frames" in e.description for e in raw_explanations)
    assert "palette" in explain_filtergraph("fps=12,scale=480:-2,split[a][b];[a]palettegen[p]")
