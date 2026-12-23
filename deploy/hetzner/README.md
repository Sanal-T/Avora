# Hetzner staging

This Compose file is for private testing with restored copies only. Keep all three database hosts and both sync URLs inside the staging network. Never reuse office environment files. The sync worker can acknowledge events, and migrations can remove records. Keep the sync profile off until you verify its targets. Use separate project and data directories for each environment.

Set `SCHEDULER_URL` and `QUOTATION_URL` in the Compose shell before building. Use exact browser origins without trailing slashes. Defaults match the localhost tunnel below. Both Node services use their respective origins for CORS. Compose requires PostgreSQL settings and disables scheduled reminders, video imports, Scheduler jobs and automatic Tally sync even if the service environment files enable them. Leave Google credentials, SMTP and messaging credentials unset. These switches do not block manual requests. Isolate staging from external delivery services.

For a future HTTPS deployment set `SECURE_COOKIES=true` in both Node service environments and restrict `TRUSTED_PROXY` to the actual proxy address. Keep direct ports private. Full Scheduler authorization is still pending. This bundle must stay private.

Run `docker compose --profile sync config --quiet` after provisioning private settings. Build each service separately. Check `docker compose ps` and test the three browser URLs. Scheduler health confirms process availability only. Test a database-backed enquiry read separately. Test Quotation option editing and document exports with synthetic records.

Place the three source folders next to each other with their current names: `AVORA`, `Designers Task Scheduler`, and `Quotation System`. Use the current working copies, including the sync migrations and Scheduler link changes. Exclude `.env` files, local databases, uploads, WhatsApp sessions, and dependency caches from source transfers. Transfer database dumps and upload backups separately over SSH.

## Private deployment

Use Ubuntu with Docker and the Compose plugin. Run commands from `AVORA/deploy/hetzner`. Build images one at a time on the 4 GB server, or build them on another Linux machine. Keep staging bound to loopback. Use an SSH tunnel for review:

```sh
ssh -L 5173:127.0.0.1:5173 -L 5050:127.0.0.1:5050 -L 7000:127.0.0.1:7000 <ssh-user>@<server>
```

Create private environment files there with permissions `0600`. Use unique secrets and URL encode passwords in database URLs.

| File | Variables |
| --- | --- |
| `.env.postgres` | `POSTGRES_USER=postgres`, `POSTGRES_PASSWORD` |
| `.env.avora` | `APP_ENV=production`, `DATABASE_URL` for `avora`, `SCHEDULER_SYNC_DATABASE_URL` for `designers_task_scheduler`, `QUOTATIONS_SYNC_DATABASE_URL` for `quotations_software`, `SECRET_KEY`, `ADMIN_PASSWORD`, `CORS_ORIGINS=http://localhost:5173`, `ENABLE_BACKGROUND_REMINDERS=false` |
| `.env.scheduler` | `DATABASE_URL` for `designers_task_scheduler`, `SCHEDULER_BACKGROUND_JOBS=false` |
| `.env.quotation` | `PGHOST=postgres`, `PGPORT=5432`, `PGUSER`, `PGPASSWORD`, `PGDATABASE=quotations_software`, `TALLY_AUTO_SYNC_ENABLED=false` |
| `.env.sync` | Override the two source URLs with worker credentials that can acknowledge events in the outbox. |

Use `postgres` as the database hostname inside Compose. Use separate PostgreSQL login roles for each owning app and separate reader and worker roles for AVORA's two sources. Give the reader SELECT on the tables used by AVORA. Give the worker the source SELECT access it needs and UPDATE on `sync_outbox_events` for acknowledgements. Keep the cluster administrator credentials out of all application files.

For quotation reviews, set `QUOTATION_REVIEW_TOKEN` to the same private random secret (at least 32 characters) in `.env.avora` and `.env.quotation`. Set `QUOTATION_REVIEW_API_URL=http://quotation:7000` in `.env.avora`. Quotation System initializes migration `005_quotation_reviews.sql` when the review API first runs. Its database role must be able to create the review tables and trigger, or the migration must be applied by the owning database role before startup.

1. Run `docker compose up -d postgres`. Create the three databases and roles, with each database owned by its app role. Keep PostgreSQL internal to Compose.
2. Restore each custom archive into the matching database with `pg_restore --exit-on-error --single-transaction --no-owner --no-privileges --role=<app-role>`. Connect as the cluster administrator for the restore. Preserve the restored tables, sequences, triggers, outboxes and migration history. Apply source SQL migrations only when missing.
3. Copy the backed-up server uploads to `data/avora`, `data/scheduler` and `data/quotation`. On the restored AVORA database, update any Windows absolute paths in the attachment table to the matching files under `/app/uploads`, and verify the files exist. Start with an empty `data/scheduler-whatsapp` for staging.
4. Build the application images. Run `docker compose run --rm avora alembic upgrade head`, then `docker compose up -d avora dashboard scheduler quotation`. Check the three apps over the SSH tunnel. Keep Google feedback credentials unset.
5. Run one sync cycle against staging with `docker compose --profile sync run --rm sync python run_sync_worker.py once`. Confirm the source event and AVORA mirror for each app. Then enable the worker with `docker compose --profile sync up -d sync`.

Before staff cutover, confirm Production and Completed status changes appear in AVORA, reconciled Accounts totals match, a saved quotation revision appears, and attachments open. Check CPU, RAM and response times while all apps are running. Put production routes behind HTTPS and company access controls before opening any listener beyond loopback. Build the AVORA dashboard with the production `SCHEDULER_URL`, and update AVORA's production CORS setting. Run the final database and upload copy during a coordinated write freeze.

Apply or rerun the production timestamp migration from `AVORA/deploy/hetzner`:

```sh
docker compose exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d designers_task_scheduler' < "../../../Designers Task Scheduler/server/migrations/002_production_added_at.sql"
```

The migration records when enquiries enter Production and fills missing timestamps for completed enquiries when the outbox contains the transition. Existing timestamps are preserved. Enquiries without a recorded production transition still show **Not recorded** in Avora.

## Backups

Run `bash backup.sh /var/backups/interext` from a scheduled server job. Each completed folder contains three database dumps, PostgreSQL role definitions without passwords, an archive of the three upload directories, and checksums. Copy completed folders over SSH to the office PC and keep the private environment files in a separate encrypted backup. Check the hashes and rehearse a restore before relying on the schedule. The script does not delete old backups, so set retention once the office copy is confirmed.
