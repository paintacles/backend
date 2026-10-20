"""Every paginated route bounds page and page_size in the contract, so a bad value is a 422
envelope. A route that declares them as bare ints and builds PaginationParams itself would
raise a pydantic error inside the handler: a 500."""

from main import app


def test_page_params_are_bounded_on_every_route() -> None:
    unbounded = []
    for path, methods in app.openapi()["paths"].items():
        for method, op in methods.items():
            for param in op.get("parameters", []):
                if param["in"] != "query" or param["name"] not in ("page", "page_size"):
                    continue
                schema = param["schema"]
                limit = "minimum" if param["name"] == "page" else "maximum"
                if schema.get("minimum") != 1 or (
                    param["name"] == "page_size" and schema.get(limit) != 100
                ):
                    unbounded.append(f"{method.upper()} {path} {param['name']}")
    assert not unbounded, unbounded
