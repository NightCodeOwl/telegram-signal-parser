# MT5 Auto-Execution Module — Implementation Plan

Automatically place trades on **MetaTrader 5 (your broker)** based on real-time parsed signals from a Telegram signal channel.

---

## Architecture

The execution engine sits **alongside** the existing alert/journal system — it subscribes to the same classified signals from the listener. MT5's Python package is synchronous, so all MT5 calls run on a **dedicated single thread** via `ThreadPoolExecutor(1)`, keeping the async event loop unblocked.

```
Telegram msg → classify() → listener.py
                               ├── db insert (existing)
                               ├── trade_linker (existing)
                               ├── dashboard/alerts (existing)
                               └── ExecutionEngine (NEW)
                                     └── MT5 thread → place/modify/close orders
```

---

## New File Structure

```
executor/
├── __init__.py
├── mt5_connection.py     # Connect/login/reconnect to MT5 terminal
├── symbol_map.py         # Channel instrument → broker MT5 symbol mapping
├── candle_data.py        # Fetch previous candle for SL calculation
├── lot_calculator.py     # Risk-based position sizing
├── order_manager.py      # Place/modify/close MT5 orders
├── position_tracker.py   # Signal ID ↔ MT5 ticket mapping (DB-backed)
├── executor.py           # Top-level orchestrator
└── safety.py             # Dry-run, confirmations, circuit breakers
```

---

## Signal → Trade Flow

| Signal Type | MT5 Action |
|---|---|
| **EntrySignal** | Get SL from previous candle → calculate lots from risk % → place market order |
| **TPHitEvent** | Partial close or trail SL (configurable per TP level) |
| **SLHitEvent** | Verify MT5 closed the position (SL is on the order), force-close if not |
| **ManagementEvent** | TRAIL_SL → move SL, BREAKEVEN → SL to entry, PARTIAL_CLOSE → close fraction, CLOSE_ALL → close full |

---

## Detailed Module Designs

### 1. `executor/mt5_connection.py` — MT5 Terminal Connection

Responsible for `mt5.initialize()`, `mt5.login()`, health checks, and reconnection.

**Key functions:**

- `connect(config)` — Calls `mt5.initialize(path=terminal_path)` then `mt5.login(account, password, server)`. Returns True on success.
- `disconnect()` — Calls `mt5.shutdown()`.
- `is_connected()` — Checks `mt5.terminal_info() is not None`.
- `ensure_connected(config)` — Reconnects if disconnected, with retry logic (3 attempts, 2s apart).

**Note:** `mt5.initialize()` requires the path to the MT5 terminal executable. For Vantage this is typically:
```
C:\Program Files\Vantage International Group Limited IC Client Terminal\terminal64.exe
```
This must be configurable in `config.toml`.

---

### 2. `executor/symbol_map.py` — Instrument-to-Symbol Mapping

broker MT5 may use suffixed symbols (e.g., `XAUUSD.v`). The mapping supports both hardcoded defaults and runtime discovery.

**Key functions:**

- `resolve_symbol(instrument, config)` — Checks config overrides first, then hardcoded map, then tries `mt5.symbol_info()` directly, then tries known suffixes. Returns `None` if not found (skip trade, log warning).
- `discover_symbols()` — Calls `mt5.symbols_get()` and builds a reverse map matching known canonical instruments to available MT5 symbols.
- `get_symbol_info(mt5_symbol)` — Wraps `mt5.symbol_info()`. Returns point, digits, volume_min, volume_max, volume_step, trade_contract_size, trade_tick_value, trade_tick_size.

**Hardcoded fallback map:**

```python
VANTAGE_SYMBOL_MAP = {
    'XAUUSD': 'XAUUSD.v',
    'BTCUSD': 'BTCUSD.v',
    'ETHUSD': 'ETHUSD.v',
    'NAS100': 'NAS100.v',
    'US30':   'US30.v',
    'USOIL':  'USOIL.v',
    'EURUSD': 'EURUSD.v',
    'GBPUSD': 'GBPUSD.v',
    'USDJPY': 'USDJPY.v',
    # ... all instruments from parser/instruments.py
}
```

Config supports explicit overrides:
```toml
[mt5.symbol_overrides]
XAUUSD = "XAUUSD.v"
NAS100 = "NAS100.v"
```

---

### 3. `executor/candle_data.py` — Candle Data for SL Calculation

The channel signals use "SL = previous candle below the low" (for longs) or "previous candle above the high" (for shorts). The timeframe is configurable (default H1).

**Key function:**

- `get_sl_price(mt5_symbol, direction, config)` — Fetches last 3 candles on the configured timeframe. For LONG: SL = low of previous completed candle − buffer pips. For SHORT: SL = high of previous completed candle + buffer pips.

```python
# Uses mt5.copy_rates_from_pos(mt5_symbol, timeframe_const, 0, 3)
# Index -2 = previous completed candle (index -1 = current forming)

TIMEFRAME_MAP = {
    'M1': mt5.TIMEFRAME_M1, 'M5': mt5.TIMEFRAME_M5,
    'M15': mt5.TIMEFRAME_M15, 'M30': mt5.TIMEFRAME_M30,
    'H1': mt5.TIMEFRAME_H1, 'H4': mt5.TIMEFRAME_H4,
    'D1': mt5.TIMEFRAME_D1,
}
```

---

### 4. `executor/lot_calculator.py` — Risk-Based Position Sizing

**Key function:**

- `calculate_lots(mt5_symbol, direction, entry_price, sl_price, risk_pct, account_balance)`:
  1. `sl_distance = abs(entry_price - sl_price)`
  2. Get `tick_value`, `tick_size`, `volume_min`, `volume_max`, `volume_step` from symbol info
  3. `risk_amount = account_balance × risk_pct`
  4. `ticks_at_risk = sl_distance / tick_size`
  5. `raw_lots = risk_amount / (ticks_at_risk × tick_value)`
  6. Round down to nearest `volume_step`
  7. Clamp between `volume_min` and `volume_max`
  8. Also clamp to config `max_lot_size` (safety cap)

- `get_account_balance()` — Returns `mt5.account_info().balance`.

**Note:** `tick_value` from MT5 is already denominated in the account currency, so the calculation naturally handles cross-rate conversions (e.g., USDJPY, GBPCAD).

---

### 5. `executor/order_manager.py` — Order Placement and Management

**Key functions:**

- `place_market_order(mt5_symbol, direction, lots, sl_price, comment, magic_number)`:
  ```python
  request = {
      'action': mt5.TRADE_ACTION_DEAL,
      'symbol': mt5_symbol,
      'volume': lots,
      'type': ORDER_TYPE_BUY or ORDER_TYPE_SELL,
      'price': ask (BUY) or bid (SELL),
      'sl': sl_price,
      'tp': 0.0,           # No TP — we rely on channel TP messages
      'deviation': max_slippage_points,
      'magic': magic_number,
      'comment': comment,   # e.g., "GOT_sig_42"
      'type_time': mt5.ORDER_TIME_GTC,
      'type_filling': mt5.ORDER_FILLING_IOC,
  }
  ```

- `modify_sl(position_ticket, new_sl)` — `TRADE_ACTION_SLTP` modification.
- `close_position(position_ticket, lots=None)` — Full or partial close using opposite direction deal.
- `close_partial(position_ticket, fraction)` — Calculates partial volume, rounds to `volume_step`.
- `get_position_by_ticket(ticket)` — Lookup a specific position.
- `get_positions_by_symbol(mt5_symbol)` — All positions for a symbol.
- `get_positions_by_magic(magic)` — All positions opened by our system.

**Note:** broker MT5 typically supports `ORDER_FILLING_IOC` or `ORDER_FILLING_FOK`. The filling mode must be auto-detected from `symbol_info.filling_mode` flags or set in config.

---

### 6. `executor/position_tracker.py` — Signal-to-Position Mapping

Bridges the parser's `signal_id` (from the database) to the MT5 `position_ticket`. Stored in a new DB table.

**Key methods:**

- `record_open(signal_id, ticket, instrument, direction, lots, entry_price, sl_price)`
- `get_ticket_for_signal(signal_id)` — Look up MT5 ticket for a signal.
- `get_ticket_for_instrument(instrument)` — Find active MT5 position for an instrument (used when TP/SL events arrive).
- `record_close(ticket, close_price, pnl)`
- `get_all_open()` — All positions we believe are open.
- `sync_with_mt5(positions)` — Compare our records with actual MT5 positions and flag discrepancies.

**New DB table** (addition to `db/schema.sql`):

```sql
CREATE TABLE IF NOT EXISTS mt5_positions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id    INTEGER REFERENCES signals(id),
    ticket       INTEGER UNIQUE NOT NULL,
    instrument   TEXT NOT NULL,
    mt5_symbol   TEXT NOT NULL,
    direction    TEXT NOT NULL,
    lots         REAL NOT NULL,
    entry_price  REAL,
    sl_price     REAL,
    current_sl   REAL,
    status       TEXT DEFAULT 'OPEN',  -- OPEN, CLOSED, PARTIAL
    close_price  REAL,
    pnl          REAL,
    opened_at    TEXT,
    closed_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_mt5_pos_signal ON mt5_positions(signal_id);
CREATE INDEX IF NOT EXISTS idx_mt5_pos_status ON mt5_positions(status);
CREATE INDEX IF NOT EXISTS idx_mt5_pos_instrument ON mt5_positions(instrument);
```

---

### 7. `executor/safety.py` — Safety Layer

```python
class SafetyGuard:
    dry_run: bool              # Default True — log only, no real orders
    confirm_mode: bool         # Require operator confirmation before each trade
    max_open_trades: int       # Won't open if limit reached
    max_risk_per_trade: float  # Hard cap on risk %
    max_total_exposure_pct: float  # Aggregate risk cap
    max_lot_size: float        # Hard cap regardless of calculation
    allowed_instruments: list  # Whitelist (empty = all)
    blocked_instruments: list  # Blacklist
```

**Key method:**

- `check_entry_allowed(instrument, lots, open_count, total_exposure)` → `(allowed: bool, reason: str)`

---

### 8. `executor/executor.py` — The Orchestrator

Top-level class that `listener.py` calls.

```python
class ExecutionEngine:
    def __init__(self, db, config):
        self._executor = ThreadPoolExecutor(max_workers=1)  # Dedicated MT5 thread
        self.tracker = PositionTracker(db)
        self.safety = SafetyGuard(config)

    async def _run_sync(self, func, *args):
        """Run synchronous MT5 function in the dedicated thread."""
        return await asyncio.get_event_loop().run_in_executor(self._executor, func, *args)
```

**Event handlers:**

#### `on_entry_signal(signal, signal_id)`
1. Check if execution is enabled
2. Resolve MT5 symbol via `symbol_map`
3. Get current market price from MT5
4. Calculate SL from previous candle data
5. Calculate lot size from risk %
6. Run safety checks (max trades, exposure, instrument filter)
7. If `dry_run`: log the would-be trade and return
8. Place market order via `order_manager`
9. Record in `position_tracker` (signal_id → ticket)
10. Log result

#### `on_tp_hit(event, signal_id)`
1. Find the MT5 position for this instrument
2. Based on config `tp_strategy`:
   - `partial_close` → close configured fraction at this TP level
   - `trail_sl` → move SL to the TP price
   - `hybrid` → partial close on TP1, trail on subsequent
3. If `tp_level == 99` (ALL TARGET): close entire position
4. Execute and log

#### `on_sl_hit(event, signal_id)`
1. Find the MT5 position for this instrument
2. Check if MT5 already closed it (SL on the order should auto-trigger)
3. If position still open (rare edge case): force close
4. Update `position_tracker`

#### `on_management(event, signal_id)`
Dispatch based on `event.action`:

| Action | MT5 Operation |
|---|---|
| `TRAIL_SL` | Move SL to latest candle low/high |
| `BREAKEVEN` | Move SL to entry price |
| `PARTIAL_CLOSE` | Close configured fraction (default 50%) |
| `CLOSE_ALL` | Close entire position |
| `STILL_RUNNING` / `HOLD` | No action, just log |

---

## Integration Points

### `telegram/listener.py`

Add an optional `executor` parameter to `register_listener()`. After each existing handler block, dispatch to the execution engine:

```python
# After EntrySignal db insert + alerts:
if executor and executor.enabled:
    asyncio.create_task(executor.on_entry_signal(result, signal_id))

# After TPHitEvent:
if executor and executor.enabled:
    asyncio.create_task(executor.on_tp_hit(result, signal_id))

# After SLHitEvent:
if executor and executor.enabled:
    asyncio.create_task(executor.on_sl_hit(result, signal_id))

# After ManagementEvent:
if executor and executor.enabled:
    asyncio.create_task(executor.on_management(result, signal_id))
```

### `main.py`

In `cmd_live()`, after initializing linker/dashboard/alerts:

```python
executor = None
if config.get('mt5', {}).get('enabled', False):
    from executor.executor import ExecutionEngine
    executor = ExecutionEngine(db, config)
    success = await executor.start()
    if success:
        console.print('[green]MT5 execution engine connected[/]')
    else:
        console.print('[yellow]MT5 connection failed - running in monitor-only mode[/]')
        executor = None

register_listener(client, channel, db, linker, dashboard, alerts, config, executor=executor)
```

Shutdown block:
```python
finally:
    if executor:
        await executor.stop()
```

---

## Configuration (`config.toml`)

```toml
[mt5]
enabled = false                # Master switch — must be explicitly enabled
dry_run = true                 # Log actions without placing real orders
confirm_mode = false           # Require operator confirmation before each trade

# Connection
terminal_path = "C:/Program Files/Vantage International Group Limited IC Client Terminal/terminal64.exe"
account = 12345678
password = ""                  # Or use MT5_PASSWORD env var
server = "VantageInternational-Live"

# Risk management
risk_pct = 0.01                # 1% of balance per trade
max_lot_size = 1.0             # Hard cap
max_open_trades = 5
max_total_exposure_pct = 0.10  # 10% total account risk

# Execution
magic_number = 202603          # Unique identifier for our trades
max_slippage_points = 20       # In points (not pips)
sl_timeframe = "H1"            # Timeframe for "previous candle" SL
sl_buffer_pips = 2             # Extra pips beyond candle low/high
filling_mode = "ioc"           # "ioc", "fok", or "auto"

# TP management strategy
# "partial_close" — close fraction at each TP
# "trail_sl"      — move SL to TP price on each hit
# "hybrid"        — partial close on TP1, trail on subsequent
tp_strategy = "hybrid"

# Partial close fractions per TP level
[mt5.tp_close_fractions]
1 = 0.50                       # Close 50% at TP1
2 = 0.50                       # Close 50% of remainder at TP2
3 = 1.0                        # Close everything at TP3
99 = 1.0                       # "ALL TARGET" = full close

# Instrument filters (empty = follow [filters].instruments)
allowed_instruments = []
blocked_instruments = []

# Symbol name overrides (channel_name = "MT5_SYMBOL")
[mt5.symbol_overrides]
# XAUUSD = "XAUUSD.v"
# NAS100 = "NAS100.v"
```

---

## Threading Model

The MT5 Python package uses a named pipe to a local COM process. It is **synchronous and not thread-safe**.

**Solution:** A single-thread `ThreadPoolExecutor` dedicated to all MT5 calls. Every MT5 interaction goes through `ExecutionEngine._run_sync()`.

- The async event loop in the main thread is **never blocked** by MT5 calls
- All MT5 calls are **serialized naturally** (single worker thread)
- If an MT5 call hangs (terminal not responding), it blocks only the MT5 thread, not the parser/dashboard
- A timeout can be added via `asyncio.wait_for()` around `_run_sync()` calls

---

## Error Handling Strategy

| Level | Approach |
|---|---|
| **Connection** | `ensure_connected()` with 3 retries, 2s apart. If MT5 is down, log and skip (parser continues). |
| **Order** | Check `result.retcode` against `TRADE_RETCODE_DONE`. Handle `NO_MONEY`, `INVALID_STOPS`, `MARKET_CLOSED`. |
| **Signal** | Wrap each handler in try/except. Never let an execution error crash the listener. |
| **Position sync** | Every 60s, compare `mt5_positions` table against actual MT5 positions. Flag orphans in both directions. |

---

## Re-entry Signal Handling

When `is_reentry` is True, the executor checks if there's already an open MT5 position for that instrument. Configurable behavior:

| Option | Behavior |
|---|---|
| `skip` (default) | Don't open a second position — safest option |
| `add` | Open an additional position alongside the existing one |
| `replace` | Close existing position, open new one |

---

## Key Design Decisions

1. **No TP on the order** — Channel TPs are "1st swing high" (no fixed price). We leave TP empty and react to TP hit messages instead.
2. **SL from candle data** — Fetch candles from MT5 on a configurable timeframe and use the previous completed candle's low/high ± buffer pips.
3. **Dry-run by default** — `enabled = false` and `dry_run = true` out of the box. Must explicitly flip both to trade live.
4. **Position sync** — Periodic comparison between our DB records and actual MT5 positions catches discrepancies (e.g., SL hit on MT5 before we receive the channel message).

---

## Risks and Mitigations

| Risk | Mitigation |
|---|---|
| SL calculated from wrong timeframe | Make timeframe configurable; log candle data used for every SL |
| Vantage symbol names change | Runtime discovery + configurable overrides |
| MT5 terminal crashes mid-trade | Position sync loop detects orphaned positions |
| Double execution on re-entry signals | Check for existing open position before placing |
| Slippage on market orders | Configurable deviation; log actual vs expected fill price |
| MT5 package blocks event loop | All MT5 calls on dedicated thread with timeout |
| Wrong lot size calculation | Hard cap via `max_lot_size`; log full calculation details |
| Dry-run accidentally disabled | Require both `enabled = true` AND `dry_run = false` to trade live |

---

## Implementation Phases

| Phase | What | How to Test |
|---|---|---|
| 1 | `mt5_connection.py` + `symbol_map.py` | Connect and list Vantage symbols |
| 2 | `candle_data.py` + `lot_calculator.py` | Verify SL and lot calculations against manual checks |
| 3 | `order_manager.py` + `safety.py` | Dry-run order placement |
| 4 | `position_tracker.py` + DB schema | Track signal → ticket mapping |
| 5 | `executor.py` — wire everything | End-to-end dry-run with live signals |
| 6 | Integration with `listener.py` + `main.py` | Live monitoring + dry-run execution |
| 7 | Flip `dry_run = false` | Live trading with real money |

---

## Dependency Addition

Add to `requirements.txt`:

```
MetaTrader5>=5.0.45
```

**Note:** The `MetaTrader5` Python package only works on Windows and requires the MT5 Desktop terminal to be running locally. This is compatible with the current setup (Windows 11, local execution) and also with VPS deployment (Windows VPS or the local machine approach).

---

## Prerequisites Before Building

1. **MT5 Desktop installed** — broker MT5 terminal must be installed and logged in
2. **Risk per trade** — what % of account to risk (config default: 1%)
3. **Max simultaneous trades** — position limit (config default: 5)
4. **Vantage symbol naming** — need to verify actual symbol names (e.g., `XAUUSD` vs `XAUUSD.v`)
