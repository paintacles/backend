# Ops — `/internal` (unversioned)

Serverless cron surface. Every route needs `X-Task-Secret: $TASK_PULL_SECRET`
(401 without it, 503 when unconfigured). These mirror the worker-mode taskiq
crons 1:1 — same run functions, inline execution.

| Worker cron | Serverless route | Schedule |
|---|---|---|
| `sync.reconcile_fulfillments` hourly | `POST /internal/tasks/pull` (queued rows) + `POST /internal/sync/reconcile-fulfillments` | hourly |
| `sync.printify_availability` every 15 min | `POST /internal/sync/printify-availability` | `*/15 * * * *` |

Example (cron-job.org / GitHub Actions / systemd — any external cron):

```bash
curl -XPOST https://YOUR_API/internal/sync/printify-availability \
  -H "X-Task-Secret: $TASK_PULL_SECRET"
```

Responses are the sweep reports (`{swept, flags_changed, levels_written,
failed}` / `{swept, advanced, failed}`). Per-item failures dead-letter to
`dead_letters`; rows never 500-loop the cron.
