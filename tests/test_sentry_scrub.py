"""Sentry events never carry request bodies, frame variables, or credentials."""

from core.sentry import FILTERED, scrub_event


def test_request_body_cookies_and_query_removed_and_secrets_filtered():
    event = {
        "request": {
            "url": "http://x/api/v1/payments/orders/1/pay",
            "data": {"card": {"number": "4242424242424242", "cvv": "123"}},
            "cookies": {"a": "b"},
            "query_string": "token=abc",
            "headers": {"Authorization": "Bearer abc", "X-Task-Secret": "s", "Accept": "json"},
        },
        "extra": {
            "cvv": "123",
            "order_number": "P-1",
            "nested": [{"encrypted_pin": "zz", "ok": 1}],
        },
        "exception": {
            "values": [
                {"stacktrace": {"frames": [{"function": "f", "vars": {"card_number": "4242"}}]}}
            ]
        },
    }
    out = scrub_event(event)
    assert "data" not in out["request"] and "cookies" not in out["request"]
    assert "query_string" not in out["request"]
    assert out["request"]["headers"]["Authorization"] == FILTERED
    assert out["request"]["headers"]["X-Task-Secret"] == FILTERED
    assert out["request"]["headers"]["Accept"] == "json"
    assert out["extra"]["cvv"] == FILTERED and out["extra"]["order_number"] == "P-1"
    assert out["extra"]["nested"][0] == {"encrypted_pin": FILTERED, "ok": 1}
    assert "vars" not in out["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert "4242" not in str(out)


def test_scrub_never_raises_on_odd_events():
    assert scrub_event({}) == {}
    assert scrub_event({"request": "weird", "exception": {"values": [None]}}) is not None


def test_sentry_init_options_are_locked_down():
    import inspect

    import main

    src = inspect.getsource(main)
    assert 'max_request_body_size="never"' in src
    assert "include_local_variables=False" in src
    assert "send_default_pii=False" in src
    assert "before_send=scrub_event" in src
