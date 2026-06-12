#!/usr/bin/env python3
"""Enforce reproducible image pinning for extension-library services.

The runtime stack is guarded by ``scripts/check-dependency-pins.py`` against
``config/dependency-lock.json``. That checker is intentionally narrow and does
not cover the optional extension *catalog* under
``extensions/library/services/`` -- the directory where community extensions
(for example, ones produced by ``/dream-extension``) land.

This check closes that gap. Every image referenced by a library service's
compose file must be pinned to an immutable reference -- a release tag or a
digest -- never a floating ``:latest`` tag or an untagged image. It mirrors the
pinning semantics already enforced for the runtime stack, without requiring a
central lock file for catalog entries.

The convention is documented in ``templates/compose-template.yaml`` ("Pin to a
specific version tag -- avoid :latest for reproducibility"); this script turns
that comment into something reviewers cannot accidentally miss.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SERVICES_DIR = ROOT / "services"

IMAGE_RE = re.compile(r"^\s*image:\s*(?P<value>\S+)")
# ${VAR:-default} / ${VAR-default} / ${VAR} / $VAR
VAR_RE = re.compile(
    r"\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)(?:(?P<op>:-|-)(?P<default>[^}]+))?\}"
    r"|\$(?P<plain>[A-Za-z_][A-Za-z0-9_]*)"
)


@dataclass(frozen=True)
class ImageRef:
    path: str
    line: int
    raw: str
    value: str


def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, char in enumerate(line):
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == "#" and not in_single and not in_double:
            return line[:idx]
    return line


def _clean_value(value: str) -> str:
    value = value.strip().strip(",")
    if (value.startswith('"') and value.endswith('"')) or (
        value.startswith("'") and value.endswith("'")
    ):
        value = value[1:-1]
    return value.strip()


def _resolve_vars(value: str) -> str:
    """Replace ``${VAR:-default}`` style refs with their default value.

    Unresolvable variables (no default) are left intact so the caller can flag
    them -- the catalog uses literal images, so a bare variable means the pin
    cannot be statically verified.
    """

    def replace(match: re.Match[str]) -> str:
        default = match.group("default")
        return default if default is not None else match.group(0)

    return VAR_RE.sub(replace, value)


def image_refs(text: str, rel_path: str) -> list[ImageRef]:
    refs: list[ImageRef] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = IMAGE_RE.match(_strip_inline_comment(line))
        if not match:
            continue
        raw = _clean_value(match.group("value"))
        refs.append(
            ImageRef(path=rel_path, line=line_no, raw=raw, value=_resolve_vars(raw))
        )
    return refs


def _tag(value: str) -> str | None:
    without_digest = value.split("@", 1)[0]
    last_segment = without_digest.rsplit("/", 1)[-1]
    if ":" not in last_segment:
        return None
    return last_segment.rsplit(":", 1)[1]


def _has_digest(value: str) -> bool:
    return "@sha256:" in value


def pin_errors(ref: ImageRef) -> list[str]:
    location = f"{ref.path}:{ref.line}"

    # An unresolved variable image ref cannot be statically verified. The
    # catalog uses literal images, so treat it as a failure rather than letting
    # an unpinnable reference slip through.
    if "$" in ref.value:
        return [
            f"{location}: image ref must be a literal pinned reference, "
            f"got unresolved variable: {ref.raw}"
        ]

    if not (_has_digest(ref.value) or _tag(ref.value) is not None):
        return [f"{location}: image must be pinned to a tag or digest: {ref.value}"]

    if _tag(ref.value) == "latest" and not _has_digest(ref.value):
        return [
            f"{location}: floating ':latest' tag is not reproducible; "
            f"pin a release tag or digest: {ref.value}"
        ]

    return []


def compose_files(services_dir: Path = SERVICES_DIR) -> list[Path]:
    if not services_dir.is_dir():
        return []
    # compose.yaml, compose.amd.yaml, compose.nvidia.yaml -- but not
    # compose.yaml.disabled (a deliberately parked service).
    return sorted(services_dir.glob("*/compose*.yaml"))


def check(services_dir: Path = SERVICES_DIR) -> list[str]:
    errors: list[str] = []
    for path in compose_files(services_dir):
        rel = path.relative_to(services_dir.parent).as_posix()
        for ref in image_refs(path.read_text(encoding="utf-8"), rel):
            errors.extend(pin_errors(ref))
    return errors


def main() -> int:
    errors = check()
    if errors:
        for error in errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        print(
            "\nExtension-library images must be pinned to a release tag or digest "
            "(never ':latest' or untagged) so installs stay reproducible.",
            file=sys.stderr,
        )
        return 1
    print("[PASS] extension-library images are pinned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
