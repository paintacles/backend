"""Every recommendation write by an admin leaves an audit row naming the admin; the one public
write (the anonymous view beacon) is deliberate."""

from domains.admin.deps import current_admin
from domains.catalog.recommendation_router import router
from tests.test_catalog_audit import _depends_on, _mutating

PUBLIC_WRITES = {"/catalog/products/{product_id}/view"}


def test_every_admin_recommendation_write_takes_the_acting_admin():
    routes = _mutating(router)
    admin = [r for r in routes if r.path not in PUBLIC_WRITES]
    assert len(admin) == 2  # a count to make a new route a deliberate decision
    assert [r.path for r in admin if not _depends_on(r, current_admin)] == []
    assert {r.path for r in routes} - {r.path for r in admin} == PUBLIC_WRITES


def test_the_public_view_beacon_asks_for_no_identity():
    (beacon,) = [r for r in _mutating(router) if r.path in PUBLIC_WRITES]
    assert [dep.call.__name__ for dep in beacon.dependant.dependencies] == ["get_db"]
    assert [p.name for p in beacon.dependant.query_params + beacon.dependant.header_params] == []
