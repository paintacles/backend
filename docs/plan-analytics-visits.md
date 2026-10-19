# Build Plan: Analytics release 2 (anonymous visit context)

Status: built (2026-10-19) on branch `indigo/analytics-visits-build`; see "Build notes" at the end.
Governing rules: `.agents/references/principles.md`, the FastAPI skills in `.claude/skills/`, and the
"Visit context" section of `docs/analytics/spec.md`. Where this plan and the spec disagree, the spec wins.
Builds on release 1 (`docs/plan-analytics.md`, merged first).

Scope: one public beacon route that adds one to a daily counter, two more admin insights that read the
counters, and a retention sweep. This is the only part of analytics that writes, so it is the only part
that needs a table, a migration, a public route and a scheduled job. No other domain changes.

---

## What the build must prove

| Promise in the spec | How the build keeps it |
|---|---|
| Only day, device class, system family, country are stored | The table has exactly those columns plus a count; no free text column exists |
| Labels come from closed lists decided by the server | Two pure functions map the request to enums; the route accepts no body |
| No IP, raw browser description, cookie or identifier is kept | The route reads the headers it needs, returns, and passes nothing else to storage; a test inspects every column of every row written |
| A visit is never its own row | The write is an upsert that adds one to a counter |
| Bots are not counted | A crawler list in `classify.py`; recognized bots return the same empty success as a real visit, so the response never says whether the visit counted |
| Old tallies are deleted | A daily sweep removes rows past 26 months |

## Decisions this plan assumes

| # | Decision | Default |
|---|---|---|
| V1 | Route | `POST /api/v1/analytics/visits`, no body, returns `204`. Public, unauthenticated |
| V2 | Country source | The header named by setting `VISITOR_COUNTRY_HEADER` (default `CF-IPCountry`), accepted only when it is two ASCII letters; otherwise `unknown`. Trusted only when `TRUSTED_PROXY_HEADER` is configured, as for rate limiting, so a direct caller cannot choose a country |
| V3 | Browser classification | A small in-repo parser over the `User-Agent` header, no new dependency. Anything unrecognized is `other` |
| V4 | Rate limit | A new `visits` surface, per client address, so one source cannot inflate a tally; the address is used by the limiter only and never stored |
| V5 | Retention | 26 months |
| V6 | Month used by the read | The month of the tally's day (UTC) |
| V7 | Minimum group size | Unchanged: 10 visits, applied per (group, month) after summing days |

---

## Build tasks

1. Add `VisitDevice`, `VisitSystem` enums and `classify_agent()` in `domains/analytics/classify.py`
   Need: the server, not the client, decides the labels.
   Build: `VisitDevice` (`mobile`, `tablet`, `desktop`, `other`), `VisitSystem` (`android`, `ios`, `windows`, `macos`, `linux`, `other`), `classify_agent(user_agent: str | None) -> tuple[VisitDevice, VisitSystem] | None` returning `None` for a recognized crawler. Pure, no I/O, input length capped before parsing.
   Touches: `domains/analytics/classify.py`

2. Add `visitor_country()` in `domains/analytics/classify.py`
   Need: the country must come from the edge, and only as a clean code.
   Build: read the configured header, return the upper-cased code when it is exactly two ASCII letters and not `XX` or `T1`, else `unknown`; return `unknown` when no trusted proxy header is configured.
   Touches: `domains/analytics/classify.py`, `core/config.py` (one accessor for `VISITOR_COUNTRY_HEADER`)

3. Add the `VisitTally` model in `domains/analytics/models.py`
   Need: one row per day and label set, holding a count.
   Build: columns `day` (date), `device`, `system`, `country` (2-3 chars), `visits` (integer, `>= 1`), primary key on the first four, no id and no timestamps. Enums stored as constrained strings. Register the model in the import list the migration tooling reads.
   Touches: `domains/analytics/models.py`, the model registration import

4. Write the Alembic migration for `visit_tallies`
   Need: the table must exist in every environment.
   Build: one revision creating the table with the primary key and a `visits > 0` check, downgrade drops it. Chain it after the current single head.
   Touches: `alembic/versions/<new>_analytics_visit_tallies.py`

5. Add `record_visit()` in `domains/analytics/repository.py`
   Need: a visit adds to a counter and nothing else.
   Build: `INSERT ... ON CONFLICT (day, device, system, country) DO UPDATE SET visits = visits + 1`, dialect aware like the existing insert helper; flushes only.
   Touches: `domains/analytics/repository.py`

6. Add `report_visit()` in `domains/analytics/service.py`
   Need: classification, bot skipping and the write belong in one place.
   Build: `report_visit(db, user_agent, country_header_value, today)` classifies, returns without writing for a bot, else calls `record_visit`. Returns nothing, so the route cannot reveal whether the visit counted.
   Touches: `domains/analytics/service.py`

7. Add `POST /analytics/visits` in `domains/analytics/visit_router.py`
   Need: the storefront needs one beacon.
   Build: no request body model (extra input is ignored), `@limit("visits")`, reads only `User-Agent` and the country header, calls `service.report_visit`, returns `204`. Mount it in `main.py` with the `/api/v1` prefix.
   Touches: `domains/analytics/visit_router.py`, `main.py`, `core/rate_limit.py` (the `visits` surface)

8. Add `visits_by_device` and `visits_by_country` readers
   Need: the two new insights.
   Build: `repository.visits_by_device()` and `visits_by_country()` select `day` plus labels and the count over the range and return samples weighted by `visits`; extend `InsightName` with the two names and `InsightUnit` with `visits`; register them in the service table. The minimum group size sums visits per (group, month).
   Touches: `domains/analytics/repository.py`, `domains/analytics/schemas.py`, `domains/analytics/service.py`

9. Add the retention sweep `analytics.prune_visits`
   Need: tallies older than 26 months must not linger.
   Build: a function that deletes rows with `day` before the cutoff in bounded batches, registered in the scheduler and the serverless sweep surface like the other sweeps, returning `{swept}`.
   Touches: `domains/analytics/sweeps.py`, `workers/scheduler.py`, `domains/ops/router.py`

10. Add the release 2 tests in `tests/test_analytics_visits.py`
    Need: every promise in the table above needs a test that fails when it is broken.
    Build: one test per validation task below, reusing `tests/analytics_support.py`.
    Touches: `tests/test_analytics_visits.py`, `tests/analytics_support.py`

11. Update `docs/api/analytics.md` and `docs/api/ops.md`
    Need: the contract doc must describe the beacon, the two insights and the sweep.
    Build: the beacon section (public, `204`, no body, rate limited, the privacy note for frontend developers), the two insight rows, the `VISITOR_COUNTRY_HEADER` setting in the deployment notes, a changelog entry.
    Touches: `docs/api/analytics.md`, `docs/api/ops.md`, `docs/api/README.md`

---

## Verification tasks (read the code, trace the flow)

12. Verify nothing identifying can reach storage
    Check: `record_visit` receives only a day, two enums and a country code; no header value or address is passed on.
    Method: read `visit_router.py`, `service.report_visit` and `record_visit`.

13. Verify the country cannot be chosen by the caller
    Check: with no trusted proxy header configured the country is `unknown`; with one configured only the edge's value is read.
    Method: read `visitor_country()` against `core/rate_limit.py: client_ip`.

14. Verify the beacon cannot be used to learn anything
    Check: a bot and a real visit return the same status and body; an unrecognized agent returns the same too.
    Method: read the route and service return paths.

15. Verify the table can hold nothing personal
    Check: no column is free text; every stored string is constrained to a closed list or a two or three character code.
    Method: read the model and the migration.

16. Verify nothing outside analytics changed beyond what is listed
    Check: the diff touches only `domains/analytics/`, the migration, the listed settings and scheduler lines, `main.py`, and docs and tests.
    Method: `git diff --stat` against the base.

## Validation tasks (execute)

17. Post visits with known agents and call `visits_by_device`
    Input: 10 visits each from an Android phone, an iPhone, a Windows desktop and an iPad, plus 3 from a rare browser.
    Expected: groups `mobile/android`, `mobile/ios`, `desktop/windows`, `tablet/ios` at 10 each; the rare browser group `other/other` withheld.
    Validates: 1, 5, 6, 7, 8

18. Post visits with edge country headers and call `visits_by_country`
    Input: 10 visits with country `US`, 10 with `gb` (lower case), 3 with `ZZZ`, 3 with no header, 3 with `US` sent directly while no trusted proxy header is set.
    Expected: `US` and `GB` at 10, `unknown` summed from the rest and withheld or shown by its total, `ZZZ` never a label.
    Validates: 2, 8, 13

19. Post a bot visit and check nothing is counted, nothing differs
    Input: a known crawler agent and a real browser agent.
    Expected: both return `204` with an empty body; only the browser visit changes the counters.
    Validates: 1, 6, 14

20. Inspect every stored row after a mixed batch of visits
    Input: visits carrying an address header, cookies, a referrer and a long agent string.
    Expected: every row has only the four labels and a count, and no value contains any of the input strings.
    Validates: 3, 5, 12, 15

21. Hit the beacon past its rate limit
    Input: more requests than the `visits` limit from one address, then one from another address.
    Expected: `429` with `Retry-After` for the first address after the limit; the other address succeeds; the counter grew by only the allowed visits.
    Validates: 7

22. Run the retention sweep
    Input: tallies dated 27, 26 and 1 months ago.
    Expected: the 27 month old tally is deleted; the others stay; a second run deletes nothing.
    Validates: 9

23. Call the two new insights as every refused caller
    Input: no token, a customer token, a 400 day range.
    Expected: `401`, `403`, `422`; one audit record for a successful read.
    Validates: 8

24. Run the new tests on PostgreSQL and run the full checks
    Input: the new tests under `PAINT_TEST_DB_URL` pointing at PostgreSQL, then `ruff check`, `ruff format --check`, the whole suite, and `alembic upgrade head` followed by `alembic check` on PostgreSQL.
    Expected: the same results on both databases, clean lint and format, no drift, one migration head.
    Validates: 1 to 11

---

Total: 11 build tasks + 5 verifications + 8 validations = 24 tasks.

---

## Build notes

Differences found while building:

- The `country` column is `String(7)`, not 2 to 3 characters, because the stored label `unknown` is seven.
- `Sample` gained a `weight` so a tally row stands for its visits; the minimum group size sums weights.
- `classify.py` rejects the edge's non-country codes `XX`, `T1` and `ZZ` as well as anything that is
  not exactly two letters.
- A request with no browser description is classified `other/other`, as the spec says for an
  unclassifiable browser; only a recognized crawler is skipped.
- The prune sweep deletes one day at a time and handles at most 400 days per run.

## Verification results

| Task | Result |
|---|---|
| 12 Nothing identifying reaches storage | `report_visit` passes only the UTC day, two enum values and a country code to `record_visit`. A test sends an address, cookie, referrer, token and a long agent and inspects the stored row |
| 13 The caller cannot choose the country | `visitor_country` returns `unknown` unless `TRUSTED_PROXY_HEADER` is set, and accepts only exactly two letters other than `XX`, `T1`, `ZZ`. Tested directly and through the route |
| 14 The beacon reveals nothing | The route returns `204` with an empty body on every path, and the service returns nothing. A test compares a crawler's and a browser's status, body and header names |
| 15 The table holds nothing personal | Five columns, none free text; device and system are constrained by check constraints and country is at most seven characters. The migration matches the model (`alembic check` is clean) |
| 16 Scope of the change | `domains/analytics/`, the migration, `main.py`, `core/config.py` (one accessor), `core/rate_limit.py` (the `visits` surface), the ops route, scheduler and sync task, `.env.example`, `alembic/env.py` and `tests/conftest.py` (model registration), the docs and the tests |
