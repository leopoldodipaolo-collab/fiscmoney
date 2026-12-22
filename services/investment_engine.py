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
    return f"{n:.4f}".rstrip("0").rstrip(".")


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
    }


def seed_family_etf_lots(workspace_id, cursor=None):
    """Align Directa lots for Leopoldo / Luciano on family workspaces."""
    should_close = False
    if cursor is None:
        conn = get_db_connection()
        cursor = conn.cursor()
        should_close = True
    else:
        conn = cursor.connection

    inv_cols = [col[1] for col in cursor.execute("PRAGMA table_info(investments)").fetchall()]
    if "holder" not in inv_cols:
        cursor.execute("ALTER TABLE investments ADD COLUMN holder TEXT DEFAULT 'leopoldo'")
        conn.commit()

    ws = cursor.execute(
        "SELECT name FROM workspaces WHERE id = ?",
        (workspace_id,),
    ).fetchone()
    ws_name = ((ws["name"] if ws else "") or "").lower()
    if "admin" in ws_name or "leopoldo" not in ws_name:
        if should_close:
            conn.close()
        return

    lots = [
        {
            "isin": "IE00BK5BQT80",
            "ticker": "VWCE",
            "name": "Vanguard FTSE All-World UCITS ETF (Acc)",
            "date": "2026-09-11",
            "shares": 5.0,
            "price": 166.45,
            "holder": "leopoldo",
            "notes": "Directa Buy 11/09/2026",
        },
        {
            "isin": "IE00BK5BQT80",
            "ticker": "VWCE",
            "name": "Vanguard FTSE All-World UCITS ETF (Acc)",
            "date": "2026-10-13",
            "shares": 46.0,
            "price": 173.50,
            "holder": "luciano",
            "notes": "Directa Buy 13/10/2026 — Luciano",
        },
        {
            "isin": "IE00BMC38736",
            "ticker": "SMH",
            "name": "VanEck Semiconductor UCITS ETF",
            "date": "2026-09-11",
            "shares": 1.0,
            "price": 92.00,
            "holder": "leopoldo",
            "notes": "Directa Buy 11/09/2026",
        },
        {
            "isin": "IE00BMC38736",
            "ticker": "SMH",
            "name": "VanEck Semiconductor UCITS ETF",
            "date": "2026-11-03",
            "shares": 1.0,
            "price": 85.50,
            "holder": "leopoldo",
            "notes": "Directa Buy 03/11/2026",
        },
    ]

    for lot in lots:
        invested = round(lot["shares"] * lot["price"], 2)
        existing = cursor.execute(
            """
            SELECT id FROM investments
            WHERE workspace_id = ? AND upper(isin) = ? AND date = ? AND shares = ?
            LIMIT 1
            """,
            (workspace_id, lot["isin"], lot["date"], lot["shares"]),
        ).fetchone()
        if not existing and lot["isin"] == "IE00BK5BQT80" and lot["shares"] == 5:
            existing = cursor.execute(
                """
                SELECT id FROM investments
                WHERE workspace_id = ? AND upper(isin) = ? AND shares = 5
                  AND date <> ?
                LIMIT 1
                """,
                (workspace_id, lot["isin"], lot["date"]),
            ).fetchone()
        if existing:
            cursor.execute(
                """
                UPDATE investments
                SET ticker=?, name=?, broker='Directa', date=?, price=?,
                    total_invested=?, fees=0, holder=?, notes=?
                WHERE id=? AND workspace_id=?
                """,
                (
                    lot["ticker"],
                    lot["name"],
                    lot["date"],
                    lot["price"],
                    invested,
                    lot["holder"],
                    lot["notes"],
                    existing["id"],
                    workspace_id,
                ),
            )
        else:
            cursor.execute(
                """
                INSERT INTO investments (
                    workspace_id, profile_id, transaction_id, isin, ticker, name,
                    broker, date, shares, price, total_invested, fees, notes, holder
                ) VALUES (?, NULL, NULL, ?, ?, ?, 'Directa', ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    workspace_id,
                    lot["isin"],
                    lot["ticker"],
                    lot["name"],
                    lot["date"],
                    lot["shares"],
                    lot["price"],
                    invested,
                    lot["notes"],
                    lot["holder"],
                ),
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
    seed_family_etf_lots(workspace_id, cursor)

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
        by_holder[hid]["total_shares"] += shares
        by_holder[hid]["total_invested"] += invested
        by_holder[hid]["orders_count"] += 1

        if isin not in instruments_map:
            meta = POPULAR_INSTRUMENTS.get(isin, {})
            instruments_map[isin] = {
                "isin": isin,
                "ticker": row_dict.get("ticker") or meta.get("ticker") or isin[:6],
                "name": row_dict.get("name") or meta.get("name") or isin,
                "broker": row_dict.get("broker") or "Directa",
                "asset_class": meta.get("asset_class", "ETF / Azionario"),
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
    """
    conn = get_db_connection()
    cursor = conn.cursor()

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
    holder = normalize_holder(data.get('holder'))
    inv_cols = [col[1] for col in cursor.execute("PRAGMA table_info(investments)").fetchall()]
    if "holder" not in inv_cols:
        cursor.execute("ALTER TABLE investments ADD COLUMN holder TEXT DEFAULT 'leopoldo'")

    cursor.execute("""
        INSERT INTO investments (
            workspace_id, profile_id, transaction_id, isin, ticker, name,
            broker, date, shares, price, total_invested, fees, notes, holder
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        workspace_id, profile_id, tx_id, isin, ticker, name,
        broker, date_val, shares, price, total_invested, fees, notes, holder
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
