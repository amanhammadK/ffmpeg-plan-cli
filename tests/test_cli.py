"""End-to-end CLI tests covering subcommands, output formats, stdin, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from ffmpeg_plan.cli import main


def test_cli_plan_preset_json_and_explain(capsys) -> None:
    code = main(["plan", "--preset", "web-mp4", "--json", "--explain"])
    assert code == 0
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["valid"] is True
    assert payload["mode"] == "web_mp4"
    assert len(payload["steps"]) == 1
    assert len(payload["steps"][0]["explanations"]) >= 8


def test_cli_plan_command_and_script_formats(capsys) -> None:
    code = main(["plan", "--preset", "lossless-trim", "--format", "command"])
    assert code == 0
    cmd_out = capsys.readouterr().out.strip()
    assert cmd_out.startswith("ffmpeg ")
    assert "-c copy" in cmd_out

    code_script = main(
        ["plan", "--preset", "loudness-norm", "--format", "script", "--shell", "powershell"]
    )
    assert code_script == 0
    script_out = capsys.readouterr().out
    assert "$ErrorActionPreference = 'Stop'" in script_out
    assert "# Step 1:" in script_out
    assert "# Step 2:" in script_out


def test_cli_validate_exit_codes_for_error_and_strict_warning(tmp_path: Path, capsys) -> None:
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(
        json.dumps(
            {
                "mode": "web_mp4",
                "input": "a.mp4",
                "output": "b.mp4",
                "video": {"codec": "libvpx-vp9", "height": 721},
            }
        ),
        encoding="utf-8",
    )
    assert main(["validate", str(bad_file), "--json"]) == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["valid"] is False
    assert bad_payload["error_count"] >= 2

    warn_file = tmp_path / "warn.json"
    warn_file.write_text(
        json.dumps(
            {
                "mode": "web_mp4",
                "input": "a.mp4",
                "output": "b.mp4",
                "video": {"codec": "libx264", "height": 720, "crf": 22, "faststart": False},
            }
        ),
        encoding="utf-8",
    )
    assert main(["validate", str(warn_file)]) == 0
    capsys.readouterr()
    assert main(["validate", str(warn_file), "--strict"]) == 1
    capsys.readouterr()


def test_cli_init_presets_and_explain_raw_command(tmp_path: Path, capsys) -> None:
    out_file = tmp_path / "hls.toml"
    assert main(["init", "hls-ladder", "--format", "toml", "--out", str(out_file)]) == 0
    assert out_file.exists()
    capsys.readouterr()

    assert main(["plan", str(out_file), "--explain"]) == 0
    plan_text = capsys.readouterr().out
    assert "Flag breakdown:" in plan_text
    assert "-var_stream_map" in plan_text

    assert main(["presets"]) == 0
    preset_list = capsys.readouterr().out
    assert "hls-ladder" in preset_list
    assert "preview-gif" in preset_list

    assert (
        main(
            [
                "explain",
                "--json",
                "--",
                "ffmpeg",
                "-i",
                "in.mp4",
                "-vf",
                "scale=-2:720",
                "-movflags",
                "+faststart",
                "out.mp4",
            ]
        )
        == 0
    )
    exp_json = json.loads(capsys.readouterr().out)
    assert any(item["flag"] == "-vf" for item in exp_json)


def test_cli_returns_exit_code_2_on_missing_or_malformed_file(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "does_not_exist.toml"
    assert main(["plan", str(missing)]) == 2
    assert "Error:" in capsys.readouterr().err

    broken = tmp_path / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    assert main(["validate", str(broken)]) == 2
    assert "Error:" in capsys.readouterr().err
