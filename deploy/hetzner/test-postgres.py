"""Exercise release migrations and dump recovery in a disposable loopback PostgreSQL cluster."""
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
scheduler = root.parent / "Designers Task Scheduler"
quotation = root.parent / "Quotation System"
pg = Path(os.environ.get("PG_BIN", "C:/Program Files/PostgreSQL/16/bin"))
env = {k:v for k,v in os.environ.items() if not k.startswith("PG")}
env.update(PGUSER="postgres", PGPASSWORD=secrets.token_hex(20), PGHOST="127.0.0.1",
           PGDATABASE="postgres", REVIEW_DB_TEST="1", APP_ENV="test", PGCLIENTENCODING="UTF8")

def run(*args, cwd=root):
    subprocess.run(args, cwd=cwd, env=env, check=True)

with tempfile.TemporaryDirectory(prefix="pgtest-") as tmp:
    folder = Path(tmp)
    key = folder / "pw"
    key.write_text(env["PGPASSWORD"])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        env["PGPORT"] = str(sock.getsockname()[1])
    env["AVORA_TEST_PG_PORT"] = env["PGPORT"]
    url = "postgresql://postgres:{PGPASSWORD}@127.0.0.1:{PGPORT}/postgres".format(**env)
    env.update(DATABASE_URL=url, SCHEDULER_SYNC_DATABASE_URL=url, QUOTATIONS_SYNC_DATABASE_URL=url, APP_ENV="test")
    data = folder / "data"
    run(pg/"initdb", "-U", "postgres", "-A", "scram-sha-256", "--pwfile", key, "-D", data, "-E", "UTF8", "--locale=C")
    run(pg/"pg_ctl", "-D", data, "-l", folder/"log", "-o", "-h 127.0.0.1 -p "+env["PGPORT"], "-w", "start")
    try:
        run("node", "--test", "tests/auth.test.js", "tests/quotationReviews.test.js", "tests/optionTotals.test.js", cwd=quotation/"server")
        run("node", "-e", """
const {Client} = require('pg');
const migrate = require('./server/scripts/migratePasswords');
const {verify} = require('./server/services/passwords');
const assert = require('node:assert/strict');
(async () => {
 const db = new Client();
 await db.connect();
 try {
  await db.query("CREATE TEMP TABLE users(id int, password text); INSERT INTO users VALUES (1,'trial')");
  assert.equal(await migrate(db),1);
  assert.equal(await migrate(db),0);
  assert.ok(verify('trial',(await db.query('SELECT password FROM users')).rows[0].password));
 } finally {await db.end();}
})().catch(e=>{console.error(e);process.exitCode=1});
""", cwd=scheduler)
        run(sys.executable, "-m", "alembic", "upgrade", "head", cwd=root/"backend")
        run(pg/"createdb", "-T", "postgres", "avora")
        for name, schema in [("designers_task_scheduler", "test-scheduler.sql"), ("quotations_software", "test-quotation.sql")]:
            run(pg/"createdb", name)
            run(pg/"psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", name, "-f", Path(__file__).with_name(schema))
        for name in ["avora", "designers_task_scheduler", "quotations_software"]:
            run(pg/"pg_dump", "-Fc", "-f", folder/"backup.dump", name)
            run(pg/"createdb", "restored_" + name)
            run(pg/"pg_restore", "--exit-on-error", "--single-transaction", "-d", "restored_" + name, folder/"backup.dump")
        run(pg/"psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "restored_avora", "-c", "SELECT version_num FROM alembic_version")
        run(pg/"psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "restored_designers_task_scheduler", "-c", "SELECT count(*) FROM users")
        run(pg/"psql", "-X", "-v", "ON_ERROR_STOP=1", "-d", "restored_quotations_software", "-c", "SELECT count(*) FROM quotations")
        env.update(TEMP=tmp, TMP=tmp, PATH=str(pg) + os.pathsep + env["PATH"])
        run(sys.executable, "-m", "pytest", "backend/tests/test_cross_app_sync.py", "-q", "--tb=short", "-p", "no:cacheprovider")
    finally:
        run(pg/"pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
