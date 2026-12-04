"""Song base-name vectors shared with the Swift tests, so `derivedBaseName` cannot drift.

The expected `base_name` of each (name, version_tag) comes from the real grouping code
(`_add_version_to_era`) over invented names; the Swift suite replays the committed file
(LeakSheetTests/Fixtures/base_names.json). Regenerate it after an intended rule change with:
uv run python -m tests.parse.test_base_name_contract
"""

from __future__ import annotations

import json

from leaksheet.config import ROOT_DIR
import re

from leaksheet.models import DESCRIPTIVE_TAGS, VERSION_TAG_PATTERN, Era, SongVersion
from leaksheet.parser import _add_version_to_era

FIXTURE = ROOT_DIR / "LeakSheet-iOS" / "LeakSheetTests" / "Fixtures" / "base_names.json"

# One tag per alternative of VERSION_TAG_PATTERN (the descriptive ones come from DESCRIPTIVE_TAGS).
# A new alternative without an example fails test_every_tag_alternative_has_a_vector.
TAG_EXAMPLES = [
    "V1", "V3?", "V1-V3", "V2-25", "V1-V?", "V5-??", "V3-V5?", "V?", "V??", "V?-V4",
    "OG", "File 2", "Tagged", "Pre-Master", "Alt", "Alt.", "Radio Mix", "Unfinished", "Master File",
    "MASTER", "CD VERSION", "Album", "Clean", "Song 3",
    "Demo", "Demo 1", "Demos 2-5", "Demo 3 - Piano", "Demo 3 / Piano",
    "OG File", "Instrumental", "Rough Mix", "Final Mix", "Final Mix 2", "Final", "Remix", "Mix B", "Live",
]


def tag_alternatives() -> list[str]:
    """The top-level alternatives of VERSION_TAG_PATTERN's tag group."""
    src = VERSION_TAG_PATTERN.pattern
    assert src.startswith(r"\[(") and src.endswith(r")\]")
    body, parts, depth, in_class, start, i = src[3:-3], [], 0, False, 0, 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            i += 1
        elif in_class:
            in_class = ch != "]"
        elif ch == "[":
            in_class = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(body[start:i])
            start = i + 1
        i += 1
    return [*parts, body[start:]]


# (name, version_tag) as the wire carries them: the name is the bare title.
CASES: list[tuple[str, str | None]] = [
    ("Moon Tape", None),
    ("Moon Tape [V2]", "V2"),
    ("Moon Tape [v2]", "V2"),
    ("Moon Tape [V2] ", "V2"),
    ("Moon Tape", "V2"),
    ("Moon Tape", "V9"),
    ("Moon Tape [Alt.]", "Alt."),
    ("Moon Tape", "V2, Alt."),
    ("Moon Tape [V2] [Alt.]", "V2, Alt."),
    ("Moon Tape", "Music Video"),
    ("Moon Tape [Music Video]", "Music Video"),
    ("Moon Tape", "V2, Music Video"),
    ("Moon Tape", "Music Video, V2"),
    ("Moon Tape [V2]", "V2, Music Video"),
    ("Moon Tape", "Tour Mix, Rehearsal"),
    ("Moon Tape", "Rehearsal, Tour Mix, Alt."),
    ("Moon Tape", "Music Video, Music Video"),
    *[("Moon Tape", tag) for tag in DESCRIPTIVE_TAGS],
    *[(f"Moon Tape [{tag}]", None) for tag in TAG_EXAMPLES],
    *[(f"Moon Tape [{tag}]", None) for tag in DESCRIPTIVE_TAGS],
    # a tag only the name carries (no version_tag): the backend strips it all the same
    ("Moon Tape [V2]", None),
    ("Moon Tape [V2] [Music Video]", None),
    ("Moon Tape [Music Video]", None),
    ("Moon Tape [v2-v3]", None),
    ("Moon Tape [Demo 3 - Piano]", None),
    ("Moon Tape [Final Mix 2]", None),
    ("Moon Tape [Live] [Tour Mix]", "V2"),
    ("Moon Tape [Song 2]", None),
    ("Moon Tape [OG File]", None),
    ("[V2] Moon Tape", None),
    ("Moon [Tape]", None),
    ("Moon [Tape]", "V2"),
    ("???", None),
    ("??? [V2]", "V2"),
    ("???", "V2, Music Video"),
    ("Unknown", "Music Video"),
    ("Nova Vale - ???", "Music Video"),
    ("✨ ???", None),
    ("Untitled*", "V2"),
    ("\U0001f4bf", None),
    ("\U0001f4bf", "Music Video"),
]


def base_name(name: str, tag: str | None) -> str:
    era = Era(name="Era")
    _add_version_to_era(era, SongVersion(name=name, version_tag=tag), {})
    return era.sections[0].songs[0].base_name


def contract_payload() -> dict:
    return {
        "descriptive_tags": list(DESCRIPTIVE_TAGS),
        "vectors": [{"name": n, "version_tag": t, "base_name": base_name(n, t)} for n, t in CASES],
    }


def test_the_shared_fixture_matches_the_grouping_code():
    assert FIXTURE.exists()
    assert json.loads(FIXTURE.read_text()) == contract_payload(), (
        "regenerate with: uv run python -m tests.parse.test_base_name_contract"
    )


def test_the_vectors_cover_each_tag_class():
    by_key = {(v["name"], v["version_tag"]): v["base_name"] for v in contract_payload()["vectors"]}
    assert by_key[("Moon Tape", "Music Video")] == "Moon Tape [Music Video]"
    assert by_key[("Moon Tape", "Music Video, V2")] == "Moon Tape [Music Video]"
    assert by_key[("Moon Tape", "V2, Alt.")] == "Moon Tape"
    assert by_key[("Moon Tape [V2]", None)] == "Moon Tape"
    assert by_key[("Moon Tape [V2] [Music Video]", None)] == "Moon Tape [Music Video]"
    assert by_key[("???", "V2, Music Video")] == "???"
    assert by_key[("\U0001f4bf", "Music Video")] == "\U0001f4bf [Music Video]"


def test_every_tag_alternative_has_a_vector():
    alternatives = tag_alternatives()
    assert len(alternatives) > 30
    pool = [*TAG_EXAMPLES, *DESCRIPTIVE_TAGS]
    uncovered = [a for a in alternatives if not any(re.fullmatch(a, ex, re.IGNORECASE) for ex in pool)]
    assert not uncovered, f"add an example tag to TAG_EXAMPLES for: {uncovered}"
    assert all(re.fullmatch(VERSION_TAG_PATTERN.pattern, f"[{ex}]", re.IGNORECASE) for ex in pool)


if __name__ == "__main__":
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(contract_payload(), ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {FIXTURE}")
