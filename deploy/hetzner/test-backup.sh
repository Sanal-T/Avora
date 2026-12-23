#!/usr/bin/env bash
# Isolate both Docker and SCP. Only synthetic files and an ephemeral GPG key are used.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
tmp=$(mktemp -d)
export GNUPGHOME="$tmp/keys"
trap 'gpgconf --kill gpg-agent || true; rm -rf -- "$tmp"' EXIT
mkdir -p "$GNUPGHOME" "$tmp"/{bin,received,restore,data/{scheduler,quotation,avora}}
cp backup.sh encrypted-backup.sh "$tmp/"
cd "$tmp"
export PATH="$tmp/bin:$PATH"
export BACKUP_PUBLIC_KEY="$tmp/recipient.asc" BACKUP_DESTINATION=fixture@invalid:/private
printf 'upload fixture' > data/scheduler/file.txt
cat >bin/docker <<'SH'
#!/usr/bin/env bash
case "$*" in
  *pg_restore*) cat >/dev/null ;;
  *) echo "fixture dump" ;;
esac
SH
cat >bin/scp <<'SH'
#!/usr/bin/env bash
cp "$5" "$6" received/
SH
chmod +x bin/docker bin/scp
[[ $(command -v scp) == "$tmp/bin/scp" && $(command -v docker) == "$tmp/bin/docker" ]]
gpg --batch --pinentry-mode loopback --passphrase '' --quick-generate-key fixture@example.invalid rsa2048 encr 1d
gpg --armor --export fixture@example.invalid > "$BACKUP_PUBLIC_KEY"
bash encrypted-backup.sh
(cd received && sha256sum -c *.sha256)
gpg --batch --decrypt received/*.gpg | tar -C restore -xf -
(cd restore && sha256sum -c SHA256SUMS && tar -xzf uploads.tar.gz)
cmp data/scheduler/file.txt restore/scheduler/file.txt
