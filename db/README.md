# Database (Neon PostgreSQL)

`schema.sql` creates the full VeboxAI schema. It is idempotent (`IF NOT EXISTS`)
and safe to re-apply.

## Apply

**Neon SQL editor:** copy the file contents and run once in the console.

**psql:**

```bash
psql "$DATABASE_URL" -f backend/vebox/schema.sql
```

## Design notes (quota-smart persistence)

| Concern | Decision |
|---|---|
| Write amplification | App-layer **batch writer**: messages are enqueued in RAM and flushed every 5 s / 50 rows — never per token |
| Storage budget | Neon Free = 1 GB/project; message `content` is truncated to 8k chars, summaries preferred for old turns |
| Scale-to-zero | Connections are opened lazily and retried; cold starts cost a few hundred ms and happen on first query after idle |
| Egress | Admin telemetry is aggregated in RAM and served directly by the engine — the dashboard never runs heavy SQL over the public network |
| Soft quotas | `messages` indexes support a single cheap `count(*)` per user per day for the friendly daily limit |

See `docs/ARCHITECTURE.md` for how the store fits into the system.
