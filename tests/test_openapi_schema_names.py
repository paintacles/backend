"""Schema names the storefront client is generated from must not change by accident.

When two pydantic classes share a name, FastAPI renames both with their module path in
openapi.json, which silently breaks the generated client for the one that was there first. The
bulk order builder once reused `BulkQuoteResponse`, already taken by the personalisation quotes.
"""

from main import app


def test_adding_a_schema_does_not_rename_one_the_client_already_uses():
    names = set(app.openapi()["components"]["schemas"])
    assert "BulkQuoteResponse" in names, "the quotes schema lost its plain name"
    assert not any(n.endswith("__BulkQuoteResponse") for n in names)
    for mine in ("BulkOrderQuoteRequest", "BulkOrderQuoteResponse", "BulkOrderQuoteLine"):
        assert mine in names
