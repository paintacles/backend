"""Audit actor convention: accepted scopes pass, everything else raises."""

import pytest

from shared.audit import admin, check_actor, customer, provider, system, task


def test_valid_actors():
    assert customer("123") == "customer:123"
    assert admin("op") == "admin:op"
    assert provider("printful") == "provider:printful"
    assert task("sync.reconcile") == "task:sync.reconcile"
    assert system("seed") == "system:seed"


def test_invalid_actors_rejected():
    for bad in ("", "nonscope:x", "admin:", "admin:a:b", "customer:ok!", "ADMIN:x"):
        with pytest.raises(ValueError):
            check_actor(bad)
