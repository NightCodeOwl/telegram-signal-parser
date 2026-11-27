# Deployment Guide — 24/7 Uptime on Hostinger VPS

This guide covers deploying the signal parser on a **Hostinger VPS** so it runs continuously, auto-restarts on crashes, and survives server reboots.

---

## Why a VPS

The parser uses Telethon (a Telegram userbot client) which maintains a persistent TCP connection to Telegram servers. This requires:

- A long-running process (not suited for shared hosting or serverless)
- A stable IP (Telegram may flag frequent IP changes)
- Low latency (signals are time-sensitive)

Hostinger VPS plans (KVM) give you a full Linux server with root access — exactly what's needed.

---

## Step 1 — Get a Hostinger VPS

1. Go to [hostinger.com/vps](https://www.hostinger.com/vps-hosting)
2. Pick the cheapest **KVM 1** plan (1 vCPU, 4 GB RAM) — more than enough
3. Choose **Ubuntu 22.04** or **Ubuntu 24.04** as the OS
4. Set a root password and note down the **server IP address**

---

## Step 2 — Connect to Your VPS

From your local machine (Windows Terminal, PowerShell, or Git Bash):

```bash
ssh root@YOUR_SERVER_IP
```

Enter your root password when prompted.

---

## Step 3 — Initial Server Setup

```bash
# Update system packages
apt update && apt upgrade -y

# Install Python 3.11+ and pip
apt install -y python3 python3-pip python3-venv git

# Verify Python version (should be 3.10+)
python3 --version
```

---

## Step 4 — Create a Dedicated User

Running as root is not recommended for long-running services:

```bash
# Create user
adduser gotparser
# Follow the prompts (set a password, skip the rest)

# Give sudo access (optional, for maintenance)
usermod -aG sudo gotparser

# Switch to the new user
su - gotparser
```

---

## Step 5 — Upload the Project

**Option A — From your local machine (scp):**

```bash
# Run this on your LOCAL machine, not the VPS
scp -r "path\to\got-signal-parser" gotparser@YOUR_SERVER_IP:~/got-signal-parser
```

**Option B — From a Git repository:**

```bash
# Run this on the VPS
cd ~
git clone https://your-repo-url/got-signal-parser.git
cd got-signal-parser
```

---

## Step 6 — Set Up Python Environment

```bash
cd ~/got-signal-parser

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

---

## Step 7 — Configure Credentials

```bash
# Create .env from template
cp .env.example .env
nano .env
```

Fill in your credentials:

```dotenv
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=abcdef1234567890abcdef1234567890
TELEGRAM_PHONE=+91XXXXXXXXXX
TELEGRAM_2FA_PASSWORD=your_2fa_password_here
```

> **Important:** On a headless VPS, you MUST set `TELEGRAM_2FA_PASSWORD` in `.env` since there is no interactive terminal during service execution.

---

## Step 8 — First Run (Authenticate Telegram)

You must authenticate interactively once to create the session file:

```bash
cd ~/got-signal-parser
source venv/bin/activate

python main.py
```

Telegram will send an OTP to your phone/app. Enter it when prompted. If 2FA is enabled, enter your password (or it reads from `.env`).

Once you see `Logged in as ...` and the dashboard appears, press **Ctrl+C** to stop. The session file (`signal_parser.session`) is now saved — future runs won't need OTP again.

> **Critical:** Do NOT skip this step. The systemd service cannot handle interactive OTP prompts.

---

## Step 9 — Disable Desktop Alerts for Linux

Desktop notifications and `winsound` beeps don't apply on a headless Linux server. They already fail silently, but you can disable them cleanly in `config.toml`:

```toml
[alerts]
sound_enabled = false
toast_enabled = false
```

---

## Step 10 — Create a systemd Service

This is what keeps the parser running 24/7, auto-restarts on crash, and starts on boot.

```bash
sudo nano /etc/systemd/system/got-signal-parser.service
```

Paste the following:

```ini
[Unit]
Description=Telegram Signal Parser
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=gotparser
Group=gotparser
WorkingDirectory=/home/gotparser/got-signal-parser
ExecStart=/home/gotparser/got-signal-parser/venv/bin/python main.py
Restart=always
RestartSec=10

# Environment
EnvironmentFile=/home/gotparser/got-signal-parser/.env

# Logging
StandardOutput=journal
StandardError=journal
SyslogIdentifier=got-signal-parser

# Safety
NoNewPrivileges=true
ProtectSystem=full

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
# Reload systemd to pick up the new service file
sudo systemctl daemon-reload

# Enable auto-start on boot
sudo systemctl enable got-signal-parser

# Start the service now
sudo systemctl start got-signal-parser

# Check status
sudo systemctl status got-signal-parser
```

---

## Step 11 — Verify It's Running

```bash
# Check service status
sudo systemctl status got-signal-parser

# View live logs
sudo journalctl -u got-signal-parser -f

# Check if the process is active
ps aux | grep main.py
```

You should see output like:

```
● got-signal-parser.service - Telegram Signal Parser
     Active: active (running) since ...
```

---

## Managing the Service

| Action | Command |
|--------|---------|
| Start | `sudo systemctl start got-signal-parser` |
| Stop | `sudo systemctl stop got-signal-parser` |
| Restart | `sudo systemctl restart got-signal-parser` |
| View status | `sudo systemctl status got-signal-parser` |
| View logs (live) | `sudo journalctl -u got-signal-parser -f` |
| View logs (last 100 lines) | `sudo journalctl -u got-signal-parser -n 100` |
| Disable auto-start | `sudo systemctl disable got-signal-parser` |

---

## Updating the Parser

When you push code changes:

```bash
# SSH into the VPS
ssh gotparser@YOUR_SERVER_IP

# Pull latest code (if using git)
cd ~/got-signal-parser
git pull

# Or re-upload via scp from your local machine

# Restart the service to pick up changes
sudo systemctl restart got-signal-parser

# Verify it's running
sudo systemctl status got-signal-parser
```

---

## Exporting Data from the VPS

### Run exports on the VPS

```bash
cd ~/got-signal-parser
source venv/bin/activate

python main.py --export
python main.py --stats
```

### Download exports to your local machine

```bash
# Run this on your LOCAL machine
scp gotparser@YOUR_SERVER_IP:~/got-signal-parser/exports/trade_journal.csv .
scp gotparser@YOUR_SERVER_IP:~/got-signal-parser/exports/trade_journal.json .
```

### Download the database itself

```bash
scp gotparser@YOUR_SERVER_IP:~/got-signal-parser/trade_journal.db .
```

---

## Backfilling Historical Data on VPS

If you want to import your Telegram HTML export on the VPS:

```bash
# Upload the export from your local machine
scp -r "path\to\ChatExport" gotparser@YOUR_SERVER_IP:~/ChatExport

# Update config.toml on the VPS
nano ~/got-signal-parser/config.toml
# Change: html_export_path = "/home/gotparser/ChatExport"

# Run backfill
cd ~/got-signal-parser
source venv/bin/activate
python main.py --backfill
```

---

## Monitoring and Health Checks

### Option A — Simple cron watchdog

Add a cron job that checks if the service is alive and restarts it if not (belt-and-suspenders on top of systemd):

```bash
crontab -e
```

Add this line:

```
*/5 * * * * systemctl is-active --quiet got-signal-parser || systemctl restart got-signal-parser
```

This checks every 5 minutes and restarts if the service is down.

### Option B — Log monitoring

Watch for errors in real-time:

```bash
sudo journalctl -u got-signal-parser -f --grep="ERROR\|Exception\|Traceback"
```

---

## Session Expiry

Telegram sessions can expire if:

- You terminate all sessions from another device
- Telegram invalidates the session (rare)
- You don't connect for an extended period (90+ days)

If the session expires, the service will fail to start. To fix:

```bash
# Stop the service
sudo systemctl stop got-signal-parser

# Delete the old session
rm ~/got-signal-parser/signal_parser.session

# Re-authenticate interactively
cd ~/got-signal-parser
source venv/bin/activate
python main.py
# Enter OTP + 2FA password, then Ctrl+C after "Logged in"

# Restart the service
sudo systemctl start got-signal-parser
```

---

## Hostinger-Specific Notes

| Topic | Detail |
|-------|--------|
| **OS** | Choose Ubuntu 22.04 or 24.04 LTS — best Python/systemd support |
| **Plan** | KVM 1 (1 vCPU, 4 GB RAM) is sufficient — the parser uses ~50 MB RAM |
| **Firewall** | No inbound ports needed — Telethon connects outbound to Telegram |
| **Backups** | Enable Hostinger's weekly VPS snapshots to protect your database |
| **SSH keys** | Set up SSH key auth via Hostinger panel for passwordless login |
| **Location** | Pick a data center closest to you for lower latency when SSH-ing in |

---

## Security Checklist

- [ ] `.env` file has `chmod 600` permissions (`chmod 600 .env`)
- [ ] `signal_parser.session` has `chmod 600` permissions
- [ ] Service runs as `gotparser` user, not root
- [ ] SSH key authentication enabled (disable password login)
- [ ] Hostinger firewall allows only SSH (port 22)
- [ ] 2FA password is in `.env`, not hardcoded in source
- [ ] `.env` and `.session` files are in `.gitignore` if using git
