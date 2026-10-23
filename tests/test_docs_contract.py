"""docs/api/*.md is the contract the frontend builds against: every route in the OpenAPI
spec has its own section, and each section carries the parts a frontend needs."""

import re
from pathlib import Path

from main import app

DOCS = Path(__file__).resolve().parent.parent / "docs" / "api"
HEADINGS = [
    "Overview",
    "Base URL",
    "Authentication",
    "Headers",
    "Routes",
    "Error Codes",
    "Changelog",
]
ROUTE_PARTS = ["**Access:**", "**Request**", "**Response", "**Status Codes**", "**Error Codes**"]
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def operation_success_codes(operation: dict) -> list[str]:
    return [code for code in operation["responses"] if code.startswith("2")]


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path)


def _documented() -> dict[tuple[str, str], str]:
    found: dict[tuple[str, str], str] = {}
    for doc in sorted(DOCS.glob("*.md")):
        if doc.name == "README.md":
            continue
        text = doc.read_text()
        base_block = re.search(r"## Base URL\s+```\n(.*?)\n```", text, re.DOTALL)
        assert base_block, f"{doc.name}: no Base URL block"
        base = base_block.group(1).strip()
        base = "" if base.startswith("(") else base.rstrip("/")
        routes = text.split("\n## Routes\n", 1)[1].split("\n## Error Codes\n", 1)[0]
        for section in re.split(r"(?m)^(?=### )", routes)[1:]:
            head = section.splitlines()[0]
            method, rel = head[4:].split(" ", 1)
            assert method in METHODS, f"{doc.name}: {head}"
            full = base if rel == "/" else base + rel
            found[(method, _norm(full))] = f"{doc.name} {head}\n{section}"
    return found


def test_every_route_has_a_complete_section() -> None:
    documented = _documented()
    problems = []
    for path, methods in app.openapi()["paths"].items():
        for method in methods:
            section = documented.pop((method.upper(), _norm(path)), None)
            if section is None:
                problems.append(f"undocumented: {method.upper()} {path}")
                continue
            head = section.splitlines()[0]
            for part in ROUTE_PARTS:
                if part not in section:
                    problems.append(f"{head}: missing {part}")
            status_table = section.split("**Status Codes**", 1)[-1].split("**Error Codes**", 1)[0]
            for code in operation_success_codes(methods[method]):
                if f"| `{code}` |" not in status_table:
                    problems.append(f"{head}: Status Codes does not list the {code} it returns")
    problems += [f"documented but not a route: {key}" for key in documented]
    assert not problems, "\n".join(problems)


def test_every_domain_doc_has_the_standard_sections_in_order() -> None:
    for doc in sorted(DOCS.glob("*.md")):
        if doc.name == "README.md":
            continue
        titles = re.findall(r"(?m)^## (.+)$", doc.read_text())
        standard = [t for t in titles if t in HEADINGS]
        assert standard == HEADINGS, f"{doc.name}: {standard}"
