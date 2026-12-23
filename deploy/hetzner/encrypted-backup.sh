#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
: "${BACKUP_PUBLIC_KEY:?Set path to verified recipient public key}"
: "${BACKUP_DESTINATION:?Set existing SSH destination user@host:/private/path}"
[[ "$BACKUP_DESTINATION" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.@-]*:/[a-zA-Z0-9_./-]+$ ]] || exit 2
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
bash backup.sh "$work"
archives=("$work"/*)
[[ ${#archives[@]} == 1 && -f "${archives[0]}/SHA256SUMS" ]]
name=$(basename "${archives[0]}").tar.gpg
tar -C "${archives[0]}" -cf - . | gpg --batch --encrypt --recipient-file "$BACKUP_PUBLIC_KEY" --output "$work/$name"
(cd "$work" && sha256sum "$name" > "$name.sha256")
scp -o BatchMode=yes -o StrictHostKeyChecking=yes "$work/$name" "$work/$name.sha256" "$BACKUP_DESTINATION/"
printf 'Uploaded encrypted backup %s\n' "$name"
