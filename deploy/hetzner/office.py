"""Read-only checks and streaming backups of the three local office databases."""
import os
import subprocess
from pathlib import Path

from dotenv import dotenv_values

root = Path(__file__).resolve().parents[2]
pg = Path(os.environ.get("PG_BIN", "C:/Program Files/PostgreSQL/16/bin"))
apps = {
    "avora": (root / "backend", "avora", "users", "attachments"),
    "scheduler": (root.parent / "Designers Task Scheduler/server", "designers_task_scheduler", "users", "tasks", "enquiries_register", "complaints_register", "employee_profiles", "accounts_purchases", "accounts_work_confirmed", "accounts_quotations"),
    "quotation": (root.parent / "Quotation System/server", "quotations_software", "users", "quotations", "quotation_activity_logs"),
}


def connection(app):
    from sqlalchemy.engine import make_url
    folder, database, *_ = apps[app]
    config = dotenv_values(folder / ".env")
    if app == "quotation":
        values = {k: config.get(k) for k in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE")}
        values["PGPORT"] = values["PGPORT"] or "5432"
    else:
        url = make_url(config["DATABASE_URL"])
        if url.get_backend_name() != "postgresql":
            raise ValueError("Expected PostgreSQL")
        values = dict(PGHOST=url.host, PGPORT=str(url.port or 5432), PGUSER=url.username,
                      PGPASSWORD=url.password, PGDATABASE=url.database)
    if values["PGHOST"] not in ("127.0.0.1", "localhost") or values["PGDATABASE"] != database or not all(values.values()):
        raise ValueError(f"Check the local {app} connection settings")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    return dict(env, **values, PGHOSTADDR="127.0.0.1", PGCONNECT_TIMEOUT="5",
                PGOPTIONS="-c default_transaction_read_only=on", PGCLIENTENCODING="UTF8")


def query(app, sql):
    return subprocess.check_output([pg / "psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-c", sql],
                                   env=connection(app), encoding="utf8").splitlines()


def inventory():
    result = {}
    for app, (base, database, *tables) in apps.items():
        version = int(query(app, "SHOW server_version_num")[0])
        if version >= 170000:
            raise ValueError(f"{database} needs a newer PostgreSQL target")
        counts = query(app, " UNION ALL ".join(f"SELECT '{t}',count(*) FROM public.{t}" for t in tables))
        uploads = base / "uploads"
        if not uploads.is_dir() or uploads.is_symlink():
            raise ValueError(f"Missing or linked {app} uploads")
        files = {}
        for path in uploads.rglob("*"):
            if path.is_symlink() or not path.resolve().is_relative_to(uploads.resolve()):
                raise ValueError("Unexpected upload link")
            if path.is_file():
                stat = path.stat()
                files[path.relative_to(uploads).as_posix()] = (stat.st_size, stat.st_mtime_ns)
        result[app] = (counts, files)
        print(app, "PostgreSQL", version // 10000, len(counts), "tables checked,", len(files), "files")
    return result


def dump(app, stream):
    subprocess.run([pg / "pg_dump", "-w", "-Fc", "--no-owner", "--no-acl", "--lock-wait-timeout=10s"],
                   env=connection(app), stdout=stream, check=True)


if __name__ == "__main__":
    inventory()
