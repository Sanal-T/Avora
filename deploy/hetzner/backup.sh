#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
backup_root="${1:?Pass a private absolute backup directory}"
stamp="$(date -u +%Y%m%d-%H%M%S)"
mkdir -p -- "$backup_root"
pending="$(mktemp -d "$backup_root/.incomplete.XXXXXXXX")"
compose=(docker compose -f compose.yaml)
for database in avora designers_task_scheduler quotations_software; do
    "${compose[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$1"' sh "$database" > "$pending/$database.dump"
    "${compose[@]}" exec -T postgres pg_restore --list < "$pending/$database.dump" > /dev/null
done
"${compose[@]}" exec -T postgres sh -c 'pg_dumpall -U "$POSTGRES_USER" --globals-only --no-role-passwords' > "$pending/postgres-globals.sql"
tar -czf "$pending/uploads.tar.gz" -C data avora scheduler quotation
(cd "$pending" && sha256sum -- *.dump postgres-globals.sql uploads.tar.gz > SHA256SUMS)
mv -T -- "$pending" "$backup_root/$stamp"
printf 'Backup complete: %s\n' "$backup_root/$stamp"
