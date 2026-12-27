# Private launch from the office PC

Use the release on this PC. Keep both Git repositories containing historical office databases private. Never upload a full checkout. The launcher sends the checked code archive during preparation and fresh database dumps and uploads only during cutover. The private administrator key stays on this PC.

## 1. Order the machine

Choose a fresh x86-64 Ubuntu 24.04 LTS server with public IPv4. For three apps, PostgreSQL and local builds, 8 GB RAM gives more room than the 4 GB plan. Builds run one at a time. Attach the existing public key in release/Hetzner-public-key.pub during creation. If the office has a fixed public IP, restrict SSH to it in the provider firewall. Only TCP 22 is needed for this private setup. Do not expose the database or application ports. Keep recovery console access.

Before accepting the first connection compare the displayed host fingerprint with the result of running this inside the new machine's trusted provider console.

    ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub

## 2. Prepare while the office continues working

In PowerShell on this PC run the following. Use the new machine's IPv4 address.

    Set-Location 'D:\AVORA\deploy\hetzner'
    $server = Read-Host 'New server IPv4'
    python launch.py prepare $server

The launcher uses the existing avora_hetzner_ed25519 administrator key. It refuses to reuse /opt/interext. Preparation installs Docker, adds a tunnel-only staff account, generates private configuration on the host, builds the services and creates empty PostgreSQL databases. No office records move during preparation. Stop on any error. Never erase a volume to retry.

## 3. Switch data once

Arrange a write freeze. Close all office clients and pause office application servers, scheduled imports, reminders and sync workers. Leave PostgreSQL running. Check that nobody can edit records. The snapshot guard checks selected table counts and file metadata. It cannot detect every edit made during a transfer.

    python launch.py cutover $server --writes-paused

Keep the PC on and connected. The launcher creates temporary files one at a time and streams them over SSH. The receiving host verifies checksums before restoring the databases. It verifies selected table counts, rebases AVORA attachment paths, upgrades legacy password storage on the copies, starts the services and sync, and checks protected endpoints. It refuses to overwrite an existing restore. The original office data stays in place.

## 4. Verify before allowing staff writes

    python launch.py verify $server
    python launch.py backup $server
    python launch.py connect $server

Leave the tunnel running. Use a separate browser profile and open all three addresses. Traffic travels through SSH. Each window must use 127.0.0.1, including the port.

| App | Private address | Verify |
| --- | --- | --- |
| AVORA | http://127.0.0.1:15173 | Sign in, dashboard, linked records and attachment preview |
| Scheduler | http://127.0.0.1:15050 | Staff roles, tasks, enquiries and file preview |
| Quotation | http://127.0.0.1:17000 | Staff login, approved quotation, Excel and Word export |

Compare representative records and totals with the frozen office copy. Verify the sync worker is healthy using docker compose --profile sync ps and inspect its logs on the host. Test authorized staff accounts and denied access before giving staff keys. Keep the office apps offline after the switch. This is a single-server deployment. Restarting the application processes requires signing in again.

## Staff computers

Give each workstation Staff.ps1. Run it once on that computer to generate a separate key. Keep the private key on that computer. Return only the public .pub file to the administrator. On the office administrator PC authorize it using the actual path.

    python launch.py authorize $server --staff-public-key 'C:\path\employee.pub'

On that workstation run the following from the folder containing Staff.ps1. Verify the server fingerprint on first use.

    .\Staff.ps1 -Server 'NEW_SERVER_IP'

Closing the window disconnects the tunnel. Remove a departing employee's key from /home/interext-staff/.ssh/authorized_keys, terminate their existing tunnel and disable their app accounts. Never share the root key.

## Integrations and recovery

The private release keeps Google imports, scheduled reminders, automatic Tally sync and WhatsApp startup disabled. It does not copy SMTP passwords, Google credentials or WhatsApp pairing keys. Configure email through each Node app's settings after access verification. Test real delivery before relying on password recovery. Enable each required integration only once after retiring its office job and checking network access. A server cannot reach a private office Tally address through the browser tunnel alone.

The host keeps seven complete nightly backups under /var/backups/interext at 02:00 UTC. Run the backup action regularly to pull an independent verified copy to the administrator's Interext-Backups folder. Protect that folder with disk encryption and restricted access. Database dumps and uploads are sensitive. Save server settings and mail secrets separately in an encrypted store. The optional encrypted off-site timer in README.md requires a backup destination and public encryption key.

Before staff writes, roll back by stopping the new services with docker compose --profile sync stop from /opt/interext/AVORA/deploy/hetzner and resuming the original office apps. Preserve the restored server and backups for diagnosis. After any new server writes, freeze both sides and reconcile or restore those changes before switching back. Avoid two active writers.
