"""A-stock data service — fetch & persist full A-share stock list via mootdx + eastmoney.

Data sources (mixed):
  1. mootdx client.stocks(market=0) → Shenzhen (main/SME/ChiNext)  — no IP ban
  2. mootdx client.stocks(market=1) → Shanghai (main/STAR)          — no IP ban
  3. eastmoney clist/get            → Beijing (BSE)                  — rate-limited

Storage: SQLite at ``~/.vibe-trading/a_stock.db`` (WAL mode).
"""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── DB location ──────────────────────────────────────────────────────────────
_DB_PATH = Path.home() / ".vibe-trading" / "a_stock.db"

# ── Market encoding (4-digit) ────────────────────────────────────────────────
MARKET_SH_MAIN = 1001  # 上海主板        60xxxx
MARKET_STAR = 1002     # 科创板          688xxx, 689xxx
MARKET_SZ_MAIN = 1003  # 深圳主板        000xxx, 001xxx
MARKET_SME = 1004      # 中小板          002xxx, 003xxx
MARKET_GEM = 1005      # 创业板          300xxx, 301xxx
MARKET_BJ = 1006       # 北交所          4xxxxx, 8xxxxx

MARKET_NAMES: dict[int, str] = {
    MARKET_SH_MAIN: "上海主板",
    MARKET_STAR: "科创板",
    MARKET_SZ_MAIN: "深圳主板",
    MARKET_SME: "中小板",
    MARKET_GEM: "创业板",
    MARKET_BJ: "北交所",
}

# ── Eastmoney rate limiting (shared session for the single BJ request) ───────
_EM_SESSION: Optional[object] = None  # requests.Session, lazy init
_EM_LAST_CALL = 0.0
_EM_MIN_INTERVAL = 1.0

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


def _em_get(url: str, params: dict, timeout: int = 15):
    """Rate-limited eastmoney HTTP GET (reuses session, ≥1s between calls)."""
    global _EM_SESSION, _EM_LAST_CALL
    import requests

    if _EM_SESSION is None:
        _EM_SESSION = requests.Session()
        _EM_SESSION.headers.update({
            "User-Agent": _UA,
            "Referer": "https://www.eastmoney.com/",
        })

    elapsed = time.monotonic() - _EM_LAST_CALL
    if elapsed < _EM_MIN_INTERVAL:
        time.sleep(_EM_MIN_INTERVAL - elapsed + 0.1)

    resp = _EM_SESSION.get(url, params=params, timeout=timeout)
    _EM_LAST_CALL = time.monotonic()
    resp.raise_for_status()
    return resp


# ── Market classification ────────────────────────────────────────────────────

def _to_pinyin(name: str) -> str:
    """Convert Chinese stock name to pinyin abbreviation.

    >>> _to_pinyin('平安银行')
    'payh'
    >>> _to_pinyin('XD贵州茅台')
    'xdgzmt'
    """
    try:
        from pypinyin import lazy_pinyin, Style
        return "".join(lazy_pinyin(name, style=Style.FIRST_LETTER, errors="ignore")).lower()
    except ImportError:
        return ""


def classify_market(code: str) -> int:
    """Map 6-digit ticker to 4-digit market code.

    >>> classify_market("600519")
    1001
    >>> classify_market("688017")
    1002
    >>> classify_market("000001")
    1003
    >>> classify_market("002463")
    1004
    >>> classify_market("300750")
    1005
    >>> classify_market("430139")
    1006
    """
    code = code.strip()
    if code.startswith(("688", "689")):
        return MARKET_STAR
    if code.startswith("60"):
        return MARKET_SH_MAIN
    if code.startswith(("300", "301")):
        return MARKET_GEM
    if code.startswith(("002", "003")):
        return MARKET_SME
    if code.startswith(("000", "001")):
        return MARKET_SZ_MAIN
    # 北交所：8xxxxx（精选层转板+IPO）+ 43xxxx（股转精选层）+ 92xxxx（2024+ 新IPO）
    # 400xxx 为老三板/退市，不纳入
    if code.startswith(("8", "43", "92")):
        return MARKET_BJ
    logger.warning("Unclassified code: %s", code)
    return 0


def _market_to_exchange(market: int) -> str:
    if market in (MARKET_SH_MAIN, MARKET_STAR):
        return "SH"
    if market in (MARKET_SZ_MAIN, MARKET_SME, MARKET_GEM):
        return "SZ"
    if market == MARKET_BJ:
        return "BJ"
    return "??"


# ── SQLite connection ────────────────────────────────────────────────────────

_conn: Optional[sqlite3.Connection] = None


def _get_conn() -> sqlite3.Connection:
    """Get or create SQLite connection (WAL mode, thread-safe)."""
    global _conn
    if _conn is None:
        _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA busy_timeout=5000")
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA synchronous=NORMAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _init_schema(_conn)
    return _conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS stocks (
            code     TEXT    NOT NULL PRIMARY KEY,
            name     TEXT    NOT NULL,
            market   INTEGER NOT NULL,
            exchange TEXT    NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_stocks_market ON stocks(market);
        CREATE INDEX IF NOT EXISTS idx_stocks_exchange ON stocks(exchange);

        CREATE TABLE IF NOT EXISTS meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS popularity_history (
            date TEXT    NOT NULL,
            code TEXT    NOT NULL,
            rank INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (date, code)
        );
        CREATE INDEX IF NOT EXISTS idx_pop_hist_date ON popularity_history(date);
        CREATE INDEX IF NOT EXISTS idx_pop_hist_code ON popularity_history(code);
    """)
    # Add popularity column if missing (schema migration)
    try:
        conn.execute("ALTER TABLE stocks ADD COLUMN popularity INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass  # column already exists
    # Add pinyin column if missing
    try:
        conn.execute("ALTER TABLE stocks ADD COLUMN pinyin TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass  # column already exists
    try:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_stocks_pinyin ON stocks(pinyin)")
    except sqlite3.OperationalError:
        pass


# ── Data fetching ────────────────────────────────────────────────────────────

def _fetch_mootdx(market: int) -> list[dict]:
    """Fetch stock list from mootdx for one broad market.

    Args:
        market: 0 = Shenzhen, 1 = Shanghai.
    Returns:
        List of dicts with code, name, market (4-digit), exchange.
        Only actual A-share stocks are kept (bonds / funds / B-shares excluded).
    """
    try:
        from mootdx.quotes import Quotes
    except ImportError:
        logger.error("mootdx not installed; cannot fetch A-share list")
        return []

    try:
        client = Quotes.factory(market="std")
        df = client.stocks(market=market)
    except Exception as exc:
        logger.error("mootdx stocks(market=%s) failed: %s", market, exc)
        return []

    if df is None or len(df) == 0:
        logger.warning("mootdx stocks(market=%s) returned empty", market)
        return []

    # Valid A-share stock code prefixes per exchange
    if market == 1:  # Shanghai
        VALID_PREFIXES = ("60", "688", "689")
    else:             # Shenzhen
        VALID_PREFIXES = ("000", "001", "002", "003", "300", "301")

    results: list[dict] = []
    for _, row in df.iterrows():
        code = str(row.get("code", "")).strip()
        name = str(row.get("name", "")).strip()
        if not code or not name:
            continue
        # Exclude bonds / funds / B-shares / other non-stock instruments
        if not code.startswith(VALID_PREFIXES):
            continue
        mkt = classify_market(code)
        if mkt == 0:
            continue
        results.append({
            "code": code,
            "name": name,
            "market": mkt,
            "exchange": _market_to_exchange(mkt),
        })
    return results


def _fetch_eastmoney_bj() -> list[dict]:
    """Fetch 北交所 (BSE) stock list from eastmoney clist/get (paginated).

    Uses ``em_get`` rate-limited session.  BJ active-stock code prefixes:
      8xxxxx — 精选层转板 + IPO (82/83/87…)
      43xxxx — 股转精选层升级
      92xxxx — 2024+ 新 IPO（北交所第三代码段）
    """
    url = "https://push2.eastmoney.com/api/qt/clist/get"
    # fs=m:0+t:81+s:2048  → 北交所活跃股票（s:2048 排除老三板/退市）
    base_params = {
        "pz": "100",          # API 单页上限 100
        "po": "1",
        "np": "1",
        "fltt": "2",
        "invt": "2",
        "fs": "m:0+t:81+s:2048",
        "fields": "f2,f12,f14",
    }

    BJ_PREFIXES = ("8", "43", "92")
    results: list[dict] = []
    page = 1
    total = None

    while True:
        params = {**base_params, "pn": str(page)}
        try:
            r = _em_get(url, params=params, timeout=15)
            data = r.json()
        except Exception as exc:
            logger.error("Eastmoney BJ page %d failed: %s", page, exc)
            break

        items = data.get("data", {}).get("diff", [])
        if total is None:
            total = data.get("data", {}).get("total", 0)
            logger.info("Eastmoney BJ total=%d", total)

        if not items:
            break

        for item in items:
            code = str(item.get("f12", "")).strip()
            name = str(item.get("f14", "")).strip()
            if not code or not name:
                continue
            if len(code) != 6 or not code.startswith(BJ_PREFIXES):
                continue
            mkt = classify_market(code)
            if mkt != MARKET_BJ:
                continue
            results.append({
                "code": code,
                "name": name,
                "market": mkt,
                "exchange": "BJ",
            })

        # Last page?
        if len(items) < 100:
            break
        page += 1

    logger.info("Eastmoney BJ returned %d stocks after filtering", len(results))
    return results


# ── Public API ───────────────────────────────────────────────────────────────

def refresh_a_stock_list() -> dict:
    """Fetch all A-share stocks and persist to SQLite.

    Returns:
        Status dict with ``status``, ``message``, ``last_updated``,
        ``total_count``, and per-market counts.
    """
    # Rate limit: one popularity refresh per hour per day
    conn = _get_conn()
    allowed, rate_msg = _check_popularity_rate_limit(conn)
    if not allowed:
        return {
            "status": "rate_limited",
            "message": rate_msg,
            "last_updated": None,
            "total_count": 0,
        }

    all_stocks: list[dict] = []

    # 1. mootdx — Shanghai (market=1 → 1001 上海主板 + 1002 科创板)
    logger.info("Fetching SH stocks from mootdx…")
    sh_stocks = _fetch_mootdx(1)
    logger.info("mootdx SH returned %d stocks", len(sh_stocks))
    all_stocks.extend(sh_stocks)

    # 2. mootdx — Shenzhen (market=0 → 1003 深圳主板 + 1004 中小板 + 1005 创业板)
    logger.info("Fetching SZ stocks from mootdx…")
    sz_stocks = _fetch_mootdx(0)
    logger.info("mootdx SZ returned %d stocks", len(sz_stocks))
    all_stocks.extend(sz_stocks)

    # 3. eastmoney — 北交所
    logger.info("Fetching BJ stocks from eastmoney…")
    bj_stocks = _fetch_eastmoney_bj()
    logger.info("Eastmoney BJ returned %d stocks", len(bj_stocks))
    all_stocks.extend(bj_stocks)

    total = len(all_stocks)
    if total == 0:
        return {
            "status": "error",
            "message": "All data sources returned empty. Check mootdx and network.",
            "last_updated": None,
            "total_count": 0,
        }

    # Deduplicate by code (mootdx may overlap with eastmoney on BJ)
    seen: set[str] = set()
    unique: list[dict] = []
    for s in all_stocks:
        if s["code"] not in seen:
            seen.add(s["code"])
            unique.append(s)

    now_iso = datetime.now(timezone.utc).isoformat()

    # 4. Fetch popularity ranks from 东财 datacenter API (~5500 stocks)
    logger.info("Fetching popularity ranks from eastmoney…")
    popularity = _fetch_eastmoney_popularity()
    for s in unique:
        s["popularity"] = popularity.get(s["code"], 0)  # 0 = 未上榜, 前端显示NA

    # 5. Compute pinyin abbreviations
    for s in unique:
        s["pinyin"] = _to_pinyin(s["name"])

    # Transaction: replace all rows
    conn = _get_conn()
    try:
        conn.execute("DELETE FROM stocks")
        conn.executemany(
            "INSERT INTO stocks (code, name, market, exchange, popularity, pinyin) "
            "VALUES (:code, :name, :market, :exchange, :popularity, :pinyin)",
            unique,
        )
        # Update meta
        counts: dict[int, int] = {}
        for s in unique:
            m = s["market"]
            counts[m] = counts.get(m, 0) + 1

        meta_values = {
            "last_updated": now_iso,
            "total_count": str(len(unique)),
            "source": "mootdx+eastmoney",
            **{f"cnt_{m}": str(c) for m, c in counts.items()},
        }
        conn.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            meta_values.items(),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        logger.exception("SQLite transaction failed: %s", exc)
        return {
            "status": "error",
            "message": f"DB write failed: {exc}",
            "last_updated": None,
            "total_count": 0,
        }

    # 5. Save daily popularity snapshot & cleanup old records
    _save_popularity_snapshot(conn, unique, now_iso)
    _cleanup_popularity_history(conn)

    result = {
        "status": "ok",
        "message": f"Refreshed {len(unique)} stocks (mootdx SH:{len(sh_stocks)} "
                   f"SZ:{len(sz_stocks)} + eastmoney BJ:{len(bj_stocks)})",
        "last_updated": now_iso,
        "total_count": len(unique),
    }
    result.update({f"cnt_{m}": c for m, c in counts.items()})
    return result


# ── Popularity history ───────────────────────────────────────────────────────

MAX_TRADING_DAYS = 21


def _today_str() -> str:
    """Return today's date as YYYY-MM-DD string (local time)."""
    return datetime.now().strftime("%Y-%m-%d")


def _check_popularity_rate_limit(conn: sqlite3.Connection) -> tuple[bool, str]:
    """Check if popularity refresh is allowed (one per hour per day).

    Returns:
        (allowed, message).
    """
    today = _today_str()
    last_ts = conn.execute(
        "SELECT value FROM meta WHERE key = 'popularity_last_refresh'"
    ).fetchone()
    if last_ts is None:
        return True, ""

    try:
        last_dt = datetime.fromisoformat(last_ts["value"])
    except (ValueError, TypeError):
        return True, ""

    now = datetime.now()
    same_day = last_dt.strftime("%Y-%m-%d") == today
    same_hour = same_day and last_dt.strftime("%Y-%m-%dT%H") == now.strftime("%Y-%m-%dT%H")

    if same_hour:
        next_hour = now.replace(minute=0, second=0, microsecond=0)
        next_hour_str = next_hour.strftime("%H:%M")
        return False, f"请在一小时后再刷新人气数据（本时段已刷新于 {last_dt.strftime('%H:%M:%S')}）"
    return True, ""


def _save_popularity_snapshot(conn: sqlite3.Connection, stocks: list[dict], _timestamp: str) -> None:
    """Save today's popularity snapshot. Overwrites existing today data."""
    today = _today_str()

    # Delete existing today records (overwrite)
    conn.execute("DELETE FROM popularity_history WHERE date = ?", (today,))

    rows = [{"date": today, "code": s["code"], "rank": s.get("popularity", 0)} for s in stocks]
    conn.executemany(
        "INSERT OR REPLACE INTO popularity_history (date, code, rank) VALUES (:date, :code, :rank)",
        rows,
    )
    # Record refresh timestamp
    now_iso = datetime.now().isoformat()
    conn.execute(
        "INSERT OR REPLACE INTO meta (key, value) VALUES ('popularity_last_refresh', ?)",
        (now_iso,),
    )
    conn.commit()
    logger.info("Saved popularity snapshot for %s: %d stocks", today, len(rows))


def _cleanup_popularity_history(conn: sqlite3.Connection) -> None:
    """Remove records older than MAX_TRADING_DAYS unique dates."""
    dates = conn.execute(
        "SELECT DISTINCT date FROM popularity_history ORDER BY date DESC"
    ).fetchall()
    if len(dates) <= MAX_TRADING_DAYS:
        return

    keep = {r["date"] for r in dates[:MAX_TRADING_DAYS]}
    old = [r["date"] for r in dates[MAX_TRADING_DAYS:]]
    conn.execute(
        f"DELETE FROM popularity_history WHERE date IN ({','.join('?' * len(old))})",
        old,
    )
    conn.commit()
    logger.info("Cleaned up %d old popularity snapshots: %s", len(old), old)


def get_popularity_history(code: str) -> list[dict]:
    """Return the last 21 trading days of popularity rank for a stock.

    Args:
        code: 6-digit stock code.
    Returns:
        List of {date, rank} sorted by date descending.
    """
    conn = _get_conn()
    rows = conn.execute(
        "SELECT date, rank FROM popularity_history WHERE code = ? ORDER BY date DESC LIMIT ?",
        (code, MAX_TRADING_DAYS),
    ).fetchall()
    return [{"date": r["date"], "rank": r["rank"]} for r in rows]


def get_a_stock_list(
    market: Optional[int] = None,
    search: Optional[str] = None,
    limit: int = 5000,
) -> list[dict]:
    """Query stocks from local SQLite.

    Args:
        market: Optional 4-digit market filter (1001~1006).
        search: Optional fuzzy match on code or name.
        limit: Max rows.

    Returns:
        List of dicts with code, name, market.
    """
    conn = _get_conn()
    clauses = ["1=1"]
    params: dict = {}

    if market is not None:
        clauses.append("market = :market")
        params["market"] = market

    if search:
        clauses.append("(code LIKE :search OR name LIKE :search)")
        params["search"] = f"%{search}%"

    sql = f"SELECT code, name, market FROM stocks WHERE {' AND '.join(clauses)} ORDER BY code LIMIT :limit"
    params["limit"] = limit

    rows = conn.execute(sql, params).fetchall()
    return [{"code": r["code"], "name": r["name"], "market": r["market"]} for r in rows]


def get_a_stock_status() -> dict:
    """Return data freshness and per-market counts.

    Returns:
        Dict with last_updated, total_count, per-market cnt_xxxx fields,
        source, available.
    """
    conn = _get_conn()
    meta_rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta").fetchall()}

    last_updated = meta_rows.get("last_updated")
    total_count = int(meta_rows.get("total_count", "0"))
    source = meta_rows.get("source", "mootdx+eastmoney")
    available = total_count > 0

    # Per-market counts from stocks table (live query, more accurate)
    live_counts = dict(
        conn.execute(
            "SELECT market, COUNT(*) as cnt FROM stocks GROUP BY market"
        ).fetchall()
    )

    status = {
        "last_updated": last_updated,
        "total_count": total_count,
        "source": source,
        "available": available,
        # Per-market counts; fall back to meta values if live query differs
        "cnt_sh_main": live_counts.get(MARKET_SH_MAIN, int(meta_rows.get(f"cnt_{MARKET_SH_MAIN}", "0"))),
        "cnt_star": live_counts.get(MARKET_STAR, int(meta_rows.get(f"cnt_{MARKET_STAR}", "0"))),
        "cnt_sz_main": live_counts.get(MARKET_SZ_MAIN, int(meta_rows.get(f"cnt_{MARKET_SZ_MAIN}", "0"))),
        "cnt_sme": live_counts.get(MARKET_SME, int(meta_rows.get(f"cnt_{MARKET_SME}", "0"))),
        "cnt_gem": live_counts.get(MARKET_GEM, int(meta_rows.get(f"cnt_{MARKET_GEM}", "0"))),
        "cnt_bj": live_counts.get(MARKET_BJ, int(meta_rows.get(f"cnt_{MARKET_BJ}", "0"))),
    }
    return status


# ── Live Quotes (腾讯财经 + 东财人气) ─────────────────────────────────────────

def _fetch_tencent_quotes(codes: list[str]) -> dict[str, dict]:
    """Batch-fetch OHLCV + turnover from 腾讯财经.

    Args:
        codes: List of 6-digit codes (e.g. ["600519","000001"]).
    Returns:
        Dict mapping code → {price, open, high, low, last_close, volume, turnover_pct}.
    """
    if not codes:
        return {}

    import urllib.request

    # Build prefixed codes (sh/sz/bj)
    prefixed = []
    for c in codes:
        if c.startswith(("6", "9")):
            prefixed.append(f"sh{c}")
        elif c.startswith("8"):
            prefixed.append(f"bj{c}")
        else:
            prefixed.append(f"sz{c}")

    # Batch up to ~80 codes per request to avoid URL length limits
    BATCH = 80
    results: dict[str, dict] = {}

    for i in range(0, len(prefixed), BATCH):
        chunk = prefixed[i:i + BATCH]
        url = "https://qt.gtimg.cn/q=" + ",".join(chunk)
        try:
            req = urllib.request.Request(url)
            req.add_header("User-Agent", "Mozilla/5.0")
            resp = urllib.request.urlopen(req, timeout=10)
            data = resp.read().decode("gbk", errors="replace")
        except Exception as exc:
            logger.warning("Tencent quote batch %d failed: %s", i // BATCH, exc)
            continue

        for line in data.strip().split(";"):
            if "=" not in line or "~" not in line:
                continue
            vals = line.split('"')[1].split("~") if '"' in line else []
            if len(vals) < 53:
                continue
            key = line.split("=")[0].split("_")[-1]
            code = key[2:]  # strip sh/sz/bj prefix
            try:
                results[code] = {
                    "price":     float(vals[3]) if vals[3] else 0,
                    "last_close":float(vals[4]) if vals[4] else 0,
                    "open":      float(vals[5]) if vals[5] else 0,
                    "volume":    int(float(vals[6])) if vals[6] else 0,
                    "high":      float(vals[33]) if vals[33] else 0,
                    "low":       float(vals[34]) if vals[34] else 0,
                    "turnover":  float(vals[38]) if vals[38] else 0,
                    "amount_wan":float(vals[37]) if vals[37] else 0,
                    "change_pct":float(vals[32]) if vals[32] else 0,
                }
            except (ValueError, IndexError):
                continue

    return results


def _fetch_eastmoney_popularity() -> dict[str, int]:
    """Fetch Eastmoney popularity ranking for ALL A-stocks.

    Uses ``datacenter.eastmoney.com/stock/selection/api/data/get``
    with ``type=RPTA_SECURITY_STOCKSELECT`` — single request returns
    all ~5500 stocks ranked by 人气 (1 = highest).

    Returns:
        Dict mapping 6-digit code → popularity rank.
    """
    import requests

    url = "http://datacenter.eastmoney.com/stock/selection/api/data/get"
    params = {
        "type": "RPTA_SECURITY_STOCKSELECT",
        "sty": "SECUCODE,SECURITY_CODE,SECURITY_NAME_ABBR,POPULARITY_RANK",
        "filter": "(POPULARITY_RANK>0)",
        "p": "1",
        "ps": "6000",
        "st": "POPULARITY_RANK",
        "sr": "1",
        "source": "SELECT_SECURITIES",
        "client": "WEB",
    }

    rank_map: dict[str, int] = {}
    try:
        r = requests.get(url, params=params, headers={
            "User-Agent": _UA,
        }, timeout=30)
        r.raise_for_status()
        data = r.json()
    except Exception as exc:
        logger.warning("Popularity fetch failed: %s", exc)
        return rank_map

    items = data.get("result", {}).get("data", [])
    for item in items:
        code = str(item.get("SECURITY_CODE", "")).strip()
        rank = item.get("POPULARITY_RANK", 0)
        if code and rank:
            rank_map[code] = int(rank)

    logger.info("Fetched popularity ranks for %d stocks", len(rank_map))
    return rank_map


def get_stock_quotes(
    market: Optional[int] = None,
    page: int = 1,
    page_size: int = 100,
    sort_by: str = "popularity",
    sort_dir: str = "asc",
    search: Optional[str] = None,
) -> dict:
    """Get paginated A-stock quotes with live market data.

    Args:
        market: Optional 4-digit market filter (1001~1006). None = all.
        page: Page number (1-indexed).
        page_size: Items per page (default 100).
        sort_by: Sort field — "popularity" (default), "turnover", "change_pct",
                 "price", "volume".
        sort_dir: "asc" or "desc".
        search: Optional fuzzy search on code/name/pinyin.

    Returns:
        Dict with total, page, page_size, stocks[...].
    """
    # 1. Get stock list from DB
    conn = _get_conn()
    clauses = ["1=1"]
    params: dict = {}
    if market is not None:
        clauses.append("market = :market")
        params["market"] = market
    if search:
        s = f"%{search}%"
        clauses.append("(code LIKE :s1 OR name LIKE :s2 OR pinyin LIKE :s3)")
        params["s1"] = s
        params["s2"] = s
        params["s3"] = s

    count_sql = f"SELECT COUNT(*) FROM stocks WHERE {' AND '.join(clauses)}"
    total = conn.execute(count_sql, params).fetchone()[0]

    if total == 0:
        return {"total": 0, "page": page, "page_size": page_size, "stocks": []}

    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    # Build ORDER BY safely (whitelist)
    _allowed_sorts = {"popularity": "CASE WHEN popularity = 0 THEN 99999 ELSE popularity END",
                      "turnover": "0", "volume": "0", "price": "0",
                      "change_pct": "0", "code": "code"}
    _order_field = _allowed_sorts.get(sort_by, _allowed_sorts["popularity"])
    _direction = "DESC" if sort_dir == "desc" else "ASC"
    if sort_by == "popularity":
        _direction = "DESC" if sort_dir == "desc" else "ASC"
    order_clause = f"{_order_field} {_direction}, code ASC"

    sql = (
        f"SELECT code, name, market, popularity FROM stocks "
        f"WHERE {' AND '.join(clauses)} "
        f"ORDER BY {order_clause} "
        f"LIMIT :limit OFFSET :offset"
    )
    params["limit"] = page_size
    params["offset"] = offset
    rows = conn.execute(sql, params).fetchall()

    codes = [r["code"] for r in rows]
    name_map = {r["code"]: r["name"] for r in rows}
    market_map = {r["code"]: r["market"] for r in rows}
    pop_map = {r["code"]: r["popularity"] or 0 for r in rows}

    # 2. Fetch live quotes from 腾讯财经 (current page only)
    tencent_data = _fetch_tencent_quotes(codes)

    # 3. Merge into result list
    stock_list = []
    for code in codes:
        tq = tencent_data.get(code, {})
        pop = pop_map.get(code, 0)
        stock_list.append({
            "code": code,
            "name": name_map.get(code, ""),
            "market": market_map.get(code, 0),
            "price": tq.get("price", 0),
            "open": tq.get("open", 0),
            "high": tq.get("high", 0),
            "low": tq.get("low", 0),
            "last_close": tq.get("last_close", 0),
            "volume": tq.get("volume", 0),
            "turnover": round(tq.get("turnover", 0), 2),
            "change_pct": round(tq.get("change_pct", 0), 2),
            "popularity": pop,
            "amount_wan": tq.get("amount_wan", 0),
        })

    # 4. Sort within page after merging live quotes (for OHLC-based sorts)
    reverse = sort_dir == "desc"
    if sort_by == "popularity":
        stock_list.sort(key=lambda x: (x["popularity"] if x["popularity"] > 0 else 99999), reverse=reverse)
    elif sort_by == "turnover":
        stock_list.sort(key=lambda x: x["turnover"] or 0, reverse=reverse)
    elif sort_by == "volume":
        stock_list.sort(key=lambda x: x["volume"] or 0, reverse=reverse)
    elif sort_by == "price":
        stock_list.sort(key=lambda x: x["price"] or 0, reverse=reverse)
    elif sort_by == "change_pct":
        stock_list.sort(key=lambda x: abs(x["change_pct"] or 0), reverse=reverse)
    elif sort_by == "code":
        stock_list.sort(key=lambda x: x["code"], reverse=reverse)

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "stocks": stock_list,
    }
