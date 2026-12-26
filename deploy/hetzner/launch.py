"""Run manually at the office after the server has been purchased."""
import argparse
import hashlib
import ipaddress
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path

from bootstrap import DB, HERE, STAGE
from office import apps, dump, inventory

REMOTE = "/opt/interext/AVORA/deploy/hetzner"
KEY = Path.home() / ".ssh/avora_hetzner_ed25519"
ARCHIVE = HERE / "release/interext.tar.gz"
PORTS = [(15173, 5173), (15050, 5050), (17000, 7000)]


def checksum(file):
    file.seek(0)
    result = hashlib.file_digest(file, "sha256").hexdigest()
    file.seek(0)
    return result


def uploads(app, files, stream):
    base = apps[app][0] / "uploads"
    with tarfile.open(fileobj=stream, mode="w|") as tar:
        for name, (size, modified) in files.items():
            path = base / name
            if not path.resolve().is_relative_to(base.resolve()) or path.is_symlink() or not path.is_file():
                raise ValueError("Unexpected upload link")
            stat = path.stat()
            if (stat.st_size, stat.st_mtime_ns) != (size, modified):
                raise RuntimeError("Upload changed during transfer")
            with path.open("rb") as f:
                entry = tarfile.TarInfo(name)
                entry.size, entry.mode = size, 0o600
                tar.addfile(entry, f)


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def transfer(ssh, expected):
    before = inventory()
    run(ssh + [f"cd {REMOTE} && test -f .prepared && test ! -e .restore-started && "
               f"cd /opt/interext && echo '{expected}  interext.tar.gz' | sha256sum -c - && "
               f"install -d -m 0700 {STAGE}"])
    manifest = {"sha256": {}, "counts": {}}
    for app in DB:
        counts, files = before[app]
        manifest["counts"][app] = counts
        for suffix in (".dump", ".tar"):
            name = app + suffix
            with tempfile.TemporaryFile() as file:
                if suffix == ".dump":
                    dump(app, file)
                else:
                    uploads(app, files, file)
                manifest["sha256"][name] = checksum(file)
                run(ssh + [f"umask 077 && cat > {STAGE}/{name}"], stdin=file)
                print("Sent", name, flush=True)
    if inventory() != before:
        raise RuntimeError("Office records or uploads changed. Keep writes paused and repeat cutover.")
    run(ssh + [f"umask 077 && cat > {STAGE}/manifest.json"], input=json.dumps(manifest).encode())
    run(ssh + [f"cd {REMOTE} && python3 bootstrap.py restore"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "cutover", "verify", "connect", "authorize", "backup"])
    parser.add_argument("ip", type=ipaddress.IPv4Address)
    parser.add_argument("--writes-paused", action="store_true")
    parser.add_argument("--staff-public-key", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        print("Verify the SSH host fingerprint against the server console before accepting.", flush=True)
    if args.action == "cutover" and not args.writes_paused:
        parser.error("Pause all office writes, including background jobs, before using --writes-paused")
    if not args.ip.is_global or not KEY.is_file():
        parser.error("Provide the new server public IPv4 address and install the administrator key")
    ssh = ["ssh", "-T", "-i", str(KEY), "-o", "IdentitiesOnly=yes", "-o", "ServerAliveInterval=20",
           "-o", "StrictHostKeyChecking=" + ("ask" if args.action == "prepare" else "yes")]
    target = "root@" + str(args.ip)
    if args.action == "connect":
        for local, remote in PORTS:
            ssh.extend(["-L", f"127.0.0.1:{local}:127.0.0.1:{remote}"])
        run(ssh + ["-N", "-o", "ExitOnForwardFailure=yes", target])
        return
    ssh.append(target)
    if args.action == "authorize":
        key = args.staff_public_key
        if not key or key.suffix != ".pub" or key.resolve() == KEY.with_suffix(".pub").resolve():
            parser.error("Select a separate staff Ed25519 public key")
        fields = key.read_text(encoding="ascii").split()
        if len(fields) < 2 or fields[0] != "ssh-ed25519" or fields[1] == KEY.with_suffix(".pub").read_text().split()[1]:
            parser.error("Expected a unique staff Ed25519 public key")
        run(["ssh-keygen", "-lf", str(key)])
        entry = f"restrict,port-forwarding ssh-ed25519 {fields[1]}\n"
        run(ssh + ["cat >> /home/interext-staff/.ssh/authorized_keys"], input=entry.encode())
        return
    if args.action == "backup":
        from datetime import datetime
        import re
        destination = Path.home() / "Interext-Backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
        destination.mkdir(parents=True, exist_ok=False)
        result = run(ssh + [f"cd {REMOTE} && bash backup.sh /var/backups/interext"],
                     stdout=subprocess.PIPE, text=True)
        remote = result.stdout.strip().splitlines()[-1].removeprefix("Backup complete: ")
        if not re.fullmatch(r"/var/backups/interext/[0-9]{8}-[0-9]{6}", remote):
            raise RuntimeError("Unexpected backup path")
        files = {n + ".dump" for n in DB.values()} | {"postgres-globals.sql", "uploads.tar.gz"}
        manifest = run(ssh + [f"cat {remote}/SHA256SUMS"], stdout=subprocess.PIPE).stdout
        hashes = dict(line.split()[::-1] for line in manifest.decode().splitlines())
        if set(hashes) != files:
            raise ValueError("Unexpected backup manifest")
        for name, digest in hashes.items():
            with (destination / name).open("x+b") as f:
                run(ssh + [f"cat {remote}/{name}"], stdout=f)
                if checksum(f) != digest:
                    raise ValueError("Incomplete backup")
        (destination / "SHA256SUMS").write_bytes(manifest)
        print("Verified backup", destination)
        return
    if args.action == "verify":
        run(ssh + [f"cd {REMOTE} && python3 bootstrap.py verify"])
        return
    with ARCHIVE.open("rb") as f:
        expected = checksum(f)
        if expected != (ARCHIVE.parent / "SHA256SUMS").read_text().split()[0]:
            raise RuntimeError("Local release checksum mismatch")
        if args.action == "prepare":
            # Let SSH verify the new host interactively before piping any data.
            run(ssh + ["test ! -e /opt/interext && mkdir -m 700 /opt/interext"])
            run(ssh + ["cd /opt/interext && umask 077 && cat > interext.tar.gz"], stdin=f)
            run(ssh + [f"cd /opt/interext && echo '{expected}  interext.tar.gz' | sha256sum -c - && "
                       f"tar -xzf interext.tar.gz && bash {REMOTE}/install.sh"])
            return
    transfer(ssh, expected)


if __name__ == "__main__":
    main()
