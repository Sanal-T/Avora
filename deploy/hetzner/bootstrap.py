"""First installation on a new private Ubuntu host. Never run on office databases."""
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = {"avora": "avora", "scheduler": "designers_task_scheduler", "quotation": "quotations_software"}
PORT = {"avora": 15173, "scheduler": 15050, "quotation": 17000}
COMPOSE = ["docker", "compose", "-p", "interext", "-f", "compose.yaml"]
EXEC = COMPOSE + ["exec", "-T", "postgres"]
STAGE = Path("/opt/interext/incoming")


def create_config(folder):
    keys = {k: secrets.token_hex(32) for k in ["postgres", *DB, "reader", "worker", "bridge"]}
    origins = {k.upper() + "_URL": f"http://127.0.0.1:{v}" for k, v in PORT.items()}

    def url(app, role):
        return f"postgresql://{role}:{keys[role]}@postgres:5432/{DB[app]}"

    def sources(role):
        return {"SCHEDULER_SYNC_DATABASE_URL": url("scheduler", role),
                "QUOTATIONS_SYNC_DATABASE_URL": url("quotation", role)}

    configs = {
        ".env": {**origins, "COMPOSE_PROJECT_NAME": "interext"},
        ".env.postgres": {"POSTGRES_USER": "postgres", "POSTGRES_PASSWORD": keys["postgres"]},
        ".env.avora": {"DATABASE_URL": url("avora", "avora"), **sources("reader"),
                       "SECRET_KEY": secrets.token_hex(48), "ADMIN_PASSWORD": secrets.token_hex(24),
                       "CORS_ORIGINS": origins["AVORA_URL"], "QUOTATION_REVIEW_TOKEN": keys["bridge"],
                       "QUOTATION_REVIEW_API_URL": "http://quotation:7000"},
        ".env.sync": sources("worker"),
        ".env.scheduler": {"DATABASE_URL": url("scheduler", "scheduler")},
        ".env.quotation": {"PGHOST": "postgres", "PGPORT": "5432", "PGUSER": "quotation",
                           "PGPASSWORD": keys["quotation"], "PGDATABASE": DB["quotation"],
                           "QUOTATION_REVIEW_TOKEN": keys["bridge"]},
    }
    for name, values in configs.items():
        with (folder / name).open("x", encoding="ascii", newline="\n") as f:
            for key, value in values.items():
                f.write(f"{key}={value}\n")
    return keys


def role_sql(keys):
    lines = [f"CREATE ROLE {role} LOGIN PASSWORD '{keys[role]}';" for role in (*DB, "reader", "worker")]
    for owner, database in DB.items():
        lines += [f"CREATE DATABASE {database} OWNER {owner};",
                  f"REVOKE ALL ON DATABASE {database} FROM PUBLIC;"]
        if owner != "avora":
            lines.append(f"GRANT CONNECT ON DATABASE {database} TO reader, worker;")
    return "\n".join(lines)


def grants(app):
    sql = """REVOKE CREATE ON SCHEMA public FROM PUBLIC;
    REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
    """
    if app == "avora":
        return sql
    tables = ("tasks, enquiries_register, complaints_register, accounts_work_confirmed, accounts_quotations, accounts_purchases"
              if app == "scheduler" else "quotations, quotation_activity_logs")
    sql += f"""
    GRANT USAGE ON SCHEMA public TO reader, worker;
    GRANT SELECT ON {tables} TO reader, worker;
    GRANT SELECT ON sync_record_versions, sync_outbox_events TO worker;
    GRANT UPDATE (acked_at, ack_attempt_count, last_error) ON sync_outbox_events TO worker;
    """
    if app == "scheduler":
        sql += """
        GRANT SELECT (id, name) ON users TO reader;
        GRANT SELECT (id, name, role, specialization, department, email, phone, status, reports_to_id, created_at)
          ON users TO worker;
        GRANT SELECT (id, user_id, employee_code, designation, department, employment_type, work_shift,
          work_location, reporting_manager, joining_date, updated_at) ON employee_profiles TO worker;
        """
    return sql


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def sql(db, statements):
    return run(*EXEC, "psql", "-XqAt", "-U", "postgres", "-d", db, "-v", "ON_ERROR_STOP=1",
               input=statements.encode(), stdout=subprocess.PIPE).stdout.decode().splitlines()


def unpack(archive, dest):
    with tarfile.open(archive) as tar:
        for f in tar:
            if Path(f.name).is_absolute() or not f.isfile() or not (dest / f.name).resolve().is_relative_to(dest.resolve()):
                raise ValueError("Unsafe file in uploads archive")
            tar.extract(f, dest, filter="data")


def prepare():
    if Path(".env").exists() or Path("data").exists():
        raise SystemExit("Existing installation detected. Refusing to initialize again.")
    if run("docker", "volume", "ls", "-q", "--filter", "name=interext_pgdata",
           stdout=subprocess.PIPE).stdout.strip():
        raise SystemExit("Existing database volume detected.")
    keys = create_config(HERE)
    for app in [*DB, "scheduler-whatsapp", "scheduler-mail", "quotation-mail"]:
        Path("data", app).mkdir(parents=True, mode=0o700)
    run(*COMPOSE, "--profile", "sync", "config", "--quiet")
    for service in ["avora", "dashboard", "scheduler", "quotation", "sync"]:
        run(*COMPOSE, "--profile", "sync", "build", service)
    run(*COMPOSE, "up", "-d", "--wait", "--wait-timeout", "180", "postgres")
    sql("postgres", role_sql(keys))
    Path(".prepared").touch(exist_ok=False)


def restore():
    if not Path(".prepared").exists() or Path(".restore-started").exists():
        raise SystemExit("Expected a prepared server with empty databases. No restore attempted.")
    manifest = json.loads((STAGE / "manifest.json").read_text())
    for app in DB:
        for suffix in [".dump", ".tar"]:
            name = app + suffix
            with (STAGE / name).open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != manifest["sha256"][name]:
                    raise ValueError("Incomplete transfer " + name)
        with (STAGE / (app + ".dump")).open("rb") as f:
            run(*EXEC, "pg_restore", "--list", stdin=f, stdout=subprocess.DEVNULL)
        if sql(DB[app], "SELECT count(*) FROM pg_tables WHERE schemaname='public'") != ["0"]:
            raise SystemExit("Restore target is populated")
    Path(".restore-started").touch(exist_ok=False)
    for app, db in DB.items():
        unpack(STAGE / (app + ".tar"), Path("data", app))
        with (STAGE / (app + ".dump")).open("rb") as f:
            run(*EXEC, "pg_restore", "-U", "postgres", "--role", app, "-d", db,
                "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction", stdin=f)
        for row in manifest["counts"][app]:
            name, count = row.split("|")
            if not name.replace("_", "").isalpha() or sql(db, f'SELECT count(*) FROM "{name}"') != [count]:
                raise ValueError(f"Row count mismatch in {app}")
        sql(db, grants(app))
    run(*COMPOSE, "run", "--rm", "--no-deps", "avora", "alembic", "upgrade", "head")
    run(*COMPOSE, "run", "--rm", "--no-deps", "avora", "python", "/app/relocate.py")
    # The two staff apps share the same password format. Use only the target owners.
    def settings(name):
        return dict(line.split("=", 1) for line in Path(".env." + name).read_text().splitlines())
    urls = [settings("scheduler")["DATABASE_URL"],
            "postgresql://quotation:" + settings("quotation")["PGPASSWORD"] + "@postgres:5432/quotations_software"]
    for url in urls:
        run(*COMPOSE, "run", "--rm", "--no-deps", "-e", "SCHEDULER_MIGRATION_URL",
            "scheduler", "node", "server/scripts/migratePasswords.js", "--apply",
            env=dict(os.environ, SCHEDULER_MIGRATION_URL=url))
    run(*COMPOSE, "up", "-d", "--wait", "--wait-timeout", "240", "avora", "dashboard", "scheduler", "quotation")
    verify()
    run(*COMPOSE, "--profile", "sync", "run", "--rm", "--no-deps", "sync", "python", "run_sync_worker.py", "once")
    run(*COMPOSE, "--profile", "sync", "up", "-d", "sync")
    run("bash", "backup.sh", "/var/backups/interext")
    Path(".verified").touch(exist_ok=False)
    unit = Path("/etc/systemd/system/interext-local.service")
    unit.write_text("[Unit]\nDescription=Private Interext recovery copy\nAfter=docker.service\n"
                    "[Service]\nType=oneshot\nUMask=0077\nWorkingDirectory=" + str(HERE) +
                    "\nExecStart=/usr/bin/python3 nightly.py\n")
    unit.with_suffix(".timer").write_text(Path("backup.timer").read_text())
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "interext-local.timer")
    for app in DB:
        for suffix in (".dump", ".tar"):
            (STAGE / (app + suffix)).unlink()
    (STAGE / "manifest.json").unlink()


def verify():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port, health, protected in [(5173, "health", "auth/me"), (5050, "ready", "tasks"), (7000, "ready", "quotes")]:
        base = f"http://127.0.0.1:{port}"
        with opener.open(base, timeout=10) as r:
            if "text/html" not in r.headers.get("Content-Type", ""):
                raise RuntimeError("Frontend unavailable")
        with opener.open(base + "/api/" + health, timeout=10) as r:
            if json.load(r)["status"] not in ("ok", "ready"):
                raise RuntimeError("Readiness check failed")
        try:
            opener.open(base + "/api/" + protected, timeout=10)
        except urllib.error.HTTPError as exc:
            if exc.code not in (401, 403):
                raise
        else:
            raise RuntimeError("Missing access check")
        print("Verified", port)


if __name__ == "__main__":
    if HERE != Path("/opt/interext/AVORA/deploy/hetzner") or os.geteuid() != 0:
        raise SystemExit("Use only on the new server under /opt/interext")
    os.chdir(HERE)
    os.umask(0o077)
    {"prepare": prepare, "restore": restore, "verify": verify}[sys.argv[1]]()
