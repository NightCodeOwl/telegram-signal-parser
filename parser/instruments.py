"""Instrument normalization and pip values for all traded pairs."""
import re

INST_MAP = {
    'GOLD': 'XAUUSD', 'XAUUSD': 'XAUUSD',
    'BTC': 'BTCUSD', 'BTCUSD': 'BTCUSD', 'BTCUSDT': 'BTCUSD',
    'ETH': 'ETHUSD', 'ETHUSD': 'ETHUSD',
    'XRP': 'XRPUSD', 'SOL': 'SOLUSD', 'DOGE': 'DOGEUSD',
    'EURUSD': 'EURUSD', 'GBPUSD': 'GBPUSD', 'GBPJPY': 'GBPJPY',
    'USDJPY': 'USDJPY', 'AUDUSD': 'AUDUSD', 'NZDUSD': 'NZDUSD',
    'USDCAD': 'USDCAD', 'USDCHF': 'USDCHF', 'EURJPY': 'EURJPY',
    'EURGBP': 'EURGBP', 'EURCAD': 'EURCAD', 'EURNZD': 'EURNZD',
    'EURAUD': 'EURAUD', 'GBPAUD': 'GBPAUD', 'GBPNZD': 'GBPNZD',
    'GBPCAD': 'GBPCAD', 'GBPCHF': 'GBPCHF', 'AUDCAD': 'AUDCAD',
    'AUDNZD': 'AUDNZD', 'AUDCHF': 'AUDCHF', 'AUDJPY': 'AUDJPY',
    'NZDJPY': 'NZDJPY', 'NZDCAD': 'NZDCAD', 'NZDCHF': 'NZDCHF',
    'CADJPY': 'CADJPY', 'CADCHF': 'CADCHF', 'CHFJPY': 'CHFJPY',
    'US OIL': 'USOIL', 'USOIL': 'USOIL',
    'NAS100': 'NAS100', 'NAS 100': 'NAS100', 'NASDAQ': 'NAS100',
    'US30': 'US30', 'US 30': 'US30',
}

# Regex matching all known instrument names in text
INST_RE = re.compile(
    r'(?:GOLD|XAUUSD|BTC(?:USD(?:T)?)?|ETH(?:USD)?|XRP|SOL|DOGE|'
    r'EUR(?:USD|JPY|GBP|CAD|NZD|AUD)|GBP(?:USD|JPY|AUD|NZD|CAD|CHF)|'
    r'USD(?:JPY|CAD|CHF)|AUD(?:USD|CAD|NZD|CHF|JPY)|'
    r'NZD(?:USD|JPY|CAD|CHF)|CAD(?:JPY|CHF)|CHF(?:JPY)|'
    r'US\s?OIL|NAS(?:\s?100|DAQ)|US\s?30)',
    re.IGNORECASE,
)

# Pip divisor per instrument (1 pip = this many price units)
PIP_DIVISOR = {
    'XAUUSD': 0.1,
    'BTCUSD': 1.0,
    'ETHUSD': 0.01,
    'XRPUSD': 0.0001,
    'SOLUSD': 0.01,
    'DOGEUSD': 0.00001,
    'USOIL': 0.01,
    'EURUSD': 0.0001, 'GBPUSD': 0.0001, 'AUDUSD': 0.0001, 'NZDUSD': 0.0001,
    'USDCAD': 0.0001, 'USDCHF': 0.0001, 'EURCAD': 0.0001, 'GBPCAD': 0.0001,
    'EURGBP': 0.0001, 'EURNZD': 0.0001, 'EURAUD': 0.0001,
    'GBPAUD': 0.0001, 'GBPNZD': 0.0001, 'GBPCHF': 0.0001,
    'AUDCAD': 0.0001, 'AUDNZD': 0.0001, 'AUDCHF': 0.0001,
    'NZDCAD': 0.0001, 'NZDCHF': 0.0001, 'CADCHF': 0.0001,
    'USDJPY': 0.01, 'GBPJPY': 0.01, 'EURJPY': 0.01,
    'AUDJPY': 0.01, 'NZDJPY': 0.01, 'CADJPY': 0.01, 'CHFJPY': 0.01,
    'NAS100': 0.1, 'US30': 0.1,
}


def norm_inst(raw: str) -> str:
    """Normalize a raw instrument string to canonical form."""
    raw = raw.strip().upper()
    return INST_MAP.get(raw, INST_MAP.get(raw.replace(' ', ''), raw))


def extract_inst(text: str) -> str | None:
    """Extract the first instrument mentioned in text, normalized."""
    m = INST_RE.search(text)
    return norm_inst(m.group(0)) if m else None
