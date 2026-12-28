"""Create a private recovery copy before expiring older local copies."""
import re
import subprocess
from pathlib import Path

ROOT = Path("/var/backups/interext")
FILES = {"avora.dump", "designers_task_scheduler.dump", "quotations_software.dump",
         "postgres-globals.sql", "uploads.tar.gz", "SHA256SUMS"}


def complete(folder):
    return (re.fullmatch(r"\d{8}-\d{6}", folder.name) and folder.is_dir() and not folder.is_symlink()
            and {p.name for p in folder.iterdir()} == FILES
            and all(f.is_file() and not f.is_symlink() for f in folder.iterdir()))


if __name__ == "__main__":
    if not Path(".verified").is_file():
        raise SystemExit("Unverified installation")
    subprocess.run(["bash", "backup.sh", ROOT], check=True)
    copies = sorted(filter(complete, ROOT.iterdir()), reverse=True)
    for folder in copies[7:]:
        for name in FILES:
            (folder / name).unlink()
        folder.rmdir()
