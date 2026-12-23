# Deployment plan for AVORA, Designers Task Scheduler and Quotation System

**Decision** — Reuse the existing Hetzner CX23 for a private trial. Hold production until the release, recovery and capacity checks below pass. Keep the office systems authoritative until cutover.

**Scope** — One Ubuntu server, Docker Compose, Caddy, three staff web applications, one PostgreSQL 16 cluster with three databases, persistent uploads and one AVORA sync worker. A server outage affects all three apps. Recovery depends on a working off-server copy and a person available to restore it.

Start from the [staging instructions](../../deploy/hetzner/README.md), [Compose file](../../deploy/hetzner/compose.yaml) and [backup script](../../deploy/hetzner/backup.sh). The checklist describes planned work. Record results against the exact release tested.

## 1. Establish the baseline

**Owner — server administrator**

- [ ] Record existing services, startup jobs, listening ports, firewall rules, disk use and peak memory. The latest screenshot shows 1.2 GiB available, 23 GiB free on disk and no swap. The WhatsApp bot was removed from root's PM2 list. Its files and session data may remain. Identify any remaining workloads before removing anything. Keep the old bot separate from Scheduler's WhatsApp integration.
- [ ] Run these read-only checks on the server. In `top`, press lowercase `q` to exit. Repeat during a busy period.

~~~sh
free -h
df -h
top -o RES
ss -tulpn
systemctl list-units --type=service --state=running
systemctl list-timers --all
~~~

- [ ] Verify which databases each live app actually uses. Scheduler can fall back to SQLite. If SQLite holds current records, migrate and reconcile them in isolation before switching to PostgreSQL. Record database sizes, upload paths, file counts, staff concurrency, largest typical export and expected monthly growth. Local upload samples total about 427 MiB. Live database sizes remain unknown.
- [ ] Name the release lead, backup operator and staff approvers. Agree on staff hostnames, access policy, maintenance window, maximum downtime and acceptable data loss. Confirm Germany hosting is acceptable for company data.

**Exit** — Inventory complete, ownership clear, enough space for images, live data, temporary restores, backup staging and growth. If space is tight, rehearse on a separate temporary host.

## 2. Prepare a reproducible release

**Owner — application developer**

- [ ] Review uncommitted work in all three repositories. Include required untracked migrations, shared workflow files and quotation utilities. Exclude secrets, database files, purchase backups, uploads, logs and WhatsApp sessions. Record all three commit IDs and built image digests together.
- [ ] Fix [Scheduler packaging](../../deploy/hetzner/Dockerfile.scheduler). The enquiries router needs `/app/client/src/workflowStatuses.json` at startup. Include it in the final image or relocate the shared file and update every importer.
- [ ] Fix [Quotation packaging](../../deploy/hetzner/Dockerfile.quotation). Include the runtime imports for `productUtils.js`, `optionRevision.js`, `quotationProofs.js`, their dependencies and the client module configuration. Verify the export logo. Exercise save, revision and export inside the final image.
- [ ] Pass both `VITE_SCHEDULER_URL` and `VITE_QUOTATION_URL` into the [dashboard build](../../deploy/hetzner/Dockerfile.dashboard). Test HTTPS links to records and protected images. The current quotation fallback uses port 7500 while Compose serves 7000 internally.
- [ ] Build Linux images outside the 4 GB server where possible. Pin tested dependencies, use lockfiles and keep the previous release available. Run all frontend builds, AVORA type checks and backend tests, Quotation client and server tests, plus Scheduler startup and permission tests. Run PostgreSQL integration tests against disposable copies only. Confirm no test uses office database credentials.

**Exit** — Clean checkout builds and starts all final images without source mounts. All required tests pass, including real PostgreSQL sync and quotation reviews.

## 3. Secure staff access and infrastructure

**Owners — developer and server administrator**

- [ ] Revoke the SMTP credential committed in Scheduler's old deployment script. Remove it from source, review repository access and rotate any reused credentials. Retire the script. Stop logging OTPs and remove test endpoints.
- [ ] Fix Scheduler plaintext password storage and comparison. Migrate existing accounts to salted password hashes, force resets for exposed passwords and remove passwords from API responses. Verify Quotation legacy passwords are migrated. Test sign-in, reset, logout and revoked access.
- [ ] Enforce server-side sessions and role checks on Scheduler routes, uploads and Socket.IO rooms. Derive identity from the verified session. Test anonymous and wrong-role access to staff records, accounts, edits and exports. Restrict origins, rate-limit login and OTP requests, and enforce secure cookies behind the trusted proxy.
- [ ] Patch Ubuntu. Confirm key-based administrator access in a second session before restricting SSH. Restrict SSH to approved sources. Keep staging on loopback through SSH. Install Docker Engine and Compose. Set log rotation and restart policies. Review all existing listeners, including printing on port 631.
- [ ] Add a production Compose override and Caddy configuration for three staff hostnames. Route dashboard requests to its existing web service, Scheduler to port 5050 and Quotation to 7000. Persist certificate storage. Restrict staff access through company VPN or an identity gateway. Publish only required web ports and restricted administration access. Keep PostgreSQL and app ports private. Verify IPv4 and IPv6 exposure.
- [ ] Store private environment files outside Git with restricted permissions. Use distinct app database owners, read-only source accounts and worker accounts with limited outbox acknowledgement rights. Set production AVORA secrets, origins and database URLs. Set matching review tokens and internal review URL `http://quotation:7000`. Validate Scheduler PostgreSQL configuration at startup.

**Exit** — Approved users can sign in over HTTPS. Unauthorized users cannot retrieve business records or attachments. Database and internal service ports are unreachable externally.

## 4. Rehearse migration and recovery privately

**Owners — database operator and release lead**

- [ ] Back up all three databases, roles, uploads and configuration. Encrypt the off-server copy. Verify checksums and restore to isolated databases with separate credentials. Keep staging disconnected from live sources. Disable reminders, Scheduler jobs, Tally, outbound mail, WhatsApp and feedback imports. Block outbound delivery during tests.
- [ ] Review every pending migration. [AVORA revision e1f2a3b4c5d6](../../backend/alembic/versions/e1f2a3b4c5d6_remove_follow_ups.py) deletes follow-up records, dates and notifications. Archive affected data and confirm retention requirements with the business owner before applying it. A downgrade recreates empty structures. Recovery requires the archive or full backup.
- [ ] Restore databases under their respective owners. Verify sequences, triggers, outboxes, grants and schema versions. Apply missing Scheduler migrations through 005 and Quotation migrations through 006 in dependency order. Check restored history before rerunning any SQL. Apply AVORA migrations through the reviewed release head. Verify Scheduler workflow fields and quotation review tables.
- [ ] Restore uploads to the three mapped directories. Convert Windows attachment paths to the matching Linux paths. Compare counts and hashes. Test representative CAD files, images, videos, PDFs and export templates.
- [ ] Confirm the following commands target the isolated Compose project from `AVORA/deploy/hetzner`. Run after source migrations and archive approval. Use backfill only when historical mirrors are missing. Investigate reconciliation differences before enabling continuous polling.

~~~sh
docker compose run --rm avora alembic upgrade head
docker compose up -d avora dashboard scheduler quotation
docker compose --profile sync run --rm sync python run_sync_worker.py once
docker compose --profile sync run --rm sync python run_sync_worker.py reconcile
~~~

- [ ] Compare source and destination row counts, highest IDs, recent changes, quotation revisions, invoices, payments and outstanding balances. Record differences and resolve them. Rehearse recovery from the off-server backup on a clean target and time each step.

**Exit** — Staff approve reconciled data. Restore finishes within the agreed recovery window. No staging job affects production.

## 5. Test real workflows and server capacity

**Owners — staff leads and administrator**

| Area | Required evidence |
|---|---|
| Scheduler | Create and assign an enquiry, change workflow stage, upload a file, verify live notifications and permission boundaries. |
| Quotation | Save multiple options, request a revision, approve, reopen saved history and compare Excel and Word exports against approved totals. |
| AVORA | Confirm Scheduler changes, quotation comments, production, completion, payments and reports match their sources. Verify protected attachment links. |
| Integrations | Test controlled recipients for OTP and WhatsApp. Verify Tally connectivity over a protected route, time zone, Google feedback and hosted feedback when used. Prevent duplicate sends. |
| Recovery | Restart services in staging. Confirm persistent files, database reconnects, worker catch-up and no duplicate events. |

**Proposed trial thresholds** — Run all services together for at least 30 minutes at expected peak concurrency. Include simultaneous exports, uploads, sync and a backup. Measure from the office. Aim for at least 750 MiB available RAM, no memory kills or sustained swapping, CPU below 80% on average, 25% disk free and ordinary screens loading within three seconds for 95% of requests. Verify staff accept export times. Record peak values and sync delay.

If the trial fails, identify the bottleneck, trim unnecessary services and retest. Upgrade to 8 GB for persistent memory pressure. Check CPU and storage separately. Swap can absorb short spikes. Do not count it as usable RAM.

## 6. Switch staff over

**Owner — release lead**

1. Confirm a tested backup, release IDs, rollback owner, maintenance deadline, DNS access and staff approval. Prepare hostnames and certificates. Keep new staff writes blocked.
2. Freeze office writes and stop old workers, schedulers and outbound jobs. Record final IDs and balances. Take coordinated final dumps and copy changed uploads. Preserve the office installation unchanged for rollback.
3. Restore into clean production databases and volumes. Repeat the rehearsed migrations, path fixes, grants and reconciliation. Exclude all trial records. Start the tested images and verify health.
4. Enable exactly one sync worker using `docker compose --profile sync up -d sync`. Confirm both sources process new events. Check HTTPS, login, file access, reports and totals before staff access.
5. Switch staff links or DNS. Open writes on the new server only. Enable approved jobs one at a time. Verify one controlled delivery and confirm old jobs remain stopped.
6. Monitor through the first full business day. Record sign-off from Design, Accounts and Management before retiring the old environment.

**Rollback triggers** — Missing data, incorrect totals, authorization failures, broken staff login, repeated restarts or a missed cutover deadline.

- **Before new writes**, stop new workers, restore old routing and reopen the preserved office system. Restart only the old jobs.
- **After new writes**, freeze both sides. Preserve new databases, uploads and event logs. Reconcile new transactions and external deliveries before switching back. If replay is unsafe, keep writes frozen and restore service on the new system. Never overwrite new transactions with an older dump.

## 7. Operate and maintain

- [ ] Schedule the backup script, automate encrypted off-server transfer and alert on failures. Keep private configuration and role credentials separately. The script omits role passwords and WhatsApp session state. Document secure re-pairing. Remove local backup copies only after verifying remote copies.
- [ ] Proposed retention is seven daily and four weekly off-server copies. Nightly backups alone can lose up to a day of work. If that exceeds the agreed limit, add more frequent backups or PostgreSQL continuous archiving and matching upload protection before launch.
- [ ] Monitor external HTTPS, database readiness, available memory, disk growth, restarts, failed sync events, oldest pending event and last successful backup. Test alert delivery. Assign an owner for incidents.
- [ ] Review capacity after one week. Test restores monthly and rehearse rollback before schema changes. For every release, repeat image tests, back up, deploy pinned versions and record the outcome.

**Release record** — Store the three commit IDs, image digests, migration versions, backup location and checksum, measured restore time, peak resource use, staff approvals, cutover time and rollback decision. Keep secrets out of this record.
