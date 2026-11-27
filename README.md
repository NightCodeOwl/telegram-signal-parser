# Telegram Signal Parser & Trade Journal

A real-time parser for a Forex/Crypto Telegram signal channel. It listens to the channel, works out what each message means using fast regex rules with a **Claude fallback** for messages the rules miss (a new entry, a take-profit hit, a stop-loss hit, or a trade-management update), links each event back to the trade it belongs to, and keeps a running trade journal with a live terminal dashboard and desktop alerts.

It can run 24/7 on a Linux VPS under systemd (see `DEPLOYMENT.md`).

> **Built with Claude, and runs on Claude.** I designed and wrote this project together with Claude (Anthropic): the message-analysis approach, the classifier rules, the async listener architecture, the deployment guide and the MT5 execution plan all came out of Claude sessions. I reviewed the work, tested it against real channel history, and decided what shipped. The app also calls the Claude API at runtime as a validated fallback classifier (see below).

---

## The problem

Signal channels post in loose, inconsistent free text. The same instruction can show up as `GOLD FOR LONG`, `XAUUSD BUY ENTRY`, `PP LONG`, or `RENTERY FOR LONG`, and results arrive later as separate replies (`TP2 HIT +45 PIPS`, `SL HIT`, `TRAIL SL TO ENTRY`). Tracking which result belongs to which trade, and whether the channel is actually profitable, takes a lot of manual work.

## How it works

```
Telegram channel
      │  Telethon (MTProto, user session, 2FA supported)
      ▼
telegram/listener.py ── NewMessage handler, timestamps → IST
      │
      ▼
parser/message_classifier.py ── classify(text) → one of:
      │     EntrySignal · TPHitEvent · SLHitEvent · ManagementEvent · None
      │     (priority: Entry > TP > SL > Management)
      │  None + looks trade-related?
      ▼
parser/llm_fallback.py ── Claude (forced tool call → structured JSON)
      │     validated: confidence ≥ threshold, known instrument, sane fields
      │     every call logged to llm_classifications
      ▼
journal/trade_linker.py ── attaches TP/SL/management events to the open signal
      │                     for that instrument; tracks max TP, R:R and pips
      ▼
db/ (SQLite, aiosqlite) ── raw_messages · signals · tp_hits · sl_hits · management_events · llm_classifications
      │
      ├── ui/dashboard.py ── live Rich dashboard (open trades, recent events, stats)
      ├── ui/alerts.py    ── sound + desktop toast per event type
      └── journal/exporter.py ── CSV / JSON export
```

**Classifier.** The parsing rules in `parser/signals.py` and `parser/instruments.py` came from analysing about 5,400 historical channel messages. The goal was to find every phrasing the channel really uses for direction, entries, re-entries, TP levels, SL hits and management actions. Every raw message is stored together with its classification, even when it is classified as "none". That makes misses easy to audit and turns them into new rules.

**Claude fallback (`parser/llm_fallback.py`).** Regex stays the main path because it's free, instant and deterministic. A message goes to Claude only when the regex returns nothing *and* the message still looks trade-related (a cheap keyword pre-filter), so ordinary chatter never costs an API call. Claude has to answer through a forced tool call with a fixed schema (label, instrument, direction, TP levels, management action, confidence, reason). The answer is validated before it can touch the journal:

- confidence below `min_confidence` (default 0.8) → ignored
- instrument outside the supported list → ignored
- an entry without a direction, a TP hit without a sane level, or an unknown management action → ignored
- API error, timeout or hourly budget spent → ignored (fail closed; the regex path keeps running)

Every call, accepted or rejected, goes into `llm_classifications` with the model, confidence, reason and raw JSON, so the fallback can be audited. `scripts/eval_fallback.py` runs it over historical messages the regex missed. That shows what it would add before you turn it on live, and points to phrasings worth promoting into new regex rules. The fallback is off by default and is enabled under `[llm]` in `config.toml`.

**Backfill.** `python main.py --backfill` imports a Telegram Desktop HTML export, so the journal starts out with the channel's full history and not just the messages since launch.

**Filters.** `config.toml` can limit tracking to certain instruments and can skip re-entries or "risk taker" signals.

## Project layout

| Path | What it does |
|---|---|
| `main.py` | CLI entry point: live monitor, `--backfill`, `--export`, `--stats` |
| `telegram/` | Telethon client setup (session, 2FA) and the live message listener |
| `parser/` | Instrument extraction, signal patterns, unified classifier, Claude fallback (`llm_fallback.py`) |
| `journal/` | Signal ↔ event linking, CSV/JSON export |
| `db/` | SQLite schema and async data access |
| `ui/` | Rich live dashboard and sound/toast alerts |
| `backfill/` | Telegram Desktop HTML export importer |
| `scripts/eval_fallback.py` | Offline evaluation of the Claude fallback on missed messages |
| `tests/` | Unit tests for the fallback's validation, budget and failure handling (fake client, no API key needed) |
| `SETUP.md` | Local setup walkthrough |
| `DEPLOYMENT.md` | 24/7 VPS deployment with systemd, auto-restart, log monitoring |
| `MT5_EXECUTION_PLAN.md` | Design for the next stage: automatic order execution on MetaTrader 5 |

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env          # add your Telegram API ID/hash from my.telegram.org
# set channel_name in config.toml
python main.py                # first run asks for the Telegram login code
```

Other commands:

```bash
python main.py --backfill     # import historical HTML export
python main.py --stats        # wins, losses, win rate, average R:R
python main.py --export       # write exports/trade_journal.csv and .json
```

Claude fallback (optional):

```bash
# add ANTHROPIC_API_KEY to .env, then set enabled = true under [llm] in config.toml
python scripts/eval_fallback.py --limit 50   # see what it would catch first
pytest -q tests                              # no API key needed
```

Requires Python 3.10+. Alert sounds use `winsound` on Windows; everything else runs on any platform.

## What's next

`MT5_EXECUTION_PLAN.md` describes the execution engine. It subscribes to the same classified events and places, modifies and closes orders on MetaTrader 5. The design covers a dedicated MT5 thread (the MT5 Python API is synchronous), risk-based lot sizing, SL taken from the previous candle, a signal-to-ticket mapping table, and safety controls: dry-run mode, confirmations and circuit breakers.

## Security

Credentials (Telegram and Anthropic) stay in `.env`, and the Telethon session file stays local. Both are listed in `.gitignore`. Neither is included in this repository.
