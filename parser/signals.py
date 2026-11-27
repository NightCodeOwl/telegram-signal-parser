"""Signal pattern extraction — proven regex rules from 5,451-message analysis."""
import re
from dataclasses import dataclass
from .instruments import extract_inst


# ── Direction ────────────────────────────────────────────────────────

_LONG_RE = re.compile(
    r'FOR\s+LONG|(?:BUY|LONG)\s+ENTRY|ENTRY\s+FOR\s+LONG|'
    r'CREAT.*FOR\s+LONG|PP\s+(?:FOR\s+)?LONG|ENTERY?\s+FOR\s+LONG',
    re.I,
)
_SHORT_RE = re.compile(
    r'FOR\s+SHORT|(?:SELL|SHORT)\s+(?:ENTRY|SIDE|POSITION)|'
    r'ENTRY\s+FOR\s+SHORT|CREAT.*FOR\s+SHORT|PP\s+(?:FOR\s+)?SHORT',
    re.I,
)


def extract_direction(text: str) -> str | None:
    if _LONG_RE.search(text):
        return 'LONG'
    if _SHORT_RE.search(text):
        return 'SHORT'
    u = text.upper()
    if 'BUY' in u and 'SELL' not in u:
        return 'LONG'
    if 'SELL' in u and 'BUY' not in u:
        return 'SHORT'
    return None


# ── Entry detection ──────────────────────────────────────────────────

_ENTRY_PATTERNS = [
    re.compile(p, re.I) for p in [
        r'ENTRY\s+(?:MARKET|CURRENT)',
        r'FOR\s+(?:LONG|SHORT)',
        r'ENTRY\s+(?:FOR|TRIGGER)',
        r'(?:RE.?ENTRY|RENTERY|REE\s*ENTRY)',
        r'CREAT.*(?:LONG|SHORT)',
        r'PP\s+(?:FOR|ENTRY|CREAT)',
    ]
]


def is_entry_signal(text: str) -> bool:
    inst = extract_inst(text)
    direction = extract_direction(text)
    if not inst or not direction:
        return False
    return any(p.search(text) for p in _ENTRY_PATTERNS)


def is_reentry(text: str) -> bool:
    return bool(re.search(r'(?:RE.?ENTRY|RENTERY|REE\s*ENTRY|2ND\s+TIME)', text, re.I))


# ── TP extraction ────────────────────────────────────────────────────

@dataclass
class TPHit:
    tp_level: int
    price: float | None = None
    rr: float | None = None
    pips: int | None = None


def extract_tp_hits(text: str) -> list[TPHit]:
    """Extract all TP hit events from a single message."""
    u = text.upper()
    results = []
    seen = set()

    # TP<N> <price> TOUCH/HIT/DONE
    for tp_num, price in re.findall(r'(?:TP|T\.P)\s*(\d+)\s+(\d+(?:\.\d+)?)\s*(?:TOUCH|HIT|DONE)', u):
        key = int(tp_num)
        if key not in seen:
            seen.add(key)
            try:
                results.append(TPHit(tp_level=key, price=float(price)))
            except ValueError:
                results.append(TPHit(tp_level=key))

    # Nth SWING HIGH TOUCH <price>
    for tp_num, price in re.findall(r'(\d+)(?:ST|ND|RD|TH)\s+SWING\s+HIGH\s+(?:TOUCH\s+)?(\d+(?:\.\d+)?)', u):
        key = int(tp_num)
        if key not in seen:
            seen.add(key)
            try:
                results.append(TPHit(tp_level=key, price=float(price)))
            except ValueError:
                results.append(TPHit(tp_level=key))

    # <price> Nth target
    for price, tp_num in re.findall(r'(\d{3,6}\.\d{1,3})\s+\w*\s*(\d+)(?:st|nd|rd|th)\s+target', text, re.I):
        key = int(tp_num)
        if key not in seen:
            seen.add(key)
            try:
                results.append(TPHit(tp_level=key, price=float(price)))
            except ValueError:
                results.append(TPHit(tp_level=key))

    # TP<N> TOUCH/HIT/DONE (no price)
    for tp_num in re.findall(r'(?:TP|T\.P)\s*(\d+)\s*(?:TOUCH|HIT|DONE)', u):
        key = int(tp_num)
        if key not in seen:
            seen.add(key)
            results.append(TPHit(tp_level=key))

    # Nth TARGET HIT/DONE (no price)
    for tp_num in re.findall(r'(\d+)(?:ST|ND|RD|TH)\s+TARGET\s*(?:HIT|DONE|COMPLETE)', u):
        key = int(tp_num)
        if key not in seen:
            seen.add(key)
            results.append(TPHit(tp_level=key))

    # ALL/FULL TARGET
    if re.search(r'(?:ALL|FULL)\s+TARGET\s*(?:HIT|DONE|💥)', u):
        if 99 not in seen:
            results.append(TPHit(tp_level=99))

    # Enrich with RR/pips from the same message
    rr = extract_rr(text)
    pips = extract_pips(text)
    for tp in results:
        if rr is not None:
            tp.rr = rr
        if pips is not None:
            tp.pips = pips

    return results


def is_tp_message(text: str) -> bool:
    return len(extract_tp_hits(text)) > 0


# ── SL detection ─────────────────────────────────────────────────────

def is_sl_hit(text: str) -> bool:
    u = text.upper().strip()
    if u in ('SL', 'S.L', 'SL HIT', 'S.L HIT'):
        return True
    if re.search(r'\bS\.?L\s+HIT\b', u):
        return True
    if re.search(r'SORRY.*S\.?L', u):
        return True
    return False


# ── RR extraction ────────────────────────────────────────────────────

def extract_rr(text: str) -> float | None:
    # 1:::32, 1::32, 1:32
    m = re.search(r'1\s*:{1,3}\s*(\d+(?:\.\d+)?)', text)
    if m:
        val = float(m.group(1))
        if 0 < val < 200:
            return val
    # RR 1:6
    m = re.search(r'RR\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)', text, re.I)
    if m:
        denom = float(m.group(1))
        numer = float(m.group(2))
        if denom > 0:
            return numer / denom
    return None


# ── Pip extraction ───────────────────────────────────────────────────

def extract_pips(text: str) -> int | None:
    m = re.search(r'(\d+)\s*(?:PIP|PIPS|POINT)', text, re.I)
    if m:
        val = int(m.group(1))
        if 0 < val < 50000:
            return val
    return None


# ── Price extraction ─────────────────────────────────────────────────

def extract_prices(text: str) -> list[float]:
    prices = []
    for p in re.findall(r'\b(\d{3,6}(?:\.\d{1,5})?)\b', text):
        try:
            prices.append(float(p))
        except ValueError:
            pass
    return prices


# ── Management message detection ─────────────────────────────────────

_MGMT_PATTERNS = {
    'TRAIL_SL': re.compile(r'TRAIL\s*S\.?L|S\.?L\s+C2C|MOVE\s+S\.?L|COST\s+TO\s+COST', re.I),
    'PARTIAL_CLOSE': re.compile(r'EXIT\s+(?:SOME|HALF|PARTIAL|\d+%)\s*QUANT', re.I),
    'BREAKEVEN': re.compile(r'(?:POSTION|POSITION)\s+IN\s+GREEN|RISK\s+FREE|MAKE\s+RISK\s+FREE', re.I),
    'STILL_RUNNING': re.compile(r'STILL\s+RUN|RUNNING\s*🏃|🏃.*RUNNING', re.I),
    'HOLD': re.compile(r'\bHOLD\b', re.I),
    'CLOSE_ALL': re.compile(r'ALL\s+EXIT|FULL\s+EXIT|CLOSE\s+(?:ALL|TRADE)', re.I),
}


def is_management_msg(text: str) -> str | None:
    """Return action type if this is a trade management message, else None."""
    for action, pattern in _MGMT_PATTERNS.items():
        if pattern.search(text):
            return action
    return None
