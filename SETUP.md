# Real-Time Telegram Signal Parser

A real-time signal parser and trade journal for a Forex/Crypto Telegram signal channel. Monitors live messages, classifies entry signals, TP/SL hits, and management events, then logs everything into an SQLite database with a live Rich dashboard.

---

## Prerequisites

- **Python 3.10+** (3.11+ recommended for built-in `tomllib`)
- **Telegram account** with access to the signal channel
- **Telegram API credentials** from [https://my.telegram.org/apps](https://my.telegram.org/apps)
- **Windows 10/11** (alert sounds use `winsound`; the rest works cross-platform)

---

## Step 1 — Clone and Install Dependencies

```bash
cd path\to\got-signal-parser
pip install -r requirements.txt
```

This installs:

| Package        | Purpose                            |
|----------------|------------------------------------|
| telethon       | Telegram userbot client            |
| aiosqlite      | Async SQLite database access       |
| rich           | Live terminal dashboard            |
| plyer          | Desktop toast notifications        |
| python-dotenv  | Load `.env` credentials            |
| tomli          | TOML config parsing (Python <3.11) |

---

## Step 2 — Get Telegram API Credentials

1. Go to [https://my.telegram.org/apps](https://my.telegram.org/apps)
2. Log in with your phone number
3. Create an application (any name/platform)
4. Note down your **API ID** and **API Hash**

---

## Step 3 — Configure Environment Variables

Copy the example file and fill in your credentials:

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=abcdef1234567890abcdef1234567890
TELEGRAM_PHONE=+91XXXXXXXXXX

# Optional: set this to skip the interactive 2FA prompt at startup
# TELEGRAM_2FA_PASSWORD=your_2fa_password_here
```

> **Security note:** Never commit your `.env` file. It is excluded by default if you add a `.gitignore`.

---

## Step 4 — Configure the Parser

Edit `config.toml` to customize behavior:

```toml
[telegram]
channel_name = "Signal Channel"
session_file = "signal_parser.session"

[alerts]
sound_enabled = true       # Beep on new signals
toast_enabled = true       # Windows desktop notifications

[filters]
instruments = []           # Empty = monitor all instruments
# instruments = ["XAUUSD", "BTCUSD"]  # Or filter to specific ones
skip_reentries = false     # Set true to ignore re-entry signals
skip_risk_taker = false    # Set true to ignore "risk taker" entries

[export]
export_dir = "exports/"

[backfill]
html_export_path = "path/to/ChatExport"
```

---

## Step 5 — First Run (Authentication)

```bash
python main.py
```

On first launch, Telethon will walk you through authentication:

1. **Phone number** — uses `TELEGRAM_PHONE` from `.env` (or prompts if not set)
2. **OTP code** — Telegram sends a code to your app; enter it when prompted
3. **2FA password** — if you have Two-Factor Authentication enabled, you will be prompted to enter your password (or it uses `TELEGRAM_2FA_PASSWORD` from `.env` if set)

After successful auth, a session file (`signal_parser.session`) is created. Subsequent runs will not require re-authentication unless the session expires.

---

## Usage

### Live Signal Monitor (default)

```bash
python main.py
```

Starts the real-time dashboard that:
- Monitors the signal channel for new messages
- Classifies signals (entry, TP hit, SL hit, management)
- Links TP/SL events to open trades automatically
- Displays a live Rich dashboard with open positions, recent activity, and stats
- Plays alert sounds and shows desktop notifications

### Import Historical Data

```bash
python main.py --backfill
```

Imports messages from a Telegram Desktop HTML export into the database. Set the export path in `config.toml` under `[backfill] html_export_path`.

**To create an HTML export:**
1. Open Telegram Desktop
2. Go to the signal channel
3. Click the three-dot menu > **Export Chat History**
4. Select **HTML** format, include photos if desired
5. Export and note the output directory

### Export Trade Journal

```bash
python main.py --export
```

Exports all trades from the database to:
- `exports/trade_journal.csv` — spreadsheet-friendly format
- `exports/trade_journal.json` — full structured data with metadata

### View Performance Stats

```bash
python main.py --stats
```

Displays a summary table with total trades, wins, losses, partial wins, open trades, win rate, and average risk-reward ratio.

### Help

```bash
python main.py --help
```

---

## Project Structure

```
got-signal-parser/
├── main.py                  # Entry point (4 modes)
├── config.toml              # All configuration
├── .env                     # API credentials (not committed)
├── .env.example             # Credential template
├── requirements.txt         # Python dependencies
├── trade_journal.db         # SQLite database (auto-created)
│
├── parser/                  # Signal classification engine
│   ├── instruments.py       #   Instrument normalization & regex
│   ├── signals.py           #   Pattern extraction (TP, SL, RR, pips)
│   └── message_classifier.py#   Unified classify() dispatcher
│
├── db/                      # Database layer
│   ├── schema.sql           #   Table definitions
│   └── database.py          #   Async CRUD operations
│
├── telegram/                # Telegram integration
│   ├── client.py            #   Telethon client setup + 2FA auth
│   └── listener.py          #   Real-time message handler
│
├── journal/                 # Trade journal logic
│   ├── trade_linker.py      #   Links TP/SL/mgmt to open signals
│   └── exporter.py          #   CSV and JSON export
│
├── backfill/                # Historical data import
│   └── html_import.py       #   Telegram HTML export parser
│
├── ui/                      # Terminal UI
│   ├── dashboard.py         #   Rich live dashboard layout
│   └── alerts.py            #   Sound + toast notifications
│
└── exports/                 # Exported trade journals
    ├── trade_journal.csv
    └── trade_journal.json
```

---

## Supported Instruments

XAUUSD, BTCUSD, ETHUSD, USOIL, NAS100, US30, EURUSD, GBPUSD, USDJPY, AUDUSD, NZDUSD, USDCAD, USDCHF, EURCAD, GBPCAD, GBPJPY, and more.

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `Missing TELEGRAM_API_ID` | Create `.env` from `.env.example` and fill in credentials |
| `Could not find channel` | Ensure you are a member of the signal channel |
| 2FA prompt not appearing | Set `TELEGRAM_2FA_PASSWORD` in `.env` or enter interactively |
| `SessionPasswordNeededError` | Your account has 2FA — enter your password when prompted |
| No signals detected | Check that the channel is active and `config.toml` filters aren't too restrictive |
| Unicode errors on Windows | Run in Windows Terminal or PowerShell 7 (not legacy cmd.exe) |
| `No message HTML files found` | Update `[backfill] html_export_path` in `config.toml` to your export directory |
