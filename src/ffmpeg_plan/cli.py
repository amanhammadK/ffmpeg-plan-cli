"""Command-line interface for ffmpeg-plan."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from . import __version__
from .explainer import explain_argv
from .formatter import render_explanations_text, render_plan, render_validation_text
from .loader import (
    ProfileLoadError,
    get_preset,
    list_presets,
    load_profile,
    load_profile_text,
    serialize_preset,
)
from .models import MediaProfile, ShellDialect
from .planner import build_plan
from .validator import validate_profile


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ffmpeg-plan",
        description=(
            "Declarative FFmpeg encoding-ladder and filtergraph planner/validator "
            "generating verified shell commands with bitrate, GOP, and codec checks."
        ),
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="subcommand", metavar="<command>")

    # plan
    p_plan = subparsers.add_parser(
        "plan",
        help="Validate a JSON/TOML media profile and emit verified FFmpeg command(s).",
    )
    p_plan.add_argument(
        "profile",
        nargs="?",
        help="Path to JSON/TOML profile file, or '-' to read from stdin.",
    )
    p_plan.add_argument(
        "--preset",
        choices=list_presets(),
        help="Plan directly from a built-in preset instead of a file.",
    )
    p_plan.add_argument(
        "--profile-format",
        choices=("json", "toml"),
        default=None,
        help="Explicitly specify profile format when reading from stdin.",
    )
    p_plan.add_argument("--input", dest="input_override", help="Override profile input path.")
    p_plan.add_argument("--output", dest="output_override", help="Override profile output path.")
    p_plan.add_argument(
        "--shell",
        choices=("posix", "powershell"),
        default="posix",
        help="Shell quoting dialect for generated commands (default: posix).",
    )
    p_plan.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "command", "json", "script"),
        default="text",
        help="Output format (default: text).",
    )
    p_plan.add_argument(
        "--json",
        action="store_true",
        help="Shortcut for --format json.",
    )
    p_plan.add_argument(
        "--multiline",
        action="store_true",
        help="Format generated commands across multiple indented continuation lines.",
    )
    p_plan.add_argument(
        "--explain",
        action="store_true",
        help="Include a flag-by-flag breakdown of every generated FFmpeg option.",
    )
    p_plan.add_argument(
        "--strict",
        action="store_true",
        help="Treat validation warnings as failures (exit code 1).",
    )

    # validate
    p_val = subparsers.add_parser(
        "validate",
        help="Validate a JSON/TOML media profile without printing commands.",
    )
    p_val.add_argument(
        "profile",
        nargs="?",
        help="Path to JSON/TOML profile file, or '-' to read from stdin.",
    )
    p_val.add_argument(
        "--preset",
        choices=list_presets(),
        help="Validate a built-in preset.",
    )
    p_val.add_argument(
        "--profile-format",
        choices=("json", "toml"),
        default=None,
        help="Explicitly specify profile format when reading from stdin.",
    )
    p_val.add_argument("--json", action="store_true", help="Emit validation diagnostics as JSON.")
    p_val.add_argument(
        "--strict",
        action="store_true",
        help="Fail with exit code 1 if any warning is reported.",
    )

    # presets
    p_presets = subparsers.add_parser(
        "presets",
        help="List built-in starter media profiles or inspect a preset definition.",
    )
    p_presets.add_argument(
        "--show",
        choices=list_presets(),
        help="Print a specific preset definition.",
    )
    p_presets.add_argument(
        "--format",
        dest="preset_format",
        choices=("toml", "json"),
        default="toml",
        help="Serialization format for --show (default: toml).",
    )

    # init
    p_init = subparsers.add_parser(
        "init",
        help="Generate a starter JSON or TOML profile from a built-in preset.",
    )
    p_init.add_argument("preset", choices=list_presets(), help="Built-in preset name.")
    p_init.add_argument(
        "--format",
        dest="init_format",
        choices=("toml", "json"),
        default="toml",
        help="Output profile format (default: toml).",
    )
    p_init.add_argument(
        "--out",
        dest="out_path",
        help="Write generated profile to this file instead of stdout.",
    )

    # explain
    p_exp = subparsers.add_parser(
        "explain",
        help="Explain an FFmpeg command flag-by-flag (pass tokens after '--' or a --cmd string).",
    )
    p_exp.add_argument(
        "--cmd",
        help="Quoted FFmpeg command string to tokenize and explain.",
    )
    p_exp.add_argument(
        "--json",
        action="store_true",
        help="Emit flag breakdown as JSON.",
    )
    p_exp.add_argument(
        "tokens",
        nargs=argparse.REMAINDER,
        help="Raw FFmpeg argv tokens (prefix with '--' before flags like -i).",
    )

    return parser


def _load_profile_from_args(args: argparse.Namespace) -> MediaProfile:
    input_override = getattr(args, "input_override", None)
    output_override = getattr(args, "output_override", None)

    if args.preset and args.profile:
        raise ProfileLoadError("Specify either a profile path or --preset, not both.")
    if args.preset:
        profile = get_preset(args.preset)
        if input_override is not None or output_override is not None:
            from dataclasses import replace

            profile = replace(
                profile,
                input_path=input_override or profile.input_path,
                output_path=output_override or profile.output_path,
            )
        return profile

    if not args.profile:
        raise ProfileLoadError("Provide a profile file path, '-' for stdin, or --preset <name>.")

    if args.profile == "-":
        raw = sys.stdin.read()
        return load_profile_text(
            raw,
            fmt=args.profile_format,
            default_name="stdin-profile",
            input_override=input_override,
            output_override=output_override,
        )

    return load_profile(
        args.profile,
        input_override=input_override,
        output_override=output_override,
    )


def _cmd_plan(args: argparse.Namespace) -> int:
    profile = _load_profile_from_args(args)
    shell = cast(ShellDialect, args.shell)
    out_fmt = "json" if args.json else args.output_format

    plan = build_plan(
        profile,
        shell=shell,
        multiline=args.multiline,
        include_explanations=args.explain or out_fmt == "json",
    )

    passing = plan.validation.is_passing(strict=args.strict)
    if out_fmt == "command" and not passing:
        print(render_validation_text(plan.validation), file=sys.stderr)
        return 1

    print(render_plan(plan, output_format=out_fmt, explain=args.explain))
    return 0 if passing else 1


def _cmd_validate(args: argparse.Namespace) -> int:
    profile = _load_profile_from_args(args)
    report = validate_profile(profile)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(f"Profile: {profile.name} (mode: {profile.mode})")
        print(render_validation_text(report))
    return 0 if report.is_passing(strict=args.strict) else 1


def _cmd_presets(args: argparse.Namespace) -> int:
    if args.show:
        print(serialize_preset(args.show, fmt=args.preset_format), end="")
        return 0

    for name in list_presets():
        preset = get_preset(name)
        print(f"{name:<18}  mode={preset.mode:<16}  {preset.name}")
    return 0


def _cmd_init(args: argparse.Namespace) -> int:
    content = serialize_preset(args.preset, fmt=args.init_format)
    if args.out_path:
        dest = Path(args.out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        print(f"Wrote {args.preset} ({args.init_format}) profile to {dest}")
    else:
        print(content, end="")
    return 0


def _cmd_explain(args: argparse.Namespace) -> int:
    tokens = list(args.tokens)
    if tokens and tokens[0] == "--":
        tokens = tokens[1:]

    if args.cmd and tokens:
        raise ProfileLoadError("Provide either --cmd or raw tokens after '--', not both.")
    if args.cmd:
        try:
            tokens = shlex.split(args.cmd)
        except ValueError as exc:
            raise ProfileLoadError(f"Failed to parse --cmd string: {exc}") from exc
    if not tokens:
        raise ProfileLoadError(
            "No FFmpeg arguments provided. Example: ffmpeg-plan explain -- ffmpeg -i in.mp4 out.mp4"
        )

    explanations = explain_argv(tokens)
    if args.json:
        print(json.dumps([e.to_dict() for e in explanations], indent=2))
    else:
        print(render_explanations_text(explanations))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.subcommand:
        parser.print_help()
        return 0

    try:
        if args.subcommand == "plan":
            return _cmd_plan(args)
        if args.subcommand == "validate":
            return _cmd_validate(args)
        if args.subcommand == "presets":
            return _cmd_presets(args)
        if args.subcommand == "init":
            return _cmd_init(args)
        if args.subcommand == "explain":
            return _cmd_explain(args)
    except ProfileLoadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"I/O error: {exc}", file=sys.stderr)
        return 2

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
