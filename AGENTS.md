# Paintacles backend

FastAPI backend for Paintacles, a seasonal design storefront. The owner creates the designs; this
service syncs the catalog, takes orders and payments (Flutterwave), and fulfils orders through a
print supplier. Customers browse and buy finished products: there is no photo upload and no product
customiser.

## Layout

- `main.py`: composition root only. Routers are mounted under `/api/v1`.
- `domains/<name>/`: one folder per domain (models, schemas, service, router).
- `core/`: configuration, database, security, rate limiting, boot checks.
- `shared/`: provider adapters and helpers used across domains.
- `workers/`: taskiq worker, scheduler and the sweep functions.
- `docs/api/`: the contract for each domain, written for frontend developers.
- `docs/cron/`: the contract for the scheduled work, written for the cron repo (see the rule below).
- `tests/`: pytest (`uv run pytest`); lint and format with `uv run ruff check .` and `uv run ruff format .`.

Skills for backend work are in `.agents/skills/` (`.claude/skills` points at them). Read the one that
matches the task before writing code.

## Related repositories

- `paintacles/cron`: the Cloudflare Worker that calls this API's `/internal/*` routes on a schedule
  and serves a status page. It reads a copy of `docs/cron/`.
- The storefront is a separate SvelteKit app on Cloudflare Pages. It talks only to this backend.

## Rule: changes to scheduled work must reach the cron repo

The cron repo is a clock built from `docs/cron/jobs.json`. If you add, rename, remove or re-time a
scheduled job, or change what a job does, returns or needs, you **must**, in the same change:

1. update `docs/cron/jobs.json` and `docs/cron/jobs.md`;
2. run `python scripts/sync_cron_docs.py <path to a cron checkout>` and open a pull request in
   `paintacles/cron` with the copy;
3. say in this repo's pull request that the cron repo needs a matching pull request.

`docs/cron/` is edited here and only here. In the cron repo it is a read-only copy. The
`tests/test_cron_manifest.py` test fails if the routes or `workers/scheduler.py` and the manifest
disagree. Full rules: `docs/cron/README.md`.

## Customer-facing copy

Anything a customer reads (emails, the landing page, error messages shown to shoppers) never uses
the phrase "print on demand" and never names the fulfilment partner. The partner is named only in the
Terms of Service.

## API contract

When a route's request, response or errors change, update the matching file in `docs/api/` in the
same change.

<!-- trail:start -->
## Trail — repo context graph

This repo is indexed in `.trail/cache/`: small linked markdown nodes that explain each
system and carry exact file:line spans, kept in sync with the code through git.

For ANY task here — understanding how something works, finding where code lives,
or scoping a change — get context from the graph before grepping or opening
source files. Re-ask freely (it's cheap) and reuse literal identifiers you
already have (symbol, error string, file name) as the query. New to this repo?
Run `trail map` first — a token-budgeted orientation (dir clusters, hubs,
hotspots), no LLM, no key.

- Run `trail ask "<your question>" --source` → ranked nodes with the relevant
  code spans inlined (each hit's ≤8-line crux by default; `--full` for whole
  definitions when the crux isn't enough). Match the tool to the task shape:
  for understanding or editing, the top node IS the answer — cite its
  `covers:` file:line spans and edit straight from `--source`. For
  exhaustive tasks ("every occurrence / every caller of this pattern"), ranked
  results are top-N, not complete — run `trail grep "<literal>"` instead
  (exhaustive over indexed files, grouped by enclosing symbol), falling back
  to raw `grep -rn` only for unindexed files.
- `trail skeleton <file>` → every definition's signature + span, ~10× cheaper
  than reading the file; use it to skim an API surface.
- `trail callers <symbol>` gives precomputed, exact edges — who calls this.
  Add `--direction out` for what it calls, or `--depth N` to walk
  transitively for the full blast radius. For structural questions, skip
  ranking and use this directly.
- Or browse: `.trail/cache/INDEX.md` lists every node; follow the links.
- Monorepos and folders of multiple repos rank fairly across sub-projects —
  hits carry `[scope/]` labels naming which one they're from. Narrow with
  `trail ask "<task>" --in <scope>/` once you know where you're working.

If a returned span is truncated ("+N more lines"), open the file at that exact
range before finalizing. Only open source files when a node genuinely lacks a
needed detail, and then at the exact file:line the node points to — never
re-read whole files.

After big code changes, refresh the graph with `trail build` (deterministic,
no API key, $0).
<!-- trail:end -->
