"""Deterministic parameter-neighbour generator for the HYDRA HF preset.

The curated fields are inputs that are both *live* in the rebuilt HYDRA EA at
its HIGH FREQUENCY defaults and safe to move by a small relative amount. See
``proof/README.md`` for the source-level rationale and the excluded fields.

Run:
    python -m proof.generator --base-set <set> --count 49 --seed 20261226 \
        --out-dir <dir> [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from .setfile import SetFileError, read_set
from .util import atomic_write_json, sha256_file, utc_now


DEFAULT_SEED = 20261226
DEFAULT_COUNT = 49
LETTERS = "ABCDEFGHIJKL"


class GenerationError(ValueError):
    """The base set cannot be used with the curated HYDRA knob list."""


@dataclass(frozen=True)
class Knob:
    name: str
    kind: str  # "int" or "float"
    minimum: float
    maximum: float
    max_relative_delta: float
    decimals: int
    group: str


def _sizing_knobs() -> list[Knob]:
    knobs: list[Knob] = []
    for letter in LETTERS:
        knobs.append(Knob(f"InpBalanceRefGhost{letter}", "float", 100.0, 400.0, 0.20, 2,
                          "balance reference: lotMode 2 sizes as equity/BalanceRef x FixedLot"))
        knobs.append(Knob(f"InpFixedLotGhost{letter}", "float", 0.005, 0.02, 0.20, 5,
                          "sizing multiplier: active in lotMode 2 as FixedLot in the same formula"))
    return knobs


KNOBS: tuple[Knob, ...] = tuple(
    _sizing_knobs()
    + [
        Knob("InpMaxPositionsPerSide", "int", 2, 12, 0.20, 0, "concurrent open-position cap (SWB grid)"),
        Knob("InpMaxSpreadPoints", "int", 20, 200, 0.20, 0, "spread guard (negative-control candidate)"),
        Knob("InpNewsMinutesBefore", "int", 5, 120, 0.20, 0, "news shield window start offset"),
        Knob("InpNewsMinutesAfter", "int", 5, 120, 0.20, 0, "news shield window end offset"),
    ]
)
KNOB_BY_NAME = {knob.name: knob for knob in KNOBS}


def _format_value(knob: Knob, value: float) -> str:
    if knob.kind == "int":
        return str(int(round(value)))
    text = f"{value:.{knob.decimals}f}".rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    if "." not in text:
        text += ".0"
    return text


def _rounded(knob: Knob, value: float) -> float:
    if knob.kind == "int":
        return float(int(round(value)))
    return round(value, knob.decimals)


def _sample_value(knob: Knob, base: float, rng: random.Random) -> float:
    """Pick a non-base value inside bounds and within the relative-delta limit."""
    if base < knob.minimum or base > knob.maximum:
        raise GenerationError(
            f"{knob.name}: base {base} is outside the curated safe range "
            f"[{knob.minimum}, {knob.maximum}] - wrong preset for this knob list"
        )
    for _ in range(500):
        sign = rng.choice((-1.0, 1.0))
        magnitude = rng.uniform(0.05, knob.max_relative_delta)
        candidate = _rounded(knob, base * (1.0 + sign * magnitude))
        candidate = min(max(candidate, knob.minimum), knob.maximum)
        if candidate == base:
            continue
        if abs(candidate - base) / base > knob.max_relative_delta + 1e-12:
            continue
        return candidate
    raise GenerationError(f"{knob.name}: could not sample a bounded non-base value around {base}")


def _validate_base_inputs(base_inputs: Mapping[str, str]) -> dict[str, float]:
    bases: dict[str, float] = {}
    for knob in KNOBS:
        if knob.name not in base_inputs:
            raise GenerationError(f"base set is missing curated input {knob.name}")
        raw = base_inputs[knob.name].strip()
        try:
            number = float(raw)
        except ValueError as exc:
            raise GenerationError(f"{knob.name}: not numeric: {raw!r}") from exc
        if not math.isfinite(number) or number <= 0:
            raise GenerationError(f"{knob.name}: must be a finite positive number, got {raw!r}")
        if knob.kind == "int" and number != int(number):
            raise GenerationError(f"{knob.name}: expected an integer, got {raw!r}")
        if number < knob.minimum or number > knob.maximum:
            raise GenerationError(
                f"{knob.name}: base {number} outside curated safe range "
                f"[{knob.minimum}, {knob.maximum}] - only the HF preset is curated"
            )
        bases[knob.name] = number
    return bases


def _config_key(values: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    return tuple(sorted(values.items()))


def generate_variants(base_inputs: Mapping[str, str], *, count: int = DEFAULT_COUNT,
                      seed: int = DEFAULT_SEED) -> list[dict[str, Any]]:
    """Return exactly ``count`` configs: base first, then count-1 neighbours."""
    if count < 1:
        raise GenerationError("count must be at least 1")
    bases = _validate_base_inputs(base_inputs)
    base_values = dict(base_inputs)
    variants: list[dict[str, Any]] = [
        {"id": "base", "role": "base", "changed": [], "values": base_values}
    ]
    if count == 1:
        return variants

    seen = {_config_key(base_values)}
    # One shuffled deck guarantees every live knob is the primary lever of at
    # least one neighbour (48 neighbours, 28 knobs), while extras stay random.
    deck = list(range(len(KNOBS)))
    random.Random(f"{seed}:deck").shuffle(deck)
    for i in range(1, count):
        for attempt in range(2000):
            rng = random.Random(f"{seed}:v{i}:{attempt}")
            n_changes = rng.choices((1, 2, 3), weights=(50, 35, 15), k=1)[0]
            primary = deck[(i - 1) % len(deck)]
            others = [j for j in range(len(KNOBS)) if j != primary]
            chosen = [primary] + rng.sample(others, n_changes - 1)
            values = dict(base_inputs)
            changed: list[dict[str, Any]] = []
            for j in chosen:
                knob = KNOBS[j]
                base = bases[knob.name]
                candidate = _sample_value(knob, base, rng)
                text = _format_value(knob, candidate)
                if text == base_inputs[knob.name]:
                    raise GenerationError(f"{knob.name}: generated value equals base")
                values[knob.name] = text
                changed.append({
                    "input": knob.name,
                    "from": base_inputs[knob.name],
                    "to": text,
                    "delta_pct": round((float(text) - base) / base * 100.0, 3),
                })
            key = _config_key(values)
            if key in seen:
                continue
            seen.add(key)
            variants.append({
                "id": f"v{i:03d}", "role": "neighbour", "changed": changed, "values": values,
            })
            break
        else:
            raise GenerationError(
                f"could not find a unique neighbour for variant {i}; count={count} may be too high"
            )
    if len(variants) != count or len({_config_key(v['values']) for v in variants}) != count:
        raise GenerationError("variant generation did not yield count distinct configs")
    return variants


def _knob_manifest() -> list[dict[str, Any]]:
    return [
        {
            "name": k.name, "kind": k.kind, "min": k.minimum, "max": k.maximum,
            "max_relative_delta": k.max_relative_delta, "decimals": k.decimals,
            "group": k.group,
        }
        for k in KNOBS
    ]


def write_generated(base_set: Path | str, out_dir: Path | str, *, count: int = DEFAULT_COUNT,
                    seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Generate .set files for base+neighbours and write the generation manifest."""
    base_path = Path(base_set).resolve()
    out_path = Path(out_dir)
    try:
        parsed = read_set(base_path)
    except (OSError, SetFileError) as exc:
        raise GenerationError(str(exc)) from exc
    variants = generate_variants(parsed.inputs, count=count, seed=seed)
    configs_dir = out_path / "configs"
    configs_dir.mkdir(parents=True, exist_ok=True)
    base_hash = sha256_file(base_path)
    # Keep a real .set in its native UTF-16 form. A UTF-8 .txt source is
    # accepted for convenience; its generated .set files are transcoded to
    # UTF-16 (with BOM) so MT5 can load them.
    out_encoding = (parsed.encoding if parsed.encoding.startswith("utf-16") else "utf-16")
    transcoded = out_encoding != parsed.encoding
    configs: list[dict[str, Any]] = []
    for variant in variants:
        target = configs_dir / f"{variant['id']}.set"
        target.write_bytes(parsed.render(variant["values"]).encode(out_encoding))
        configs.append({
            "id": variant["id"],
            "role": variant["role"],
            "file": f"configs/{target.name}",
            "sha256": sha256_file(target),
            "changed": variant["changed"],
        })
    base_config = next(c for c in configs if c["id"] == "base")
    if not transcoded and base_config["sha256"] != base_hash:
        raise GenerationError("base config is not byte-identical to the input preset")
    manifest: dict[str, Any] = {
        "schema": "piplens.proof.manifest/1",
        "created_utc": utc_now(),
        "updated_utc": utc_now(),
        "seed": seed,
        "count": count,
        "base_set": {
            "path": str(base_path), "sha256": base_hash, "encoding": parsed.encoding,
            "config_encoding": out_encoding, "transcoded": transcoded,
        },
        "tunables": _knob_manifest(),
        "configs": configs,
    }
    atomic_write_json(out_path / "manifest.json", manifest)
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate HYDRA parameter-neighbour .set files")
    parser.add_argument("--base-set", required=True, help="MT5 .set or UTF-8 .txt preset")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT, help="total configs incl. base (default 49)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"default {DEFAULT_SEED}")
    parser.add_argument("--out-dir", required=True, help="output directory for configs/ and manifest.json")
    parser.add_argument("--dry-run", action="store_true", help="print the plan only; write nothing")
    args = parser.parse_args(argv)
    try:
        parsed = read_set(args.base_set)
        variants = generate_variants(parsed.inputs, count=args.count, seed=args.seed)
        if args.dry_run:
            plan = {
                "count": args.count, "seed": args.seed,
                "variants": [{"id": v["id"], "changed": v["changed"]} for v in variants],
            }
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return 0
        manifest = write_generated(args.base_set, args.out_dir, count=args.count, seed=args.seed)
    except (GenerationError, SetFileError, OSError) as exc:
        parser.error(str(exc))
        return 2
    print(f"wrote {len(manifest['configs'])} configs to {Path(args.out_dir) / 'configs'}")
    print(f"manifest: {Path(args.out_dir) / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
