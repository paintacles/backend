import json
import logging

import pytest
from sqlalchemy.exc import ProgrammingError

from core.db import engine
from core.logging import JsonFormatter


def _record(exc: BaseException | None) -> logging.LogRecord:
    exc_info = None
    if exc is not None:
        with pytest.raises(type(exc)) as caught:
            raise exc
        exc_info = (caught.type, caught.value, caught.tb)
    return logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, exc_info)


def test_plain_record_has_no_exception_fields():
    entry = json.loads(JsonFormatter().format(_record(None)))
    assert entry["msg"] == "boom"
    assert "exc" not in entry and "exc_type" not in entry


def test_exception_type_and_traceback_are_logged():
    entry = json.loads(JsonFormatter().format(_record(ValueError("column x does not exist"))))
    assert entry["exc_type"] == "ValueError"
    assert "Traceback" in entry["exc"] and "column x does not exist" in entry["exc"]


def test_secret_url_segments_are_redacted_in_the_traceback():
    exc = RuntimeError("POST /webhooks/printful/s3cr3t-segment failed")
    entry = json.loads(JsonFormatter().format(_record(exc)))
    assert "s3cr3t-segment" not in entry["exc"]


def test_database_errors_do_not_echo_bound_values():
    assert engine.sync_engine.hide_parameters is True
    exc = ProgrammingError(
        "SELECT * FROM customers WHERE email = :e",
        {"e": "someone@example.com"},
        Exception("column customers.x does not exist"),
        hide_parameters=True,
    )
    entry = json.loads(JsonFormatter().format(_record(exc)))
    assert "column customers.x does not exist" in entry["exc"]
    assert "someone@example.com" not in entry["exc"]
