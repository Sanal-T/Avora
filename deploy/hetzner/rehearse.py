"""Exercise fresh read-only office dumps on a separate password-protected loopback cluster."""
import os
import secrets
import socket
import subprocess
import tempfile
from pathlib import Path

from bootstrap import DB, create_config, grants, role_sql
from office import apps, dump, inventory, pg, query
from relocate import target_path


def exercise():
    before = inventory()
    with tempfile.TemporaryDirectory(prefix="release-") as tmp:
        folder = Path(tmp)
        keys = create_config(folder)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        if int(port) <= 5432:
            raise RuntimeError("Expected ephemeral test port")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        env.update(PGHOST="127.0.0.1", PGUSER="postgres", PGPORT=port, PGDATABASE="postgres",
                   PGPASSWORD=keys["postgres"], PGCLIENTENCODING="UTF8")

        def run(name, *args, **kwargs):
            return subprocess.run([pg / name, *args], env=env, check=True, **kwargs)

        def sql(database, statement):
            return run("psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-d", database,
                       input=statement.encode(), stdout=subprocess.PIPE).stdout.decode().splitlines()

        key = folder / "pw"
        key.write_text(keys["postgres"])
        data = folder / "pg"
        run("initdb", "-U", "postgres", "-A", "scram-sha-256", "--pwfile", key,
            "-D", data, "-E", "UTF8", "--locale=C", stdout=subprocess.DEVNULL)
        run("pg_ctl", "-D", data, "-l", folder / "log", "-o", "-h 127.0.0.1 -p " + port, "-w", "start")
        try:
            if sql("postgres", "SHOW port") != [port]:
                raise RuntimeError("Test cluster mismatch")
            sql("postgres", role_sql(keys))
            for app, db in DB.items():
                with tempfile.TemporaryFile(dir=tmp) as file:
                    dump(app, file)
                    file.seek(0)
                    run("pg_restore", "--no-owner", "--no-privileges", "--role", app, "-d", db,
                        "--exit-on-error", "--single-transaction", stdin=file)
                sql(db, grants(app))
                for row in before[app][0]:
                    table, count = row.split("|")
                    if sql(db, f'SET ROLE {app}; SELECT count(*) FROM "{table}"') != [count]:
                        raise RuntimeError(f"Source changed or count mismatch: {app} {table}")
                if app == "avora":
                    for row in sql(db, "SELECT storage_path, file_size FROM attachments"):
                        old, size = row.rsplit("|", 1)
                        if target_path(old, apps[app][0] / "uploads").stat().st_size != int(size):
                            raise RuntimeError("Attachment size mismatch")
                else:
                    if sql(db, """SELECT has_column_privilege('reader','users','password','SELECT'),
                                has_column_privilege('worker','users','password','SELECT'),
                                has_column_privilege('worker','sync_outbox_events','acked_at','UPDATE'),
                                has_table_privilege('reader','sync_outbox_events','UPDATE')""") != ["f|f|t|f"]:
                        raise RuntimeError("Unexpected cross-app permission")
                    sql(db, "SET ROLE worker; SELECT event_id FROM sync_outbox_events LIMIT 0")
                    sql(db, "SET ROLE reader; SELECT id FROM " +
                        ("quotations" if app == "quotation" else "enquiries_register") + " LIMIT 0")
                    url = f"postgresql://{app}:{keys[app]}@127.0.0.1:{port}/{db}"
                    subprocess.run(["node", "server/scripts/migratePasswords.js", "--apply"],
                                   env=dict(env, SCHEDULER_MIGRATION_URL=url),
                                   cwd=apps["scheduler"][0].parent, check=True)
                    if sql(db, "SELECT count(*) FROM users WHERE coalesce(password,'')<>'' AND password NOT LIKE 'scrypt$%'") != ["0"]:
                        raise RuntimeError("Legacy password conversion failed")
                print("Restored and verified", app, flush=True)
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    exercise()
