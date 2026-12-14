from __future__ import annotations

import ast
import io
import json
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("leaksheet", "tests", "scripts")
BASELINE = ROOT / "tests" / "comment_baseline.json"
DECISIONS = ROOT / "docs" / "decisions.md"

_DIRECTIVE = r"(noqa(: ?[A-Z]+[0-9]+(, ?[A-Z]+[0-9]+)*)?|NOSONAR(\(S[0-9]+(, ?S[0-9]+)*\))?|type: ignore(\[[\w-]+\])?|pragma: no cover)"
DIRECTIVES = re.compile(rf"#\s*{_DIRECTIVE}(\s*#?\s*{_DIRECTIVE})*\s*")
POINTER = re.compile(r"# See docs/decisions\.md::(\S+)")
POINTER_KEY = re.compile(r"docs/decisions\.md::([\w./\-]+(?:::[\w.\-]+)?)")
ROUTE_DECORATORS = {"get", "post", "put", "patch", "delete", "head", "options", "api_route"}

POINTER_SPOTS: set[tuple[str, str]] = {
    ("leaksheet/api.py", "api.py::_RateLimitMiddleware"),
    ("leaksheet/api.py", "api.py::_background_revalidate"),
    ("leaksheet/api.py", "api.py::_client_ip"),
    ("leaksheet/api.py", "api.py::_get_image_capped"),
    ("leaksheet/api.py", "api.py::_get_proxy_client"),
    ("leaksheet/api.py", "api.py::_parses"),
    ("leaksheet/api.py", "api.py::clear_fetch_cache"),
    ("leaksheet/api.py", "api.py::image-proxy-etag"),
    ("leaksheet/api.py", "api.py::swr-fast-path"),
    ("leaksheet/config.py", "config.py"),
    ("leaksheet/config.py", "config.py::_IMAGE_ALLOWED_DOMAINS"),
    ("leaksheet/config.py", "config.py::curated_host_allowed"),
    ("leaksheet/fetcher.py", "fetcher.py::WIRE_VERSION"),
    ("leaksheet/fetcher.py", "fetcher.py::_get_sheets_client"),
    ("leaksheet/fetcher.py", "fetcher.py::cache-collapse-guard"),
    ("leaksheet/fetcher.py", "fetcher.py::cache-entry-locks"),
    ("leaksheet/fetcher.py", "fetcher.py::gid-cache-entries"),
    ("leaksheet/fetcher.py", "fetcher.py::gid-fetch-priority"),
    ("leaksheet/fetcher.py", "fetcher.py::paren-strip-s8786"),
    ("leaksheet/host_health.py", "host_health.py::shared-state"),
    ("leaksheet/models.py", "models.py::dict-overrides"),
    ("leaksheet/models.py", "models.py::linear-regex-guards"),
    ("leaksheet/parser.py", "parser.py::ERA_STATS_PATTERN"),
    ("leaksheet/parser.py", "parser.py::_DISCOGRAPHY_STATS_PATTERN"),
    ("leaksheet/parser.py", "parser.py::_STATS_LIKE_ERA_RE"),
    ("leaksheet/parser.py", "parser.py::_clean_link"),
    ("leaksheet/parser.py", "parser.py::_text_links"),
    ("leaksheet/sheets_api.py", "sheets_api.py"),
    ("leaksheet/sheets_api.py", "sheets_api.py::request-limits"),
    ("leaksheet/streaming.py", "streaming.py::ALLOWED_STREAM_HOSTS"),
    ("leaksheet/streaming.py", "streaming.py::PublicOnlyAsyncTransport"),
    ("leaksheet/streaming.py", "streaming.py::_ip_is_public"),
    ("leaksheet/streaming.py", "streaming.py::gdrive-interstitial-bypass"),
    ("leaksheet/streaming.py", "streaming.py::imgur-cdnurl-guard"),
    ("leaksheet/streaming.py", "streaming.py::redirect-vetting"),
    ("leaksheet/streaming.py", "streaming.py::resolve-coalescing"),
    ("leaksheet/streaming.py", "streaming.py::scraper-read-cap"),
}

GUIDANCE = (
    "No comments or docstrings: say it in a name, a type or a test. A why that has no other home goes to "
    "docs/decisions.md under '## <file>::<symbol> — <summary>'. Allowed: tool directives (noqa: CODE, "
    "NOSONAR(Sxxxx), type: ignore, pragma: no cover) without prose, a shebang, one-line docstrings on FastAPI "
    "routes and public pydantic models, and '# See docs/decisions.md::<key>' on a POINTER_SPOTS entry in "
    "tests/unit/test_comment_ban.py, for code dangerous to simplify (caching, concurrency, SSRF, regex)."
)


def _files() -> list[Path]:
    return sorted(p for root in SOURCES for p in (ROOT / root).rglob("*.py") if "mutants" not in p.parts)


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _model_classes(tree: ast.Module) -> set[str]:
    models = {"BaseModel"}
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    while True:
        found = {
            c.name for c in classes
            if any(isinstance(b, ast.Name) and b.id in models or isinstance(b, ast.Attribute) and b.attr in models for b in c.bases)
        }
        if found <= models:
            return models - {"BaseModel"}
        models |= found


def _is_route(node: ast.AST) -> bool:
    return any(
        isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ROUTE_DECORATORS
        for d in getattr(node, "decorator_list", ())
    )


def _docstring_violations(rel: str, tree: ast.Module) -> list[str]:
    public_models = {m for m in _model_classes(tree) if not m.startswith("_")} if rel.startswith("leaksheet/") else set()
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        doc = ast.get_docstring(node, clean=False)
        if doc is None:
            continue
        line = node.body[0].lineno
        allowed = _is_route(node) or isinstance(node, ast.ClassDef) and node.name in public_models
        if not allowed:
            found.append(f"{line}: docstring")
        elif "\n" in doc.strip():
            found.append(f"{line}: docstring longer than one line")
    return found


def violations(rel: str, source: str) -> list[str]:
    found = _docstring_violations(rel, ast.parse(source))
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type != tokenize.COMMENT:
            continue
        text = tok.string
        if tok.start[0] == 1 and text.startswith("#!") or DIRECTIVES.fullmatch(text):
            continue
        pointer = POINTER.fullmatch(text)
        if pointer and (rel, pointer.group(1)) in POINTER_SPOTS:
            continue
        found.append(f"{tok.start[0]}: {text[:80]}")
    return found


def _file_violations(path: Path) -> list[str]:
    return violations(_rel(path), path.read_text(encoding="utf-8"))


def counts() -> dict[str, int]:
    found = {_rel(path): len(_file_violations(path)) for path in _files()}
    return {rel: n for rel, n in found.items() if n}


def _decision_keys() -> set[str]:
    return {line[3:].split(" — ")[0].strip() for line in DECISIONS.read_text().splitlines() if line.startswith("## ")}


def test_no_file_gains_a_comment():
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    over = {
        rel: _file_violations(ROOT / rel)
        for rel, n in counts().items()
        if n > baseline.get(rel, 0)
    }
    assert not over, f"{GUIDANCE}\n" + "\n".join(f"{rel}:{v}" for rel, vs in over.items() for v in vs)


def test_the_baseline_only_shrinks():
    baseline = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    now = counts()
    loose = {rel: (n, now.get(rel, 0)) for rel, n in baseline.items() if now.get(rel, 0) < n}
    assert not loose, (
        "Comments were removed: run `uv run python -m tests.unit.test_comment_ban` to lower "
        f"tests/comment_baseline.json. {loose}"
    )


def test_every_pointer_names_a_decision():
    keys = _decision_keys()
    stale = {
        f"{_rel(path)}: {key}"
        for path in _files()
        for key in POINTER_KEY.findall(path.read_text(encoding="utf-8"))
        if key.rstrip(".") not in keys
    }
    stale |= {f"POINTER_SPOTS: {key}" for _rel_path, key in POINTER_SPOTS if key not in keys}
    assert not stale, f"These name no '## <key> — ...' heading in docs/decisions.md: {sorted(stale)}"


def test_every_pointer_spot_is_in_use():
    unused = {
        (rel, key) for rel, key in POINTER_SPOTS
        if f"# See docs/decisions.md::{key}" not in (ROOT / rel).read_text(encoding="utf-8")
    }
    assert not unused, f"Drop these from POINTER_SPOTS: {sorted(unused)}"


def test_the_check_sees_what_it_bans():
    sample = (
        '#!/usr/bin/env python\n"""Module docstring."""\n'
        "import os  # noqa: F401\n"
        "x = 1  # NOSONAR(S1481)\n"
        "y = 2  # noqa: F841 because\n"
        "# a comment\n"
        "def f():\n    \"\"\"Docstring.\"\"\"\n"
        "# See docs/decisions.md::api.py::_client_ip\n"
    )
    found = violations("leaksheet/x.py", sample)
    assert [v.split(":")[0] for v in found] == ["2", "8", "5", "6", "9"]


def test_routes_and_public_models_keep_one_line_docstrings():
    tree = ast.parse(
        "class Artist(BaseModel):\n    \"\"\"An artist.\"\"\"\n"
        "class Era(Artist):\n    \"\"\"An era.\n\n    More.\"\"\"\n"
        "class _Wire(BaseModel):\n    \"\"\"Private.\"\"\"\n"
        "@app.get('/x')\nasync def x():\n    \"\"\"A route.\"\"\"\n"
    )
    found = _docstring_violations("leaksheet/x.py", tree)
    assert found == ["4: docstring longer than one line", "8: docstring"]


if __name__ == "__main__":
    BASELINE.write_text(json.dumps(counts(), indent=1, sort_keys=True) + "\n")
    print(f"{sum(counts().values())} comments left in {len(counts())} files", file=sys.stderr)
