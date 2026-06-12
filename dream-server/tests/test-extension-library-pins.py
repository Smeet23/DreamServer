#!/usr/bin/env python3
"""Unit tests for extension-library image pin enforcement."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "extensions" / "library" / "check_image_pins.py"


def load_module():
    spec = importlib.util.spec_from_file_location("check_image_pins", SCRIPT)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _ref(module, value: str):
    """Build an ImageRef from a literal image value (no variable resolution)."""
    return module.ImageRef(
        path="services/example/compose.yaml", line=1, raw=value, value=value
    )


def test_repo_library_images_are_pinned() -> None:
    module = load_module()
    errors = module.check()
    assert errors == [], "\n".join(errors)


def test_latest_tag_is_rejected() -> None:
    module = load_module()
    errors = module.pin_errors(_ref(module, "minio/minio:latest"))
    assert any("latest" in error for error in errors), errors


def test_untagged_image_is_rejected() -> None:
    module = load_module()
    errors = module.pin_errors(_ref(module, "minio/minio"))
    assert any("tag or digest" in error for error in errors), errors


def test_release_tag_is_accepted() -> None:
    module = load_module()
    assert module.pin_errors(_ref(module, "minio/minio:RELEASE.2025-04-22T22-12-26Z")) == []


def test_digest_is_accepted() -> None:
    module = load_module()
    assert module.pin_errors(_ref(module, "minio/minio@sha256:" + "a" * 64)) == []


def test_latest_with_digest_is_accepted() -> None:
    # A digest fully pins the image even when a :latest tag is also present.
    module = load_module()
    assert module.pin_errors(_ref(module, "minio/minio:latest@sha256:" + "a" * 64)) == []


def test_registry_with_port_is_accepted() -> None:
    # A registry host port (cr.example.com:5000/img:1.2.3) must not be mistaken
    # for the image tag.
    module = load_module()
    assert module.pin_errors(_ref(module, "cr.example.com:5000/team/img:1.2.3")) == []


def test_unresolved_variable_is_rejected() -> None:
    module = load_module()
    errors = module.pin_errors(_ref(module, "$MYSTERY_IMAGE"))
    assert any("variable" in error for error in errors), errors


def test_variable_with_default_resolves_and_passes() -> None:
    module = load_module()
    refs = module.image_refs(
        "    image: ${SVC_IMAGE:-redis:7-alpine}\n", "services/example/compose.yaml"
    )
    assert len(refs) == 1
    assert refs[0].value == "redis:7-alpine"
    assert module.pin_errors(refs[0]) == []


def test_variable_default_pinning_violation_is_caught() -> None:
    module = load_module()
    refs = module.image_refs(
        "    image: ${SVC_IMAGE:-redis:latest}\n", "services/example/compose.yaml"
    )
    assert len(refs) == 1
    assert module.pin_errors(refs[0]), "resolved default :latest must be rejected"


def main() -> int:
    tests = [
        test_repo_library_images_are_pinned,
        test_latest_tag_is_rejected,
        test_untagged_image_is_rejected,
        test_release_tag_is_accepted,
        test_digest_is_accepted,
        test_latest_with_digest_is_accepted,
        test_registry_with_port_is_accepted,
        test_unresolved_variable_is_rejected,
        test_variable_with_default_resolves_and_passes,
        test_variable_default_pinning_violation_is_caught,
    ]
    for test in tests:
        test()
    print("[PASS] extension-library pin tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
