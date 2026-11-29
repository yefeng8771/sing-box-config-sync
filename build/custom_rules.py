#!/usr/bin/env python3
"""Validate and optionally compile custom sing-box rule-sets under custom/.

Checks:
  1. Every custom/*.json is valid JSON with integer `version` and list `rules`.
  2. No conflicting rules between direct-domains.json and proxy-domains.json
     (exact matches on domain / domain_suffix / domain_keyword / domain_regex /
     ip_cidr, or parent/child domain_suffix overlaps).
  3. With --compile, invokes `sing-box rule-set compile` to generate matching
     custom/*.srs files atomically.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CUSTOM_DIR = ROOT / "custom"

RULE_KEYS = ("domain", "domain_suffix", "domain_keyword", "domain_regex", "ip_cidr")


def _as_list(val) -> list[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        return [str(x) for x in val]
    raise ValueError(f"expected string or list, got {type(val).__name__}")


def load_ruleset(path: Path) -> dict[str, set[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: top-level value must be a JSON object")
    version = data.get("version")
    if not isinstance(version, int) or version < 1:
        raise ValueError(f"{path.name}: 'version' must be a positive integer")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ValueError(f"{path.name}: 'rules' must be a non-empty list")

    collected: dict[str, set[str]] = {k: set() for k in RULE_KEYS}
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ValueError(f"{path.name}: rules[{idx}] must be an object")
        for key in RULE_KEYS:
            if key in rule:
                for item in _as_list(rule[key]):
                    cleaned = item.strip().lower() if key != "domain_regex" else item.strip()
                    if not cleaned:
                        raise ValueError(f"{path.name}: empty entry in rules[{idx}].{key}")
                    collected[key].add(cleaned)
    return collected


def _suffix_overlaps(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def find_conflicts(direct: dict[str, set[str]], proxy: dict[str, set[str]]) -> list[str]:
    conflicts: list[str] = []
    for key in RULE_KEYS:
        for item in sorted(direct[key] & proxy[key]):
            conflicts.append(f"exact conflict in {key}: '{item}' appears in both direct and proxy")
    # Check parent/child domain_suffix overlaps
    for d in sorted(direct["domain_suffix"]):
        for p in sorted(proxy["domain_suffix"]):
            if d != p and _suffix_overlaps(d, p):
                conflicts.append(
                    f"domain_suffix overlap: direct '{d}' conflicts with proxy '{p}'"
                )
    # Check exact domain vs opposite domain_suffix
    for d in sorted(direct["domain"]):
        for p in sorted(proxy["domain_suffix"]):
            if _suffix_overlaps(d, p):
                conflicts.append(f"domain/suffix overlap: direct '{d}' matched by proxy suffix '{p}'")
    for p in sorted(proxy["domain"]):
        for d in sorted(direct["domain_suffix"]):
            if _suffix_overlaps(p, d):
                conflicts.append(f"domain/suffix overlap: proxy '{p}' matched by direct suffix '{d}'")
    return conflicts


def validate_custom_dir(custom_dir: Path = CUSTOM_DIR) -> tuple[list[Path], list[str]]:
    if not custom_dir.is_dir():
        return [], [f"custom directory not found: {custom_dir}"]
    json_files = sorted(custom_dir.glob("*.json"))
    if not json_files:
        return [], [f"no *.json rule-sets found in {custom_dir}"]
    parsed: dict[str, dict[str, set[str]]] = {}
    errors: list[str] = []
    for jf in json_files:
        try:
            parsed[jf.name] = load_ruleset(jf)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    if not errors and "direct-domains.json" in parsed and "proxy-domains.json" in parsed:
        errors.extend(find_conflicts(parsed["direct-domains.json"], parsed["proxy-domains.json"]))
    return json_files, errors


def compile_rulesets(json_files: list[Path], sing_box_bin: str = "sing-box") -> None:
    resolved = shutil.which(sing_box_bin) or (sing_box_bin if Path(sing_box_bin).is_file() else None)
    if not resolved:
        raise RuntimeError(f"sing-box binary not found: {sing_box_bin}")
    for jf in json_files:
        out_srs = jf.with_suffix(".srs")
        tmp_srs = jf.with_suffix(".srs.tmp")
        proc = subprocess.run(
            [resolved, "rule-set", "compile", "--output", str(tmp_srs), str(jf)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            tmp_srs.unlink(missing_ok=True)
            raise RuntimeError(
                f"compile failed for {jf.name}: {proc.stderr.strip() or proc.stdout.strip()}"
            )
        tmp_srs.replace(out_srs)
        print(f"  compiled {jf.name} -> {out_srs.name} ({out_srs.stat().st_size} bytes)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and compile custom sing-box rule-sets.")
    parser.add_argument("--custom-dir", type=Path, default=CUSTOM_DIR)
    parser.add_argument("--compile", action="store_true", help="Compile *.json -> *.srs via sing-box")
    parser.add_argument("--sing-box", default="sing-box", help="Path to sing-box binary")
    args = parser.parse_args(argv)

    json_files, errors = validate_custom_dir(args.custom_dir)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"Validated {len(json_files)} custom rule-set(s) with 0 conflicts.")
    if args.compile:
        compile_rulesets(json_files, args.sing_box)
    return 0


if __name__ == "__main__":
    sys.exit(main())
