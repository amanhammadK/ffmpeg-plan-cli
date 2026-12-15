"""Deterministic FFmpeg command pipeline and filtergraph builder."""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence

from .explainer import explain_argv
from .models import (
    CommandStep,
    ExecutionPlan,
    MediaProfile,
    ShellDialect,
)
from .validator import infer_container, validate_profile

_PS_SAFE_RE = re.compile(r"^[A-Za-z0-9_./:=+-]+$")


def quote_arg(token: str, shell: ShellDialect = "posix") -> str:
    """Safely quote a single CLI argument for the target shell dialect."""
    if shell == "posix":
        return shlex.quote(token)
    if shell == "powershell":
        if token and _PS_SAFE_RE.match(token):
            return token
        escaped = token.replace("'", "''")
        return f"'{escaped}'"
    raise ValueError(f"Unsupported shell dialect '{shell}'")


def format_command(
    argv: Sequence[str],
    *,
    shell: ShellDialect = "posix",
    multiline: bool = False,
) -> str:
    """Format an argv sequence into a shell-escaped command string."""
    quoted = [quote_arg(tok, shell=shell) for tok in argv]
    if not multiline:
        return " ".join(quoted)

    continuation = " `" if shell == "powershell" else " \\"
    lines: list[str] = []
    idx = 0
    if quoted:
        lines.append(quoted[0])
        idx = 1

    while idx < len(quoted):
        tok = argv[idx]
        q_tok = quoted[idx]
        is_value_flag = tok.startswith("-") and tok not in {
            "-y",
            "-n",
            "-hide_banner",
            "-an",
            "-vn",
            "-sn",
            "-dn",
        }
        if is_value_flag and idx + 1 < len(quoted) and not argv[idx + 1].startswith("-"):
            lines.append(f"  {q_tok} {quoted[idx + 1]}")
            idx += 2
            continue
        lines.append(f"  {q_tok}")
        idx += 1

    return f"{continuation}\n".join(lines)


def build_plan(
    profile: MediaProfile,
    *,
    shell: ShellDialect = "posix",
    multiline: bool = False,
    include_explanations: bool = True,
) -> ExecutionPlan:
    """Validate a MediaProfile and synthesize verified FFmpeg command step(s)."""
    validation = validate_profile(profile)

    steps: list[CommandStep] = []
    if profile.mode == "web_mp4":
        steps = _build_web_video(profile, shell=shell, multiline=multiline)
    elif profile.mode == "hls_ladder":
        steps = _build_hls_ladder(profile, shell=shell, multiline=multiline)
    elif profile.mode == "lossless_trim":
        steps = _build_lossless_trim(profile, shell=shell, multiline=multiline)
    elif profile.mode == "loudness_norm":
        steps = _build_loudness_norm(profile, shell=shell, multiline=multiline)
    elif profile.mode == "thumbnail_strip":
        steps = _build_thumbnail_strip(profile, shell=shell, multiline=multiline)
    elif profile.mode == "preview_clip":
        steps = _build_preview_clip(profile, shell=shell, multiline=multiline)

    if include_explanations:
        steps = [
            CommandStep(
                step_number=s.step_number,
                label=s.label,
                argv=s.argv,
                shell_command=s.shell_command,
                explanations=explain_argv(s.argv),
                filtergraph=s.filtergraph,
            )
            for s in steps
        ]

    return ExecutionPlan(
        profile_name=profile.name,
        mode=profile.mode,
        shell=shell,
        steps=tuple(steps),
        validation=validation,
    )


def _base_prefix(profile: MediaProfile) -> list[str]:
    argv = ["ffmpeg", "-hide_banner", "-loglevel", profile.loglevel]
    argv.append("-y" if profile.overwrite else "-n")
    return argv


def _scale_expression(
    width: int | None,
    height: int | None,
    *,
    force_even: bool,
    flags: str = "lanczos",
) -> str | None:
    if width is None and height is None:
        return None
    auto = "-2" if force_even else "-1"
    w_expr = str(width) if width is not None else auto
    h_expr = str(height) if height is not None else auto
    expr = f"scale={w_expr}:{h_expr}"
    if flags and flags != "default":
        expr = f"{expr}:flags={flags}"
    return expr


def _fmt_num(val: float) -> str:
    if float(val).is_integer():
        return str(int(val))
    return f"{val:g}"


def _join_hls_path(base_dir: str, pattern: str) -> str:
    cleaned = base_dir.rstrip("/\\")
    if not cleaned or cleaned == ".":
        return pattern
    return f"{cleaned.replace(chr(92), '/')}/{pattern.lstrip('/')}"


def _build_web_video(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    v = profile.video
    a = profile.audio
    container = infer_container(profile)
    argv = _base_prefix(profile)
    argv.extend(profile.extra_input_args)
    argv.extend(["-i", profile.input_path])

    filters: list[str] = []
    if v.deinterlace:
        filters.append("yadif")
    scale_expr = _scale_expression(
        v.width,
        v.height,
        force_even=v.force_even_dimensions,
        flags=v.scale_flags,
    )
    if scale_expr:
        filters.append(scale_expr)

    filtergraph = ",".join(filters) if filters else None
    if filtergraph:
        argv.extend(["-vf", filtergraph])

    argv.extend(["-c:v", v.codec])
    if v.preset and v.codec.lower() in {"libx264", "libx265", "libsvtav1"}:
        argv.extend(["-preset", v.preset])
    if v.profile:
        argv.extend(["-profile:v", v.profile])
    if v.level:
        argv.extend(["-level:v", v.level])
    if v.pixel_format and v.codec.lower() != "copy":
        argv.extend(["-pix_fmt", v.pixel_format])
    if v.fps is not None:
        argv.extend(["-r", _fmt_num(v.fps)])

    if v.gop_seconds is not None and v.gop_seconds > 0:
        fps = v.fps if v.fps and v.fps > 0 else 30.0
        gop_frames = max(1, round(fps * v.gop_seconds))
        argv.extend(["-g", str(gop_frames)])
        keyint = v.keyint_min if v.keyint_min is not None else gop_frames
        argv.extend(["-keyint_min", str(keyint)])

    if v.crf is not None:
        argv.extend(["-crf", str(v.crf)])
    if v.bitrate_kbps is not None:
        argv.extend(["-b:v", "0" if v.bitrate_kbps == 0 else f"{v.bitrate_kbps}k"])
    if v.maxrate_kbps is not None:
        argv.extend(["-maxrate", f"{v.maxrate_kbps}k"])
    if v.bufsize_kbps is not None:
        argv.extend(["-bufsize", f"{v.bufsize_kbps}k"])

    if v.codec.lower() in {"libx265", "hevc"} and container in {"mp4", "m4v", "mov"}:
        argv.extend(["-tag:v", "hvc1"])

    if a.disable:
        argv.append("-an")
    elif a.copy:
        argv.extend(["-c:a", "copy"])
    else:
        argv.extend(["-c:a", a.codec])
        if a.bitrate_kbps is not None:
            argv.extend(["-b:a", f"{a.bitrate_kbps}k"])
        if a.sample_rate is not None:
            argv.extend(["-ar", str(a.sample_rate)])
        if a.channels is not None:
            argv.extend(["-ac", str(a.channels)])

    if v.faststart and container in {"mp4", "m4v", "mov"}:
        argv.extend(["-movflags", "+faststart"])

    argv.extend(profile.extra_output_args)
    argv.append(profile.output_path)

    return [
        CommandStep(
            step_number=1,
            label=f"Encode web {container.upper()} output",
            argv=tuple(argv),
            shell_command=format_command(argv, shell=shell, multiline=multiline),
            filtergraph=filtergraph,
        )
    ]


def _build_hls_ladder(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    hls = profile.hls
    if hls is None or not hls.renditions:
        return []

    v = profile.video
    a = profile.audio
    argv = _base_prefix(profile)
    argv.extend(profile.extra_input_args)
    argv.extend(["-i", profile.input_path])

    # Build multi-rendition filter_complex
    n = len(hls.renditions)
    graph_parts: list[str] = []
    if n == 1:
        r0 = hls.renditions[0]
        chain = []
        if v.deinterlace:
            chain.append("yadif")
        scale0 = _scale_expression(
            r0.width, r0.height, force_even=v.force_even_dimensions, flags=v.scale_flags
        )
        if scale0:
            chain.append(scale0)
        graph_parts.append(f"[0:v]{','.join(chain)}[v0out]")
    else:
        split_labels = "".join(f"[v{i}]" for i in range(n))
        pre = "yadif," if v.deinterlace else ""
        graph_parts.append(f"[0:v]{pre}split={n}{split_labels}")
        for i, r in enumerate(hls.renditions):
            scale_expr = _scale_expression(
                r.width, r.height, force_even=v.force_even_dimensions, flags=v.scale_flags
            )
            graph_parts.append(f"[v{i}]{scale_expr}[v{i}out]")

    filtergraph = ";".join(graph_parts)
    argv.extend(["-filter_complex", filtergraph])

    # Map streams and configure per-rendition encoding
    key_interval = hls.gop_seconds if hls.gop_seconds is not None else hls.segment_duration
    var_stream_entries: list[str] = []

    for i, r in enumerate(hls.renditions):
        argv.extend(["-map", f"[v{i}out]"])
        if not a.disable:
            argv.extend(["-map", "0:a:0"])

        r_fps = r.fps if r.fps is not None else hls.fps
        gop_frames = max(1, round(max(r_fps, 1.0) * max(key_interval, 0.1)))

        argv.extend([f"-c:v:{i}", v.codec])
        argv.extend([f"-b:v:{i}", f"{r.video_bitrate_kbps}k"])
        argv.extend([f"-maxrate:v:{i}", f"{r.effective_maxrate()}k"])
        argv.extend([f"-bufsize:v:{i}", f"{r.effective_bufsize()}k"])
        if r.profile or v.profile:
            argv.extend([f"-profile:v:{i}", r.profile or v.profile or "main"])
        if r.level or v.level:
            argv.extend([f"-level:v:{i}", r.level or v.level or ""])
        if r.fps is not None:
            argv.extend([f"-r:v:{i}", _fmt_num(r.fps)])
        argv.extend([f"-g:v:{i}", str(gop_frames)])
        argv.extend([f"-keyint_min:v:{i}", str(gop_frames)])
        argv.extend([f"-sc_threshold:v:{i}", "0"])

        if not a.disable:
            argv.extend([f"-c:a:{i}", a.codec])
            argv.extend([f"-b:a:{i}", f"{r.audio_bitrate_kbps}k"])
            var_stream_entries.append(f"v:{i},a:{i},name:{r.name}")
        else:
            var_stream_entries.append(f"v:{i},name:{r.name}")

    if v.preset and v.codec.lower() in {"libx264", "libx265"}:
        argv.extend(["-preset", v.preset])
    if v.pixel_format:
        argv.extend(["-pix_fmt", v.pixel_format])
    argv.extend(["-force_key_frames", f"expr:gte(t,n_forced*{_fmt_num(key_interval)})"])

    if not a.disable:
        if a.sample_rate is not None:
            argv.extend(["-ar", str(a.sample_rate)])
        if a.channels is not None:
            argv.extend(["-ac", str(a.channels)])

    argv.extend(["-f", "hls"])
    argv.extend(["-hls_time", _fmt_num(hls.segment_duration)])
    argv.extend(["-hls_playlist_type", hls.playlist_type])
    if hls.hls_flags:
        argv.extend(["-hls_flags", "+".join(hls.hls_flags)])
    argv.extend(["-hls_segment_filename", _join_hls_path(profile.output_path, hls.segment_pattern)])
    argv.extend(["-master_pl_name", hls.master_playlist])
    argv.extend(["-var_stream_map", " ".join(var_stream_entries)])
    argv.extend(profile.extra_output_args)
    argv.append(_join_hls_path(profile.output_path, hls.variant_playlist_pattern))

    return [
        CommandStep(
            step_number=1,
            label=f"Encode {n}-rendition HLS adaptive bitrate ladder",
            argv=tuple(argv),
            shell_command=format_command(argv, shell=shell, multiline=multiline),
            filtergraph=filtergraph,
        )
    ]


def _build_lossless_trim(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    trim = profile.trim
    if trim is None:
        return []

    container = infer_container(profile)
    argv = _base_prefix(profile)
    argv.extend(profile.extra_input_args)

    if not trim.accurate_seek:
        argv.extend(["-ss", trim.start])
        if trim.end is not None:
            argv.extend(["-to", trim.end])
        argv.extend(["-i", profile.input_path])
        if trim.duration is not None:
            argv.extend(["-t", trim.duration])
    else:
        argv.extend(["-i", profile.input_path])
        argv.extend(["-ss", trim.start])
        if trim.end is not None:
            argv.extend(["-to", trim.end])
        elif trim.duration is not None:
            argv.extend(["-t", trim.duration])

    if trim.map_all_streams:
        argv.extend(["-map", "0"])

    if trim.stream_copy:
        argv.extend(["-c", "copy"])
    else:
        argv.extend(["-c:v", profile.video.codec])
        if profile.video.crf is not None:
            argv.extend(["-crf", str(profile.video.crf)])
        if profile.video.pixel_format:
            argv.extend(["-pix_fmt", profile.video.pixel_format])
        if not profile.audio.disable:
            argv.extend(["-c:a", profile.audio.codec])
            if profile.audio.bitrate_kbps is not None:
                argv.extend(["-b:a", f"{profile.audio.bitrate_kbps}k"])
        else:
            argv.append("-an")

    if trim.avoid_negative_ts:
        argv.extend(["-avoid_negative_ts", trim.avoid_negative_ts])
    if container in {"mp4", "m4v", "mov"} and profile.video.faststart:
        argv.extend(["-movflags", "+faststart"])

    argv.extend(profile.extra_output_args)
    argv.append(profile.output_path)

    return [
        CommandStep(
            step_number=1,
            label="Lossless stream-copy clip trim"
            if trim.stream_copy
            else "Frame-accurate clip trim",
            argv=tuple(argv),
            shell_command=format_command(argv, shell=shell, multiline=multiline),
            filtergraph=None,
        )
    ]


def _build_loudness_norm(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    ln = profile.loudness
    if ln is None:
        return []

    a = profile.audio
    container = infer_container(profile)
    base_params = (
        f"I={_fmt_num(ln.target_i)}:TP={_fmt_num(ln.target_tp)}:LRA={_fmt_num(ln.target_lra)}"
    )

    if not ln.two_pass:
        af = f"loudnorm={base_params}"
        argv = _base_prefix(profile)
        argv.extend(profile.extra_input_args)
        argv.extend(["-i", profile.input_path])
        if ln.keep_video:
            argv.extend(["-c:v", "copy"])
        else:
            argv.append("-vn")
        argv.extend(["-af", af])
        argv.extend(["-c:a", a.codec])
        if a.bitrate_kbps is not None:
            argv.extend(["-b:a", f"{a.bitrate_kbps}k"])
        if a.sample_rate is not None:
            argv.extend(["-ar", str(a.sample_rate)])
        if a.channels is not None:
            argv.extend(["-ac", str(a.channels)])
        if container in {"mp4", "m4v", "mov"} and profile.video.faststart:
            argv.extend(["-movflags", "+faststart"])
        argv.extend(profile.extra_output_args)
        argv.append(profile.output_path)

        return [
            CommandStep(
                step_number=1,
                label="Single-pass EBU R128 loudness normalization",
                argv=tuple(argv),
                shell_command=format_command(argv, shell=shell, multiline=multiline),
                filtergraph=af,
            )
        ]

    # Two-pass loudness normalization
    null_sink = "NUL" if shell == "powershell" else "-"
    af_pass1 = f"loudnorm={base_params}:print_format=json"
    argv1 = ["ffmpeg", "-hide_banner", "-loglevel", "info"]
    argv1.extend(profile.extra_input_args)
    argv1.extend(["-i", profile.input_path, "-vn", "-af", af_pass1, "-f", "null", null_sink])

    has_measured = all(
        v is not None for v in (ln.measured_i, ln.measured_tp, ln.measured_lra, ln.measured_thresh)
    )
    if has_measured:
        m_i = _fmt_num(ln.measured_i or 0.0)
        m_tp = _fmt_num(ln.measured_tp or 0.0)
        m_lra = _fmt_num(ln.measured_lra or 0.0)
        m_thresh = _fmt_num(ln.measured_thresh or 0.0)
        extra_offset = (
            f":offset={_fmt_num(ln.target_offset)}" if ln.target_offset is not None else ""
        )
    else:
        m_i = "<measured_I>"
        m_tp = "<measured_TP>"
        m_lra = "<measured_LRA>"
        m_thresh = "<measured_thresh>"
        extra_offset = ":offset=<target_offset>"

    af_pass2 = (
        f"loudnorm={base_params}"
        f":measured_I={m_i}:measured_TP={m_tp}:measured_LRA={m_lra}"
        f":measured_thresh={m_thresh}{extra_offset}:linear=true:print_format=summary"
    )
    argv2 = _base_prefix(profile)
    argv2.extend(profile.extra_input_args)
    argv2.extend(["-i", profile.input_path])
    if ln.keep_video:
        argv2.extend(["-c:v", "copy"])
    else:
        argv2.append("-vn")
    argv2.extend(["-af", af_pass2])
    argv2.extend(["-c:a", a.codec])
    if a.bitrate_kbps is not None:
        argv2.extend(["-b:a", f"{a.bitrate_kbps}k"])
    if a.sample_rate is not None:
        argv2.extend(["-ar", str(a.sample_rate)])
    if a.channels is not None:
        argv2.extend(["-ac", str(a.channels)])
    if container in {"mp4", "m4v", "mov"} and profile.video.faststart:
        argv2.extend(["-movflags", "+faststart"])
    argv2.extend(profile.extra_output_args)
    argv2.append(profile.output_path)

    return [
        CommandStep(
            step_number=1,
            label="Pass 1: EBU R128 loudness analysis (JSON measurement)",
            argv=tuple(argv1),
            shell_command=format_command(argv1, shell=shell, multiline=multiline),
            filtergraph=af_pass1,
        ),
        CommandStep(
            step_number=2,
            label="Pass 2: Linear EBU R128 loudness normalization",
            argv=tuple(argv2),
            shell_command=format_command(argv2, shell=shell, multiline=multiline),
            filtergraph=af_pass2,
        ),
    ]


def _build_thumbnail_strip(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    th = profile.thumbnail
    if th is None:
        return []

    argv = _base_prefix(profile)
    argv.extend(profile.extra_input_args)
    if th.start is not None:
        argv.extend(["-ss", th.start])
    argv.extend(["-i", profile.input_path])

    scale_expr = _scale_expression(
        th.tile_width,
        th.tile_height,
        force_even=True,
        flags=profile.video.scale_flags,
    )
    fps_expr = f"fps=1/{_fmt_num(th.interval_seconds)}"
    tile_expr = f"tile={th.columns}x{th.rows}"
    filtergraph = f"{fps_expr},{scale_expr},{tile_expr}"

    argv.extend(["-vf", filtergraph, "-frames:v", "1", "-an"])
    if th.format in {"jpg", "jpeg"}:
        argv.extend(["-q:v", str(th.quality)])
    elif th.format == "webp":
        argv.extend(["-c:v", "libwebp", "-q:v", str(th.quality)])

    argv.extend(profile.extra_output_args)
    argv.append(profile.output_path)

    return [
        CommandStep(
            step_number=1,
            label=f"Generate {th.columns}x{th.rows} thumbnail sprite sheet ({th.format.upper()})",
            argv=tuple(argv),
            shell_command=format_command(argv, shell=shell, multiline=multiline),
            filtergraph=filtergraph,
        )
    ]


def _build_preview_clip(
    profile: MediaProfile, *, shell: ShellDialect, multiline: bool
) -> list[CommandStep]:
    prev = profile.preview
    if prev is None:
        return []

    argv = _base_prefix(profile)
    argv.extend(profile.extra_input_args)
    if prev.start is not None:
        argv.extend(["-ss", prev.start])
    argv.extend(["-t", _fmt_num(prev.duration)])
    argv.extend(["-i", profile.input_path])

    scale_expr = _scale_expression(
        prev.width,
        prev.height,
        force_even=True,
        flags=profile.video.scale_flags,
    )
    fps_expr = f"fps={_fmt_num(prev.fps)}"

    if prev.format == "gif":
        filtergraph = (
            f"{fps_expr},{scale_expr},split[s0][s1];"
            f"[s0]palettegen=max_colors={prev.max_colors}:stats_mode=diff[p];"
            f"[s1][p]paletteuse=dither={prev.dither}"
        )
        argv.extend(["-filter_complex", filtergraph, "-loop", str(prev.loop), "-an"])
        label = "Generate palette-optimized GIF preview"
    else:
        filtergraph = f"{fps_expr},{scale_expr}"
        argv.extend(
            [
                "-vf",
                filtergraph,
                "-c:v",
                "libwebp",
                "-lossless",
                "0",
                "-compression_level",
                str(prev.compression_level),
                "-q:v",
                str(prev.quality),
                "-loop",
                str(prev.loop),
                "-an",
            ]
        )
        label = "Generate animated WebP preview"

    argv.extend(profile.extra_output_args)
    argv.append(profile.output_path)

    return [
        CommandStep(
            step_number=1,
            label=label,
            argv=tuple(argv),
            shell_command=format_command(argv, shell=shell, multiline=multiline),
            filtergraph=filtergraph,
        )
    ]
