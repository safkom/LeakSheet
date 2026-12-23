from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_module_behind_the_skipped_pillow_cve_is_not_used():
    users = [p.name for root in ("leaksheet", "scripts") for p in (ROOT / root).rglob("*.py") if "ImageMath" in p.read_text()]
    assert not users, (
        f"{users} use ImageMath, but the dependency audit skips its crash, CVE-2026-137940. "
        "Update Pillow to 13.1.0 or later and drop --ignore-vuln from .gitlab-ci.yml first."
    )
