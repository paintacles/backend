"""Live Flutterwave v4 SANDBOX check for the real adapter (plan tasks 47 and 63 to 67, minus webhooks).

Run with the sandbox settings in .env locally (gitignored) or in the environment (CI reads them
from repository secrets, never from a committed file):
  FLUTTERWAVE_ENV=sandbox FLUTTERWAVE_SANDBOX_CLIENT_ID=...   (FLUTTERWAVE_REDIRECT_URL is optional)
  FLUTTERWAVE_SANDBOX_CLIENT_SECRET=... FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS=...
  FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET=...   (not used here: CI has no public URL to receive webhooks)
  .venv/bin/python scripts/verify_flutterwave_sandbox.py

It drives FlutterwaveProvider directly (no database) through each X-Scenario-Key and checks the
response SHAPES the rest of the code relies on: charge status and next_action, authoritative
fetch (status, amount, currency, reference), lookup by reference, and a refund and its read-back.
Each scenario's redacted provider response is written to .flutterwave_raw/ so a run settles the
open questions in docs/billing-plan.md (task 47) from evidence. Never prints credentials; refuses
to write a capture that contains one. Exit 0 = all checks passed, 1 = failures, 3 = not configured.
"""

import asyncio
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_dotenv(path: str = ".env") -> None:
    """Fill missing variables from .env (never overriding the real environment, never printed)."""
    try:
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


_load_dotenv()
_SECRET_VARS = (
    "FLUTTERWAVE_SANDBOX_CLIENT_ID",
    "FLUTTERWAVE_SANDBOX_CLIENT_SECRET",
    "FLUTTERWAVE_SANDBOX_ENCRYPTION_KEYS",
    "FLUTTERWAVE_SANDBOX_WEBHOOK_SECRET",
)
if any(not os.environ.get(v) for v in _SECRET_VARS):
    print("SKIP not configured: set " + ", ".join(v for v in _SECRET_VARS if not os.environ.get(v)))
    raise SystemExit(3)
os.environ.setdefault("FLUTTERWAVE_ENV", "sandbox")
os.environ["PAYMENT_PROVIDER"] = "flutterwave"
os.environ.setdefault("SECRET_KEY", "ci-only-secret-padded-to-32-bytes-ok")

from domains.payments import registry
from domains.payments.providers import (
    CardDetails,
    ChargeCustomer,
    ChargeRequest,
)

failures: list[str] = []
RAW_DIR = Path(".flutterwave_raw")
SECRETS = [os.environ[v] for v in _SECRET_VARS]
AMOUNT_MINOR = 1234  # $12.34


def check(name: str, cond: bool, extra: object = None) -> None:
    print(("PASS " if cond else "FAIL ") + name, extra if extra is not None else "")
    if not cond:
        failures.append(name)


def save_raw(name: str, payload: dict) -> None:
    """Write a redacted capture, refusing if any credential value slipped into it."""
    text = json.dumps(payload, indent=2, sort_keys=True, default=str)
    if any(secret in text for secret in SECRETS):
        check(f"{name}: capture is free of credentials", False)
        return
    RAW_DIR.mkdir(exist_ok=True)
    (RAW_DIR / f"{name}.json").write_text(text)


def provider_for(scenario: str):
    """A fresh adapter whose HTTP client sends this X-Scenario-Key (sandbox only)."""
    os.environ["FLUTTERWAVE_SANDBOX_SCENARIO_KEY"] = scenario
    registry.set_provider(None)
    return registry._build_flutterwave()


def card() -> CardDetails:
    year = datetime.now(UTC).year + 3
    return CardDetails(
        number="4242424242424242", expiry_month="09", expiry_year=str(year), cvv="123"
    )


def charge_request(reference: str) -> ChargeRequest:
    run = uuid.uuid4().hex[:10]
    return ChargeRequest(
        amount_minor=AMOUNT_MINOR,
        currency="USD",
        reference=reference,
        customer=ChargeCustomer(
            ref=str(uuid.uuid4()), email=f"ci-{run}@example.com", first_name="Ci", last_name="Run"
        ),
        card=card(),
    )


async def scenario(name: str, key: str):
    """Charge once under a scenario key; returns (provider, request, result) or None on error."""
    provider = provider_for(key)
    request = charge_request(f"ci-{uuid.uuid4().hex}-1")
    try:
        result = await provider.charge(request=request)
    except Exception as exc:  # noqa: BLE001 - report the failure, keep validating the rest
        check(f"{name}: charge call", False, f"{type(exc).__name__}: {str(exc)[:200]}")
        return None
    save_raw(f"{name}_charge", {"status": result.status, "next_action": result.next_action,
                                "fee_minor": result.fee_minor, "raw": result.raw})  # fmt: skip
    print(
        f"     {name}: status={result.status} next_action={(result.next_action or {}).get('type')}"
    )
    return provider, request, result


async def main() -> None:
    # 1) approved, no authorization step
    got = await scenario("no_auth_approved", "scenario:no_auth&issuer:approved")
    charged_ref = None
    if got:
        provider, request, result = got
        check("no_auth: charge is succeeded or pending", result.status in ("succeeded", "pending"),
              result.status)  # fmt: skip
        check("no_auth: a provider charge id came back", bool(result.provider_ref))
        check("no_auth: a customer id and card token came back",
              bool(result.provider_customer_id) and result.payment_method is not None)  # fmt: skip
        check("no_auth: only last4 and expiry derived, no card number in the result",
              "4242424242424242" not in json.dumps(result.model_dump(mode="json"), default=str))  # fmt: skip
        if result.provider_ref:
            snap = await provider.fetch_charge(charge_id=result.provider_ref)
            save_raw("no_auth_approved_fetch", {"snapshot": snap.model_dump(mode="json")})
            check("fetch: status succeeded", snap.status == "succeeded", snap.status)
            check("fetch: amount matches in minor units", snap.amount_minor == AMOUNT_MINOR,
                  snap.amount_minor)  # fmt: skip
            check("fetch: currency USD", snap.currency == "USD", snap.currency)
            check(
                "fetch: reference echoes ours", snap.reference == request.reference, snap.reference
            )
            print(f"     fee_minor={snap.fee_minor}")
            found = await provider.find_charge_by_reference(reference=request.reference)
            check("lookup by reference finds the same charge",
                  found is not None and found.provider_ref == result.provider_ref)  # fmt: skip
            charged_ref = result.provider_ref

        # 2) refund that charge, then read it back (async in production: any non-error state is valid)
        if charged_ref:
            try:
                refund = await provider.refund(
                    charge_id=charged_ref, amount_minor=500, currency="USD",
                    reason="defect", idempotency_ref=f"ci-{uuid.uuid4().hex}",
                )  # fmt: skip
                save_raw("refund_create", {"status": refund.status, "raw": refund.raw})
                check("refund: accepted (pending, succeeded) or a business rejection (failed)",
                      refund.status in ("pending", "succeeded", "failed"), refund.status)  # fmt: skip
                print(f"     refund status={refund.status} failure={refund.failure}")
                if refund.provider_ref:
                    snap_r = await provider.fetch_refund(
                        refund_id=refund.provider_ref, currency="USD"
                    )
                    save_raw("refund_fetch", {"snapshot": snap_r.model_dump(mode="json")})
                    check("refund read-back: amount in minor units", snap_r.amount_minor == 500,
                          snap_r.amount_minor)  # fmt: skip
                    check("refund read-back: names the charge", snap_r.charge_id == charged_ref,
                          snap_r.charge_id)  # fmt: skip
            except Exception as exc:  # noqa: BLE001
                check("refund call", False, f"{type(exc).__name__}: {str(exc)[:200]}")

    # 3) bank steps: record exactly which next_action the sandbox returns
    for name, key, expected in (
        ("auth_3ds", "scenario:auth_3ds&issuer:approved", {"redirect_url"}),
        ("auth_pin", "scenario:auth_pin&issuer:approved", {"requires_pin"}),
        ("auth_avs", "scenario:auth_avs&issuer:approved", {"requires_additional_fields"}),
    ):
        got = await scenario(name, key)
        if got:
            _p, _r, result = got
            kind = (result.next_action or {}).get("type")
            check(f"{name}: requires_action with {sorted(expected)}",
                  result.status == "requires_action" and kind in expected, (result.status, kind))  # fmt: skip
            if kind == "redirect_url":
                check("auth_3ds: the redirect url is https",
                      str(result.next_action.get("url", "")).startswith("https://"))  # fmt: skip

    # 4) declined. The sandbox IGNORES an unknown issuer value and approves, so use values from
    # flutterwave_docs/docs/testing.md ("Mocking Different Issuer Responses").
    for issuer in ("insufficient_funds", "do_not_honor", "expired_card"):
        got = await scenario(f"declined_{issuer}", f"scenario:no_auth&issuer:{issuer}")
        if got:
            _p, _r, result = got
            check(f"declined ({issuer}): failed with a short code, no provider free text",
                  result.status == "failed" and bool(result.failure) and len(result.failure) <= 40,
                  (result.status, result.failure))  # fmt: skip


if __name__ == "__main__":
    asyncio.run(main())
    registry.set_provider(None)
    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        raise SystemExit(1)
    print("\nALL SANDBOX CHECKS PASSED")
