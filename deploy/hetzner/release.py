"""Build a private, code-only release from the three working trees."""
import hashlib
import tarfile
from pathlib import Path

here = Path(__file__).resolve().parent
root = here.parents[1]
scheduler = root.parent / "Designers Task Scheduler"
quotation = root.parent / "Quotation System"
assets = {".css", ".glb", ".html", ".ico", ".jpg", ".js", ".jsx", ".json",
          ".png", ".svg", ".ts", ".tsx", ".wasm"}
node = ["client/package.json", "client/package-lock.json", "client/index.html",
        "client/*.config.js", "client/src/**/*", "client/public/**/*",
        "server/routes/**/*.js", "server/services/**/*.js", "server/migrations/*.sql",
        ".dockerignore"]
spec = {
    root: ["package.json", "package-lock.json", "vite.config.ts", "tsconfig*.json",
           "index.html", "src/**/*", ".dockerignore", "backend/.dockerignore",
           "backend/Dockerfile", "backend/requirements.txt", "backend/alembic.ini",
           "backend/run_sync_worker.py", "backend/alembic/**/*.py", "backend/alembic/*.mako",
           "backend/app/**/*.py"] + ["deploy/hetzner/" + f for f in (
               "Caddyfile", "Caddyfile.https", "compose.yaml", "compose.https.yaml",
               "Dockerfile.dashboard", "Dockerfile.quotation", "Dockerfile.scheduler",
               "bootstrap.py", "relocate.py", "install.sh", "backup.sh", "nightly.py", "backup.service", "backup.timer", "encrypted-backup.sh")],
    scheduler: node + ["package.json", "package-lock.json", "server/index.js", "server/database.js",
                       "server/database.pg.js", "server/defaultOrgStructure.json",
                       "server/scripts/migratePasswords.js"],
    quotation: node + ["server/package.json", "server/package-lock.json", "server/server.js",
                       "server/db.js", "server/utils/**/*.js"],
}


def sources():
    for project, patterns in spec.items():
        for pattern in patterns:
            files = sorted(p for p in project.glob(pattern) if p.is_file())
            if not files:
                raise FileNotFoundError(project / pattern)
            for p in files:
                path = p.relative_to(project)
                if p.is_symlink() or not p.resolve().is_relative_to(project.resolve()):
                    raise ValueError(f"Unexpected link {p}")
                if any(part.startswith(".") and part != ".dockerignore" for part in path.parts):
                    raise ValueError(f"Unexpected hidden file {p}")
                if pattern.endswith("**/*") and p.suffix.lower() not in assets:
                    raise ValueError(f"Review unexpected asset {p}")
                if "uploads" in path.parts and not (project == scheduler and
                        path.as_posix().startswith("client/public/uploads/") and p.suffix == ".glb"):
                    raise ValueError(f"Unexpected upload {p}")
                yield p, f"{project.name}/{path.as_posix()}"


def build():
    out = here / "release"
    out.mkdir(exist_ok=True)
    archive = out / "interext.tar.gz"
    pending = archive.with_suffix(".partial")
    files = dict(sources())
    with tarfile.open(pending, "w:gz") as tar:
        for p, name in files.items():
            tar.add(p, name, recursive=False)
    with tarfile.open(pending) as tar:
        if tar.getnames() != list(files.values()) or not all(f.isfile() for f in tar):
            raise ValueError("Archive contents do not match release manifest")
        for p, name in files.items():
            if tar.extractfile(name).read() != p.read_bytes():
                raise ValueError(f"File changed during packaging: {name}")
    pending.replace(archive)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (out / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
    print(len(files), "files verified", digest)


if __name__ == "__main__":
    build()
