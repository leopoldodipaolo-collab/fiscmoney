"""
Services for Investments & PAC tracking (ETFs, Stocks, Funds).
Computes portfolio summary, Average Load Price (PMC), accumulated shares,
and detects recent broker transfers from bank statements.
"""

from database import get_db_connection
from datetime import datetime

ETF_HOLDERS = {
    "leopoldo": {"id": "leopoldo", "label": "Leopoldo", "hint": "tuo"},
    "luciano": {"id": "luciano", "label": "Luciano", "hint": "figlio"},
}


def is_split_holder(raw):
    value = (raw or "").strip().lower().replace(" ", "")
    return value in ("split", "entrambi", "both", "50-50", "50/50", "50")


def normalize_holder(raw):
    value = (raw or "leopoldo").strip().lower()
    if value in ("luciano", "figlio", "luciano di paolo"):
        return "luciano"
    return "leopoldo"


def holder_meta(holder_id):
    hid = normalize_holder(holder_id)
    return dict(ETF_HOLDERS[hid])


def _shares_label(shares):
    n = float(shares or 0)
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return f"{n:.4f}".rstrip("0").rstrip(".").replace(".", ",")


def _it_date(raw):
    try:
        return datetime.strptime(str(raw)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except Exception:
        return raw or ""


# Default catalog of popular ETFs for Italian investors with prefilled info
POPULAR_INSTRUMENTS = {
    "IE00BK5BQT80": {
        "isin": "IE00BK5BQT80",
        "ticker": "VWCE",
        "name": "Vanguard FTSE All-World UCITS ETF (Acc)",
        "asset_class": "Azionario Globale",
        "currency": "EUR"
    },
    "IE00BMC38736": {
        "isin": "IE00BMC38736",
        "ticker": "SMH",
        "name": "VanEck Semiconductor UCITS ETF",
        "asset_class": "Azionario Semiconduttori",
        "currency": "EUR"
    },
    "US67066G1040": {
        "isin": "US67066G1040",
        "ticker": "NVDA",
        "name": "NVIDIA Corp",
        "asset_class": "Azionario USA · Semiconduttori",
        "currency": "USD"
    },
    "IE00B4L5Y983": {
        "isin": "IE00B4L5Y983",
        "ticker": "SWDA",
        "name": "iShares Core MSCI World UCITS ETF (Acc)",
        "asset_class": "Azionario Paesi Sviluppati",
        "currency": "EUR"
    },
    "IE00B5BMR087": {
        "isin": "IE00B5BMR087",
        "ticker": "CSSPX",
        "name": "iShares Core S&P 500 UCITS ETF (Acc)",
        "asset_class": "Azionario USA",
        "currency": "EUR"
    },
    "LU1681045370": {
        "isin": "LU1681045370",
        "ticker": "LCWD",
        "name": "Amundi MSCI World UCITS ETF",
        "asset_class": "Azionario Globale",
        "currency": "EUR"
    }
}

def _empty_holder_bucket(holder_id):
    meta = holder_meta(holder_id)
    return {
        "id": meta["id"],
        "label": meta["label"],
        "hint": meta["hint"],
        "total_shares": 0.0,
        "total_invested": 0.0,
        "pmc": 0.0,
        "orders_count": 0,
        "shares_label": "0",
        "ticker_shares": {},
        "mix_label": "",
    }


def _ensure_holder_column(cursor, conn):
    inv_cols = [col[1] for col in cursor.execute("PRAGMA table_info(investments)").fetchall()]
    if "holder" not in inv_cols:
        cursor.execute("ALTER TABLE investments ADD COLUMN holder TEXT DEFAULT 'leopoldo'")
        conn.commit()


def dedupe_etf_lots(workspace_id, cursor=None):
    """Drop exact duplicate buys (same ISIN, day, shares, holder)."""
    should_close = False
    if cursor is None:
        conn = get_db_connection()
        cursor = conn.cursor()
        should_close = True
    else:
        conn = cursor.connection

    _ensure_holder_column(cursor, conn)
    rows = cursor.execute(
        """
        SELECT id, isin, date, shares, holder
        FROM investments
        WHERE workspace_id = ?
        ORDER BY id
        """,
        (workspace_id,),
    ).fetchall()
    seen = {}
    removed = 0
    for r in rows:
        key = (
            (r["isin"] or "").upper().strip(),
            str(r["date"] or "")[:10],
            round(float(r["shares"] or 0), 4),
            normalize_holder(r["holder"]),
        )
        if key in seen:
            cursor.execute(
                "DELETE FROM investments WHERE workspace_id = ? AND id = ?",
                (workspace_id, r["id"]),
            )
            removed += 1
        else:
            seen[key] = r["id"]
    if removed:
        conn.commit()

    # Stesso giorno di un'esecuzione reale: toglie l'assegnazione stimata
    # (prezzo default 167 €, quote quasi uguali) tipo Buy 47 @ 167 il 13/10
    # accanto alle 46 VWCE vere di Luciano @ 173,50.
    lots = cursor.execute(
        """
        SELECT id, isin, date, shares, price, holder, notes
        FROM investments WHERE workspace_id = ?
        """,
        (workspace_id,),
    ).fetchall()
    by_day = {}
    for lot in lots:
        key = ((lot["isin"] or "").upper().strip(), str(lot["date"] or "")[:10])
        by_day.setdefault(key, []).append(dict(lot))
    phantom_ids = set()
    for group in by_day.values():
        if len(group) < 2:
            continue
        for candidate in group:
            price = float(candidate["price"] or 0)
            shares = float(candidate["shares"] or 0)
            notes = candidate.get("notes") or ""
            estimated = abs(price - 167.0) <= 0.05 or "Allocazione bonifico" in notes
            if not estimated:
                continue
            for other in group:
                if other["id"] == candidate["id"]:
                    continue
                o_price = float(other["price"] or 0)
                o_shares = float(other["shares"] or 0)
                if abs(o_price - 167.0) <= 0.05:
                    continue
                if abs(shares - o_shares) <= 2:
                    phantom_ids.add(candidate["id"])
                    break
    for pid in phantom_ids:
        cursor.execute(
            "DELETE FROM investments WHERE workspace_id = ? AND id = ?",
            (workspace_id, pid),
        )
        removed += 1
    if phantom_ids:
        conn.commit()

    if should_close:
        conn.close()
    return removed


def _family_workspace(cursor, workspace_id):
    ws = cursor.execute("SELECT name FROM workspaces WHERE id = ?", (workspace_id,)).fetchone()
    ws_name = ((ws["name"] if ws else "") or "").lower()
    return "leopoldo" in ws_name and "admin" not in ws_name


def ensure_known_directa_fills(workspace_id, cursor=None):
    """Idempotent: 7 NVDA @ 134.50 USD on 22/12/2026, 500 € each."""
    should_close = False
    if cursor is None:
        conn = get_db_connection()
        cursor = conn.cursor()
        should_close = True
    else:
        conn = cursor.connection

    _ensure_holder_column(cursor, conn)
    if not _family_workspace(cursor, workspace_id):
        if should_close:
            conn.close()
        return

    exists = cursor.execute(
        """
        SELECT id FROM investments
        WHERE workspace_id = ? AND upper(isin) = 'US67066G1040'
          AND substr(date, 1, 10) = '2026-12-22'
        LIMIT 1
        """,
        (workspace_id,),
    ).fetchone()
    if exists:
        if should_close:
            conn.close()
        return

    eur_each = 500.0
    shares_each = 3.5
    price_usd = 134.50
    note = "Directa Buy 7 @ 134,50 USD il 22/12/2026 — 500 € a testa"
    for holder in ("leopoldo", "luciano"):
        cursor.execute(
            """
            INSERT INTO investments (
                workspace_id, profile_id, transaction_id, isin, ticker, name,
                broker, date, shares, price, total_invested, fees, notes, holder
            ) VALUES (?, NULL, NULL, 'US67066G1040', 'NVDA', 'NVIDIA Corp',
                      'Directa', '2026-12-22', ?, ?, ?, 0, ?, ?)
            """,
            (workspace_id, shares_each, price_usd, eur_each, note, holder),
        )
    conn.commit()
    if should_close:
        conn.close()


def get_portfolio_summary(workspace_id, profile_id=None):
    """
    Family ETF book (not filtered by spending profile):
    per ISIN totals, PMC, and split Leopoldo / Luciano.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    _ensure_holder_column(cursor, conn)
    dedupe_etf_lots(workspace_id, cursor)
    ensure_known_directa_fills(workspace_id, cursor)

    rows = cursor.execute(
        """
        SELECT i.*, p.name as profile_name
        FROM investments i
        LEFT JOIN profiles p ON i.profile_id = p.id
        WHERE i.workspace_id = ?
        ORDER BY i.date DESC, i.id DESC
        """,
        (workspace_id,),
    ).fetchall()

    instruments_map = {}
    total_capital_invested = 0.0
    total_fees_paid = 0.0
    by_holder = {
        "leopoldo": _empty_holder_bucket("leopoldo"),
        "luciano": _empty_holder_bucket("luciano"),
    }

    for r in rows:
        row_dict = dict(r)
        isin = (row_dict.get("isin") or "").upper().strip()
        if not isin:
            continue

        hid = normalize_holder(row_dict.get("holder"))
        hmeta = holder_meta(hid)
        shares = float(row_dict.get("shares") or 0.0)
        price = float(row_dict.get("price") or 0.0)
        invested = float(row_dict.get("total_invested") or (shares * price))
        fees = float(row_dict.get("fees") or 0.0)
        row_dict["holder"] = hid
        row_dict["holder_label"] = hmeta["label"]
        row_dict["shares_label"] = _shares_label(shares)
        row_dict["date_label"] = _it_date(row_dict.get("date"))

        total_capital_invested += invested
        total_fees_paid += fees
        ticker = (row_dict.get("ticker") or POPULAR_INSTRUMENTS.get(isin, {}).get("ticker") or isin[:6]).upper()
        by_holder[hid]["total_shares"] += shares
        by_holder[hid]["total_invested"] += invested
        by_holder[hid]["orders_count"] += 1
        by_holder[hid]["ticker_shares"][ticker] = by_holder[hid]["ticker_shares"].get(ticker, 0.0) + shares

        if isin not in instruments_map:
            meta = POPULAR_INSTRUMENTS.get(isin, {})
            instruments_map[isin] = {
                "isin": isin,
                "ticker": row_dict.get("ticker") or meta.get("ticker") or isin[:6],
                "name": row_dict.get("name") or meta.get("name") or isin,
                "broker": row_dict.get("broker") or "Directa",
                "asset_class": meta.get("asset_class", "ETF / Azionario"),
                "currency": meta.get("currency") or "EUR",
                "total_shares": 0.0,
                "total_invested": 0.0,
                "total_fees": 0.0,
                "pmc": 0.0,
                "last_date": row_dict.get("date"),
                "last_date_label": _it_date(row_dict.get("date")),
                "orders_count": 0,
                "orders": [],
                "holders": {
                    "leopoldo": _empty_holder_bucket("leopoldo"),
                    "luciano": _empty_holder_bucket("luciano"),
                },
            }

        inst = instruments_map[isin]
        inst["total_shares"] += shares
        inst["total_invested"] += invested
        inst["total_fees"] += fees
        inst["orders_count"] += 1
        inst["orders"].append(row_dict)
        hh = inst["holders"][hid]
        hh["total_shares"] += shares
        hh["total_invested"] += invested
        hh["orders_count"] += 1

    instruments_list = []
    for inst in instruments_map.values():
        if inst["total_shares"] > 0:
            inst["pmc"] = round(inst["total_invested"] / inst["total_shares"], 4)
        inst["total_invested"] = round(inst["total_invested"], 2)
        inst["total_shares"] = round(inst["total_shares"], 4)
        inst["shares_label"] = _shares_label(inst["total_shares"])
        holder_rows = []
        for hid in ("leopoldo", "luciano"):
            hh = inst["holders"][hid]
            if hh["total_shares"] > 0:
                hh["pmc"] = round(hh["total_invested"] / hh["total_shares"], 4)
            hh["total_invested"] = round(hh["total_invested"], 2)
            hh["total_shares"] = round(hh["total_shares"], 4)
            hh["shares_label"] = _shares_label(hh["total_shares"])
            if hh["orders_count"] > 0:
                holder_rows.append(hh)
        inst["holder_rows"] = holder_rows
        inst["holder_ids"] = " ".join(h["id"] for h in holder_rows)
        inst["split_label"] = " + ".join(f"{h['shares_label']} {h['label']}" for h in holder_rows)
        instruments_list.append(inst)

    instruments_list.sort(key=lambda x: x["total_invested"], reverse=True)

    holder_list = []
    for hid in ("leopoldo", "luciano"):
        hh = by_holder[hid]
        if hh["total_shares"] > 0:
            hh["pmc"] = round(hh["total_invested"] / hh["total_shares"], 4)
        hh["total_invested"] = round(hh["total_invested"], 2)
        hh["total_shares"] = round(hh["total_shares"], 4)
        hh["shares_label"] = _shares_label(hh["total_shares"])
        mix = []
        for tkr, qty in sorted(hh["ticker_shares"].items(), key=lambda x: (-x[1], x[0])):
            mix.append(f"{_shares_label(qty)} {tkr}")
        hh["mix_label"] = " + ".join(mix)
        if hh["orders_count"] > 0:
            holder_list.append(hh)

    pending_broker_deposits = find_recent_unlinked_broker_deposits(workspace_id, cursor)
    conn.close()

    return {
        "instruments": instruments_list,
        "total_capital_invested": round(total_capital_invested, 2),
        "total_fees_paid": round(total_fees_paid, 2),
        "instruments_count": len(instruments_list),
        "total_orders_count": len(rows),
        "recent_orders": [dict(r) for r in rows[:6]],
        "pending_broker_deposits": pending_broker_deposits,
        "holders": holder_list,
        "etf_holders": [holder_meta(h) for h in ETF_HOLDERS],
    }

def find_recent_unlinked_broker_deposits(workspace_id, cursor=None):
    """
    Finds bank transfers to brokers (Directa, Scalable, Degiro) that are marked as
    'Investimenti & PAC' in transactions, to propose 1-click allocation.
    """
    should_close = False
    if cursor is None:
        conn = get_db_connection()
        cursor = conn.cursor()
        should_close = True

    # Get transaction IDs already linked to investments
    linked_ids = set()
    try:
        res = cursor.execute("SELECT transaction_id FROM investments WHERE workspace_id = ? AND transaction_id IS NOT NULL", (workspace_id,)).fetchall()
        linked_ids = {r[0] for r in res if r[0]}
    except Exception:
        pass

    # Query outgoing transactions containing Directa/Degiro or categorized as Investimenti & PAC
    q = """
        SELECT id, date, description, amount, category, sub_category, tags
        FROM transactions
        WHERE workspace_id = ?
        AND amount < 0
        AND (
            category = 'Risparmio & Investimenti'
            OR description LIKE '%DIRECTA%'
            OR description LIKE '%DEGIRO%'
            OR description LIKE '%SCALABLE%'
            OR tags LIKE '%#investimenti_pac%'
        )
        ORDER BY date DESC
        LIMIT 10
    """
    tx_rows = cursor.execute(q, (workspace_id,)).fetchall()
    
    unlinked = []
    for t in tx_rows:
        tx_id = t['id']
        if tx_id in linked_ids:
            continue
        
        # Check if description mentions broker
        desc_upper = (t['description'] or '').upper()
        detected_broker = 'Directa'
        if 'DEGIRO' in desc_upper:
            detected_broker = 'Degiro'
        elif 'SCALABLE' in desc_upper:
            detected_broker = 'Scalable Capital'
        elif 'TRADE REPUBLIC' in desc_upper:
            detected_broker = 'Trade Republic'

        unlinked.append({
            "transaction_id": tx_id,
            "date": t['date'],
            "description": t['description'],
            "amount": abs(float(t['amount'])),
            "detected_broker": detected_broker,
            "suggested_isin": "IE00BK5BQT80",
            "suggested_ticker": "VWCE",
            "suggested_name": "Vanguard FTSE All-World UCITS ETF"
        })

    if should_close:
        cursor.connection.close()

    return unlinked

def record_investment_order(workspace_id, profile_id, data):
    """
    Inserts a new investment purchase order into investments table.
    holder=split writes half the shares/capital to Leopoldo and half to Luciano.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    _ensure_holder_column(cursor, conn)

    isin = (data.get('isin') or 'IE00BK5BQT80').strip().upper()
    ticker = (data.get('ticker') or 'VWCE').strip().upper()
    name = (data.get('name') or 'Vanguard FTSE All-World UCITS ETF').strip()
    broker = (data.get('broker') or 'Directa').strip()
    date_val = data.get('date') or datetime.now().strftime('%Y-%m-%d')

    shares = float(data.get('shares') or 0.0)
    price = float(data.get('price') or 0.0)
    fees = float(data.get('fees') or 0.0)
    total_invested = float(data.get('total_invested') or (shares * price))

    tx_id = data.get('transaction_id')
    if tx_id:
        try:
            tx_id = int(tx_id)
        except (ValueError, TypeError):
            tx_id = None

    notes = data.get('notes') or ''
    split = is_split_holder(data.get('holder'))
    holders = ("leopoldo", "luciano") if split else (normalize_holder(data.get('holder')),)

    new_id = None
    n = len(holders)
    for holder in holders:
        lot_shares = shares / n
        lot_total = round(total_invested / n, 2)
        lot_fees = fees / n
        lot_notes = notes
        if split:
            lot_notes = ((notes + " — ").strip(" —") + f" 50/50, {lot_shares:g} quote a {holder}").strip()
        cursor.execute("""
            INSERT INTO investments (
                workspace_id, profile_id, transaction_id, isin, ticker, name,
                broker, date, shares, price, total_invested, fees, notes, holder
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            workspace_id, profile_id, tx_id, isin, ticker, name,
            broker, date_val, lot_shares, price, lot_total, lot_fees, lot_notes, holder
        ))
        new_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return new_id

def delete_investment_order(workspace_id, order_id):
    """Deletes an investment entry."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM investments WHERE workspace_id = ? AND id = ?", (workspace_id, order_id))
    affected = cursor.rowcount
    conn.commit()
    conn.close()
    return affected > 0
