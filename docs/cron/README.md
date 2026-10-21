# Cron docs

What the API's scheduled work is, written so that someone who has never read the backend can run
and extend the scheduler (the `paintacles/cron` repo, a Cloudflare Worker).

| File | What it is |
|---|---|
| `jobs.md` | The guide: every job, what it does, why it matters, how to read its result. |
| `jobs.json` | The machine-readable job list: id, group, method, path, schedule, whether it needs the secret. The cron Worker reads this file directly, so it is the schedule. |
| `README.md` | This file: who owns what and how changes travel. |

## Who owns this folder

**The backend owns it.** The scheduled work is defined here (in `workers/scheduler.py` and
`domains/ops/router.py`), so this is where the description lives.

- **Backend repo (`paintacles/backend`):** read and write. This is the only place these files are
  edited.
- **Cron repo (`paintacles/cron`):** a **read-only copy** at `docs/cron/`. Never edit it there. A
  change is made in the backend and copied over (see below). The cron Worker builds its schedule
  from the copy, so an edit there would be overwritten and would silently disagree with the API.
- If the cron side needs something the API does not offer (a new route, a different schedule, a new
  field), open an issue in `paintacles/backend` describing it. Do not work around it in the cron repo.

## When the backend changes a scheduled job, it must update this folder

Any of these is a change to the cron contract:

- adding, removing or renaming a `/internal/*` route, or `/health` or `/ready`;
- changing a schedule in `workers/scheduler.py`;
- changing what a job does, what it returns, or what breaks if it stops;
- changing the secret or rate limit that guards the routes.

For each one, in the same pull request:

1. Update `jobs.json` (add, change or remove the job).
2. Update `jobs.md` (the guide and the job table).
3. Run the sync (below) so the cron repo gets the copy, and open the pull request there.
4. Say in the backend pull request description that the cron repo needs a matching pull request.

`tests/test_cron_manifest.py` fails if the routes or schedules and `jobs.json` disagree, or if a job is
missing from `jobs.md`, so a change cannot be merged without this folder.

## Sync

```
python scripts/sync_cron_docs.py ../cron           # copy docs/cron/ into the cron checkout
python scripts/sync_cron_docs.py ../cron --check   # exit 1 if the cron checkout is out of date
```

The script overwrites `<cron>/docs/cron/` with this folder (and removes files that no longer exist
here). Commit the result in the cron repo on its own branch and open a pull request there. After it
merges, the Worker must be redeployed for a new schedule to take effect.

## `jobs.json` fields

| Field | Meaning |
|---|---|
| `id` | Short stable name, also the last part of the path for sweeps. Never reused. |
| `label` | Human name shown on the status page. |
| `group` | One of the names in the top-level `groups` list (this order is the display order). |
| `kind` | `pull` (runs queued tasks), `sweep` (a scheduled backstop or clean-up) or `probe` (a public health check). |
| `method`, `path` | The request to make. |
| `cron` | Five-field cron expression, **UTC**. |
| `secret` | `true` if the call needs the `X-Task-Secret` header; `false` for the public probes. |
| `worker_task` | The name of the equivalent job in worker mode (`workers/scheduler.py`), or `null`. |
| `summary` | One sentence, shown as a tooltip. |
