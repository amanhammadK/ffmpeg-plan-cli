"""Stdlib-only TOML loader supporting Python 3.10+ without third-party dependencies.

Uses ``tomllib`` from the standard library on Python 3.11+ and provides a
focused pure-Python TOML 1.0 parser fallback for Python 3.10.
"""

from __future__ import annotations

import re
from typing import Any

try:
    import tomllib as _stdlib_tomllib
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10
    _stdlib_tomllib = None


class TOMLDecodeError(ValueError):
    """Raised when TOML input cannot be parsed."""


_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_INT_RE = re.compile(r"^[+-]?(?:0|[1-9](?:_?[0-9])*)$")
_FLOAT_RE = re.compile(
    r"^[+-]?(?:(?:0|[1-9](?:_?[0-9])*)\.[0-9](?:_?[0-9])*(?:[eE][+-]?[0-9](?:_?[0-9])*)?"
    r"|(?:0|[1-9](?:_?[0-9])*)[eE][+-]?[0-9](?:_?[0-9])*)$"
)


def loads(text: str) -> dict[str, Any]:
    """Parse a TOML document string into a nested dictionary."""
    if _stdlib_tomllib is not None:
        try:
            data = _stdlib_tomllib.loads(text)
        except Exception as exc:
            raise TOMLDecodeError(str(exc)) from exc
        if not isinstance(data, dict):
            raise TOMLDecodeError("TOML document root must be a table")
        return data
    return parse_toml_fallback(text)


def parse_toml_fallback(text: str) -> dict[str, Any]:
    """Pure-Python TOML parser for Python 3.10 compatibility.

    Supports tables (``[a.b]``), array-of-tables (``[[a.b]]``), dotted keys,
    basic and literal strings with escapes, integers, floats, booleans,
    single- and multi-line arrays, inline tables, and ``#`` comments.
    """
    root: dict[str, Any] = {}
    current_table: dict[str, Any] = root
    lines = text.splitlines()
    idx = 0
    total = len(lines)

    while idx < total:
        raw_line = _strip_comment(lines[idx]).strip()
        idx += 1
        if not raw_line:
            continue

        if raw_line.startswith("[["):
            if not raw_line.endswith("]]"):
                raise TOMLDecodeError(f"Line {idx}: unclosed array-of-tables header")
            header = raw_line[2:-2].strip()
            path = _parse_key_path(header, idx)
            current_table = _ensure_array_table(root, path, idx)
            continue

        if raw_line.startswith("["):
            if not raw_line.endswith("]"):
                raise TOMLDecodeError(f"Line {idx}: unclosed table header")
            header = raw_line[1:-1].strip()
            path = _parse_key_path(header, idx)
            current_table = _ensure_table(root, path, idx)
            continue

        eq_pos = _find_unquoted_char(raw_line, "=")
        if eq_pos == -1:
            raise TOMLDecodeError(f"Line {idx}: expected 'key = value'")

        key_part = raw_line[:eq_pos].strip()
        val_part = raw_line[eq_pos + 1 :].strip()
        if not key_part:
            raise TOMLDecodeError(f"Line {idx}: empty key before '='")

        # Handle multi-line arrays and inline tables.
        while _has_unclosed_delimiters(val_part):
            if idx >= total:
                raise TOMLDecodeError(f"Line {idx}: unclosed array or inline table")
            next_chunk = _strip_comment(lines[idx]).strip()
            idx += 1
            if next_chunk:
                val_part = f"{val_part} {next_chunk}"

        key_path = _parse_key_path(key_part, idx)
        value = _parse_value(val_part, idx)
        _assign_key_path(current_table, key_path, value, idx)

    return root


def _strip_comment(line: str) -> str:
    in_double = False
    in_single = False
    escaped = False
    for pos, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                return line[:pos]
    return line


def _find_unquoted_char(text: str, target: str) -> int:
    in_double = False
    in_single = False
    escaped = False
    depth_sq = 0
    depth_curly = 0
    for pos, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                depth_sq += 1
            elif ch == "]":
                depth_sq = max(0, depth_sq - 1)
            elif ch == "{":
                depth_curly += 1
            elif ch == "}":
                depth_curly = max(0, depth_curly - 1)
            elif ch == target and depth_sq == 0 and depth_curly == 0:
                return pos
    return -1


def _has_unclosed_delimiters(text: str) -> bool:
    in_double = False
    in_single = False
    escaped = False
    depth_sq = 0
    depth_curly = 0
    for ch in text:
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                depth_sq += 1
            elif ch == "]":
                depth_sq -= 1
            elif ch == "{":
                depth_curly += 1
            elif ch == "}":
                depth_curly -= 1
    return depth_sq > 0 or depth_curly > 0


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    start = 0
    in_double = False
    in_single = False
    escaped = False
    depth_sq = 0
    depth_curly = 0

    for pos, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                depth_sq += 1
            elif ch == "]":
                depth_sq -= 1
            elif ch == "{":
                depth_curly += 1
            elif ch == "}":
                depth_curly -= 1
            elif ch == sep and depth_sq == 0 and depth_curly == 0:
                parts.append(text[start:pos])
                start = pos + 1

    parts.append(text[start:])
    return parts


def _parse_key_path(raw: str, line_no: int) -> list[str]:
    if not raw:
        raise TOMLDecodeError(f"Line {line_no}: empty key")
    segments = _split_top_level(raw, ".")
    keys: list[str] = []
    for seg in segments:
        token = seg.strip()
        if not token:
            raise TOMLDecodeError(f"Line {line_no}: empty key segment in '{raw}'")
        if token.startswith('"') and token.endswith('"') and len(token) >= 2:
            keys.append(_unescape_basic_string(token[1:-1], line_no))
        elif token.startswith("'") and token.endswith("'") and len(token) >= 2:
            keys.append(token[1:-1])
        elif _BARE_KEY_RE.match(token):
            keys.append(token)
        else:
            raise TOMLDecodeError(f"Line {line_no}: invalid key '{token}'")
    return keys


def _ensure_table(root: dict[str, Any], path: list[str], line_no: int) -> dict[str, Any]:
    cursor: dict[str, Any] = root
    for segment in path:
        existing = cursor.get(segment)
        if existing is None:
            new_table: dict[str, Any] = {}
            cursor[segment] = new_table
            cursor = new_table
        elif isinstance(existing, dict):
            cursor = existing
        elif isinstance(existing, list) and existing and isinstance(existing[-1], dict):
            cursor = existing[-1]
        else:
            raise TOMLDecodeError(f"Line {line_no}: key '{segment}' is not a table")
    return cursor


def _ensure_array_table(root: dict[str, Any], path: list[str], line_no: int) -> dict[str, Any]:
    parent = _ensure_table(root, path[:-1], line_no) if len(path) > 1 else root
    leaf = path[-1]
    existing = parent.get(leaf)
    if existing is None:
        items: list[dict[str, Any]] = []
        parent[leaf] = items
    elif isinstance(existing, list):
        items = existing
    else:
        raise TOMLDecodeError(f"Line {line_no}: key '{leaf}' is not an array of tables")
    new_entry: dict[str, Any] = {}
    items.append(new_entry)
    return new_entry


def _assign_key_path(target: dict[str, Any], path: list[str], value: Any, line_no: int) -> None:
    cursor = target
    for segment in path[:-1]:
        existing = cursor.get(segment)
        if existing is None:
            sub: dict[str, Any] = {}
            cursor[segment] = sub
            cursor = sub
        elif isinstance(existing, dict):
            cursor = existing
        else:
            raise TOMLDecodeError(f"Line {line_no}: cannot descend into non-table '{segment}'")
    leaf = path[-1]
    if leaf in cursor:
        raise TOMLDecodeError(f"Line {line_no}: duplicate key '{leaf}'")
    cursor[leaf] = value


def _unescape_basic_string(raw: str, line_no: int) -> str:
    escapes = {
        "b": "\b",
        "t": "\t",
        "n": "\n",
        "f": "\f",
        "r": "\r",
        '"': '"',
        "\\": "\\",
    }
    out: list[str] = []
    i = 0
    length = len(raw)
    while i < length:
        ch = raw[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= length:
            raise TOMLDecodeError(f"Line {line_no}: trailing backslash in string")
        esc = raw[i]
        if esc in escapes:
            out.append(escapes[esc])
            i += 1
        elif esc == "u" and i + 4 < length:
            out.append(chr(int(raw[i + 1 : i + 5], 16)))
            i += 5
        elif esc == "U" and i + 8 < length:
            out.append(chr(int(raw[i + 1 : i + 9], 16)))
            i += 9
        else:
            raise TOMLDecodeError(f"Line {line_no}: unsupported escape '\\{esc}'")
    return "".join(out)


def _parse_value(raw: str, line_no: int) -> Any:
    val = raw.strip()
    if not val:
        raise TOMLDecodeError(f"Line {line_no}: missing value")

    if val == "true":
        return True
    if val == "false":
        return False

    if val.startswith('"'):
        if not val.endswith('"') or len(val) < 2:
            raise TOMLDecodeError(f"Line {line_no}: unterminated string literal")
        return _unescape_basic_string(val[1:-1], line_no)

    if val.startswith("'"):
        if not val.endswith("'") or len(val) < 2:
            raise TOMLDecodeError(f"Line {line_no}: unterminated literal string")
        return val[1:-1]

    if val.startswith("["):
        if not val.endswith("]"):
            raise TOMLDecodeError(f"Line {line_no}: unterminated array")
        inner = val[1:-1].strip()
        if not inner:
            return []
        items = _split_top_level(inner, ",")
        result = []
        for item in items:
            cleaned = item.strip()
            if not cleaned:
                continue
            result.append(_parse_value(cleaned, line_no))
        return result

    if val.startswith("{"):
        if not val.endswith("}"):
            raise TOMLDecodeError(f"Line {line_no}: unterminated inline table")
        inner = val[1:-1].strip()
        table: dict[str, Any] = {}
        if not inner:
            return table
        entries = _split_top_level(inner, ",")
        for entry in entries:
            cleaned = entry.strip()
            if not cleaned:
                continue
            eq = _find_unquoted_char(cleaned, "=")
            if eq == -1:
                raise TOMLDecodeError(f"Line {line_no}: invalid inline table entry '{cleaned}'")
            k_path = _parse_key_path(cleaned[:eq].strip(), line_no)
            v = _parse_value(cleaned[eq + 1 :].strip(), line_no)
            _assign_key_path(table, k_path, v, line_no)
        return table

    if _INT_RE.match(val):
        return int(val.replace("_", ""))

    if _FLOAT_RE.match(val):
        return float(val.replace("_", ""))

    raise TOMLDecodeError(f"Line {line_no}: unable to parse value '{val}'")
