"""Rebase restored attachment paths only after verifying every file on the target."""
from pathlib import Path, PureWindowsPath


def target_path(old, root):
    parts = PureWindowsPath(old).parts
    if len(parts) < 3 or parts[-3].lower() != "uploads":
        raise ValueError("Unrecognized attachment path")
    path = root.joinpath(*parts[-2:]).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Missing or unsafe attachment file")
    return path


if __name__ == "__main__":
    from sqlalchemy import text
    from app.db.session import engine
    if engine.url.host != "postgres" or engine.url.database != "avora":
        raise SystemExit("Expected the restored AVORA container database")
    with engine.begin() as conn:
        for row in conn.execute(text("SELECT id,storage_path,file_size FROM attachments")):
            path = target_path(row.storage_path, Path("/app/uploads"))
            if path.stat().st_size != row.file_size:
                raise ValueError("Attachment size mismatch")
            if row.storage_path != str(path):
                conn.execute(text("UPDATE attachments SET storage_path=:path WHERE id=:id"),
                             {"path": str(path), "id": row.id})
