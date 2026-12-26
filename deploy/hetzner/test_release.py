import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap
import launch
import nightly
from relocate import target_path


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_credentials_and_origins(self):
        keys = bootstrap.create_config(self.root)
        self.assertEqual(len(keys), len(set(keys.values())))
        for name in ["scheduler", "quotation", "avora", "sync"]:
            values = (self.root / (".env." + name)).read_text()
            self.assertNotIn(keys["postgres"], values)
            self.assertEqual(keys["worker"] in values, name == "sync")
            self.assertEqual(keys["bridge"] in values, name in ["quotation", "avora"])
        for local, remote in launch.PORTS:
            self.assertIn("http://127.0.0.1:" + str(local), (self.root / ".env").read_text())
            self.assertIn(f"127.0.0.1:{remote}", (bootstrap.HERE / "install.sh").read_text())
        with self.assertRaises(FileExistsError):
            bootstrap.create_config(self.root)

    def test_upload_roundtrip_and_relocation(self):
        base = self.root / "uploads"
        file = base / "feedback/photo.png"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"fixture")
        archive = self.root / "files.tar"
        with patch.dict(launch.apps, {"fixture": (self.root,)}):
            with archive.open("w+b") as stream:
                launch.uploads("fixture", {"feedback/photo.png": (7, file.stat().st_mtime_ns)}, stream)
                self.assertEqual(len(launch.checksum(stream)), 64)
        dest = self.root / "restored"
        bootstrap.unpack(archive, dest)
        self.assertEqual(target_path(r"D:\backend\uploads\feedback\photo.png", dest).read_bytes(), b"fixture")
        with self.assertRaises(ValueError):
            target_path(r"D:\uploads\..\files.tar", dest)

    def test_unsafe_archive(self):
        archive = self.root / "files.tar"
        with tarfile.open(archive, "w") as tar:
            tar.addfile(tarfile.TarInfo("../escape"))
        with self.assertRaises(ValueError):
            bootstrap.unpack(archive, self.root / "restored")

    def test_cutover_checks_source_twice(self):
        initial = {name: (["users|1"], {}) for name in bootstrap.DB}
        calls = []
        def fake_run(args, **kwargs):
            calls.append((args[-1], kwargs.get("input")))
        with patch.object(launch, "run", fake_run), patch.object(launch, "dump"), \
                patch.object(launch, "inventory", side_effect=[initial, {}, initial, initial]):
            with self.assertRaises(RuntimeError):
                launch.transfer(["ssh"], "abc")
            self.assertFalse(any("bootstrap.py restore" in c[0] for c in calls))
            launch.transfer(["ssh"], "abc")
            self.assertEqual(len(json.loads(calls[-2][1])["sha256"]), 6)
            self.assertIn("bootstrap.py restore", calls[-1][0])

    def test_partial_backups_are_preserved(self):
        folder = self.root / "20260101-020000"
        folder.mkdir()
        self.assertFalse(nightly.complete(folder))
        for name in nightly.FILES:
            (folder / name).touch()
        self.assertTrue(nightly.complete(folder))
        (folder / "unknown").touch()
        self.assertFalse(nightly.complete(folder))

    def test_restore_rejects_reuse(self):
        with patch.object(bootstrap.Path, "exists", return_value=True):
            with self.assertRaises(SystemExit):
                bootstrap.restore()


if __name__ == "__main__":
    unittest.main()
