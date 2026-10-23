"""A route that sets its status while it runs (201 when it created something, 200 when it was
already so, 202 when the work was queued) is declared with only its default code unless the
decorator says otherwise, and the generated client and docs then do not know about the other.

This reads the route decorators rather than walking the app, so it does not depend on how the
framework stores included routers."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
METHODS = {"get", "post", "put", "patch", "delete"}
NAMED = re.compile(r"HTTP_(\d{3})_")


def code_of(node: ast.expr) -> str | None:
    """`201`, `status.HTTP_201_CREATED` or None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return str(node.value)
    if isinstance(node, ast.Attribute):
        named = NAMED.match(node.attr)
        return named.group(1) if named else None
    return None


def codes_in(node: ast.expr) -> set[str]:
    return {c for c in map(code_of, ast.walk(node)) if c}


def route_decorator(function: ast.AsyncFunctionDef | ast.FunctionDef) -> ast.Call | None:
    for decorator in function.decorator_list:
        if (
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr in METHODS
        ):
            return decorator
    return None


def declared_codes(decorator: ast.Call) -> set[str]:
    """The default code (200 unless `status_code` says so) and the keys of `responses=`."""
    declared = {"200"}
    for keyword in decorator.keywords:
        if keyword.arg == "status_code":
            declared = codes_in(keyword.value) or declared
        if keyword.arg == "responses" and isinstance(keyword.value, ast.Dict):
            declared |= {c for key in keyword.value.keys if key and (c := code_of(key))}
    return declared


def success_codes_set_while_running(function: ast.AsyncFunctionDef | ast.FunctionDef) -> set[str]:
    """The 2xx codes a handler assigns to `response.status_code`, in any spelling."""
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Attribute)
            and t.attr == "status_code"
            and isinstance(t.value, ast.Name)
            and t.value.id == "response"
            for t in node.targets
        ):
            found |= {c for c in codes_in(node.value) if c.startswith("2")}
    return found


def undeclared(source: str, where: str = "") -> list[str]:
    problems = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
            continue
        decorator = route_decorator(node)
        if decorator is None:
            continue
        missing = sorted(success_codes_set_while_running(node) - declared_codes(decorator))
        if missing:
            problems.append(
                f"{where}{node.name} sets {missing} while running but does not declare it: "
                "add it to responses= on the route"
            )
    return problems


def test_every_success_code_a_route_sets_while_running_is_declared() -> None:
    problems = []
    for path in sorted([ROOT / "main.py", *(ROOT / "domains").rglob("*.py")]):
        problems += undeclared(path.read_text(), f"{path.relative_to(ROOT)}: ")
    assert not problems, "\n".join(problems)


def test_the_guard_sees_the_spellings_in_use_and_what_is_declared() -> None:
    source = """
@router.post("/a", status_code=status.HTTP_201_CREATED, responses={status.HTTP_200_OK: {}})
async def declared(response):
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

@router.post("/b", status_code=201)
async def forgot_the_other(response):
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK

@router.post("/c", responses={202: {}})
async def literal(response):
    response.status_code = 202

@router.get("/d")
async def only_an_error(response):
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
"""
    [only] = undeclared(source)
    assert only.startswith("forgot_the_other sets ['200']")
