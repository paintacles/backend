"""docs/cron/jobs.json must describe what the API and its scheduler actually do.

The cron Worker (paintacles/cron) builds its schedule from a copy of this file, so a job that is
added, re-timed or removed in the backend without updating docs/cron/ would silently change what
runs. These tests make that a failing build instead. See docs/cron/README.md.
"""

import json
import re
from pathlib import Path

import pytest

from main import app

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "docs/cron/jobs.json").read_text())
JOBS = MANIFEST["jobs"]
GUIDE = (ROOT / "docs/cron/jobs.md").read_text()
SCHEDULER = (ROOT / "workers/scheduler.py").read_text()


def _public_routes() -> set[tuple[str, str]]:
    """Every route the cron can call: the /internal ones, plus the two health probes.

    Read from the OpenAPI schema, as tests/test_docs_contract.py does: included routers are
    nested, so app.routes does not list their paths."""
    out: set[tuple[str, str]] = set()
    for path, methods in app.openapi()["paths"].items():
        if path.startswith("/internal/") or path in ("/health", "/ready"):
            out |= {(method.upper(), path) for method in methods}
    return out


def test_every_callable_route_is_listed_and_every_listed_job_exists():
    listed = {(j["method"], j["path"]) for j in JOBS}
    assert listed == _public_routes(), (
        "docs/cron/jobs.json and the API's /internal, /health and /ready routes disagree: "
        "update the manifest (and docs/cron/jobs.md) in the same change"
    )


def test_every_scheduled_worker_job_matches_its_manifest_schedule():
    scheduled = dict(
        re.findall(r'await \w+\.(\w+)\.schedule_by_cron\(source, "([^"]+)"\)', SCHEDULER)
    )
    listed = {j["worker_task"]: j["cron"] for j in JOBS if j["worker_task"]}
    assert scheduled == listed, (
        "workers/scheduler.py and docs/cron/jobs.json disagree on a job or its schedule: "
        "update docs/cron/ in the same change"
    )


def test_every_job_is_described_in_the_guide():
    for job in JOBS:
        assert f"`{job['id']}`" in GUIDE, f"docs/cron/jobs.md does not describe `{job['id']}`"
    for line in GUIDE.splitlines():
        match = re.match(r"^#### `([a-z-]+)`", line)
        if match:
            assert match.group(1) in {j["id"] for j in JOBS}, (
                f"the guide describes a removed job: {match.group(1)}"
            )


def test_the_manifest_is_well_formed():
    assert MANIFEST["version"] == 1
    ids = [j["id"] for j in JOBS]
    assert len(set(ids)) == len(ids)
    assert len({j["path"] for j in JOBS}) == len(JOBS)
    for job in JOBS:
        assert job["group"] in MANIFEST["groups"], job["id"]
        assert job["kind"] in ("pull", "sweep", "probe"), job["id"]
        assert job["method"] in ("GET", "POST"), job["id"]
        assert len(job["cron"].split()) == 5, job["id"]
        assert job["secret"] == job["path"].startswith("/internal/"), job["id"]
        assert job["summary"].strip(), job["id"]
        if job["kind"] == "sweep":
            assert job["path"] == f"/internal/sync/{job['id']}", job["id"]


@pytest.mark.parametrize("job", [j for j in JOBS if j["kind"] == "sweep"], ids=lambda j: j["id"])
def test_a_sweep_runs_no_more_than_once_a_minute(job):
    # The cron Worker ticks once a minute, so a finer schedule could not be honoured.
    minute = job["cron"].split()[0]
    assert minute != "*" or job["kind"] == "pull", job["id"]
