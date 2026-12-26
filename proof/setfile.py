"""Read and rewrite MT5 ``.set`` files without destroying their layout.

MT5 testers store inputs as ``Name=value`` lines (UTF-16LE in the HYDRA presets).
Only lines whose value actually changes are reconstructed. Group headers, blank
lines, line endings and the optional ``||start||step||stop||optimise`` suffix are
kept. The original byte encoding is reused when writing.
"""
from __future__ import annotations

import codecs
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping


class SetFileError(ValueError):
    """The file is not a usable MT5 input set."""


_INPUT_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def _detect_encoding(raw: bytes) -> str:
    if raw.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if raw.startswith(codecs.BOM_UTF16_LE) or raw.startswith(codecs.BOM_UTF16_BE):
        return "utf-16"
    if len(raw) >= 2 and raw[1] == 0:
        return "utf-16-le"
    if len(raw) >= 2 and raw[0] == 0:
        return "utf-16-be"
    return "utf-8"


def _split_rest(rest: str) -> tuple[str, str]:
    if "||" in rest:
        value, tail = rest.split("||", 1)
        return value.strip(), "||" + tail
    return rest.strip(), ""


@dataclass
class SetFile:
    path: Path
    text: str
    encoding: str
    inputs: OrderedDict[str, str]
    lines: list[str] = field(repr=False)
    index: dict[str, int] = field(repr=False)

    def render(self, values: Mapping[str, str]) -> str:
        """Return the text with the given input values replaced; other bytes stay put."""
        out = list(self.lines)
        for key, value in values.items():
            if key not in self.index:
                raise SetFileError(f"unknown input {key!r}")
            new_value = str(value)
            if any(ch in new_value for ch in ("\r", "\n", "\x00")):
                raise SetFileError(f"input {key!r} value must be a single line")
            if new_value == self.inputs[key]:
                continue
            i = self.index[key]
            line = out[i]
            body = line.rstrip("\r\n")
            eol = line[len(body):]
            match = _INPUT_RE.match(body)
            if not match:
                raise SetFileError(f"input line for {key!r} changed unexpectedly")
            rest = match.group(2)
            suffix = "||" + rest.split("||", 1)[1] if "||" in rest else ""
            out[i] = f"{key}={new_value}{suffix}{eol}"
        return "".join(out)

    def write(self, values: Mapping[str, str], path: Path | str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.render(values).encode(self.encoding))


def read_set(path: Path | str) -> SetFile:
    path = Path(path)
    raw = path.read_bytes()
    encoding = _detect_encoding(raw)
    try:
        text = raw.decode(encoding)
    except UnicodeError as exc:
        raise SetFileError(f"{path}: cannot decode as {encoding}: {exc}") from exc
    lines = text.splitlines(keepends=True)
    inputs: OrderedDict[str, str] = OrderedDict()
    index: dict[str, int] = {}
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        stripped = body.strip()
        if not stripped or stripped.startswith((";", "#")):
            continue
        match = _INPUT_RE.match(body)
        if not match:
            continue  # group header such as "[ 0 ]  TRADING MODE="
        key = match.group(1)
        if key in index:
            raise SetFileError(f"{path}: duplicate input {key!r}")
        value, _ = _split_rest(match.group(2))
        inputs[key] = value
        index[key] = i
    if not inputs:
        raise SetFileError(f"{path}: no Name=value inputs found")
    return SetFile(path=path, text=text, encoding=encoding, inputs=inputs,
                   lines=lines, index=index)
