"""Audit actor convention, enforced — not documented-and-hoped.

Every ledgered event carries an actor of the form <scope>:<id>:
- customer:<uuid> — the buyer who caused it
- admin:<uuid|token-sub> — the operator who caused it
- provider:<name> — a POD provider webhook or sync
- sync:<name> — a reconciliation sweep (provider status polling)
- task:<name> — a background task
- system:<name> — seeds, migrations backfills, tests

record_event (orders.repository) is the choke point: every order,
payment, fulfillment, webhook-dispatch, and admin mutation funnels
through it, and it rejects unattributed actors loudly.
"""

import re

_ACTOR_RE = re.compile(r"^(customer|admin|provider|sync|task|system):[A-Za-z0-9_.@-]{1,255}$")


def check_actor(actor: str) -> str:
    if not _ACTOR_RE.match(actor):
        raise ValueError(
            f"actor must match <scope>:<id> (customer|admin|provider|task|system): {actor!r}"
        )
    return actor


def customer(customer_id: object) -> str:
    return check_actor(f"customer:{customer_id}")


def admin(subject: str) -> str:
    return check_actor(f"admin:{subject}")


def provider(name: str) -> str:
    return check_actor(f"provider:{name}")


def task(name: str) -> str:
    return check_actor(f"task:{name}")


def system(name: str) -> str:
    return check_actor(f"system:{name}")
