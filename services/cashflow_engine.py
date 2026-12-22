import re
import calendar
from datetime import datetime
from urllib.parse import quote
from database import get_db_connection
from services.bank_importer import MACRO_CATEGORIES

MONTH_NAMES_IT = {
    1: "Gennaio", 2: "Febbraio", 3: "Marzo", 4: "Aprile", 5: "Maggio", 6: "Giugno",
    7: "Luglio", 8: "Agosto", 9: "Settembre", 10: "Ottobre", 11: "Novembre", 12: "Dicembre"
}

MONTH_NAMES_IT_SHORT = {
    1: "Gen", 2: "Feb", 3: "Mar", 4: "Apr", 5: "Mag", 6: "Giu",
    7: "Lug", 8: "Ago", 9: "Set", 10: "Ott", 11: "Nov", 12: "Dic"
}

HERO_CAT_SHORT = {
    "Casa & Immobili": "Casa",
    "Casa & Utenze": "Casa",
    "Tasse, Fisco & Banche": "Tasse",
    "Tasse & Finanza": "Tasse",
    "Spesa & Alimentari": "Spesa",
    "Ristoranti & Bar": "Ristoranti",
    "Svago & Ristoranti": "Ristoranti",
    "Shopping & Abbigliamento": "Shopping",
    "Shopping & Personale": "Shopping",
    "Salute & Benessere": "Salute",
    "Auto & Mobilità": "Auto",
    "Auto & Trasporti": "Auto",
    "Digitale, Tech & Tel": "Tel",
    "Viaggi & Vacanze": "Viaggi",
    "Figli & Famiglia": "Famiglia",
    "Risparmio & Investimenti": "PAC",
    "Risparmio & Futuro": "PAC",
    "Lavoro & Formazione": "Lavoro",
    "Bollette & Utenze": "Utenze",
    "Altro": "Altro",
}


def _it_euro_compact(n):
    n = abs(float(n or 0))
    if n >= 100:
        return f"{n:,.0f}".replace(",", ".") + " €"
    if n >= 10:
        return f"{n:.0f} €"
    return f"{n:.2f}".replace(".", ",") + " €"


def build_hero_spend_chips(category_breakdown, year_month=None):
    """Compact MoM tape for Casa & Conti: short name + % or €, no lottery percentages."""
    chips = []
    for cat in category_breakdown or []:
        amt = float(cat.get("amount") or 0)
        prev = float(cat.get("prev_amount") or 0)
        if amt <= 0.009 and prev <= 0.009:
            continue
        if amt <= 0.009:
            continue
        full = cat.get("name") or "Altro"
        short = HERO_CAT_SHORT.get(full) or full.split("&")[0].strip().split(",")[0].strip()
        if len(short) > 14:
            short = short[:13]
        diff = float(cat.get("diff_amount") or (amt - prev))
        pct = cat.get("diff_pct")
        try:
            pct = float(pct) if pct is not None else None
        except (TypeError, ValueError):
            pct = None

        is_house = "casa" in full.lower() and amt >= 400
        use_euro = (
            is_house
            or prev < 40
            or pct is None
            or abs(pct) > 150
        )
        if use_euro:
            if prev < 1:
                ticker = "+" + _it_euro_compact(amt)
                direction = "up"
            elif diff > 0.5:
                ticker = "+" + _it_euro_compact(diff)
                direction = "up"
            elif diff < -0.5:
                ticker = "−" + _it_euro_compact(diff)
                direction = "down"
            else:
                ticker = _it_euro_compact(amt)
                direction = "flat"
            if is_house:
                ticker = _it_euro_compact(amt)
                direction = "down" if diff < -20 else ("up" if diff > 20 else "flat")
        else:
            ipct = int(round(pct))
            if ipct > 0:
                ticker = f"+{ipct}%"
                direction = "up"
            elif ipct < 0:
                ticker = f"{ipct}%"
                direction = "down"
            else:
                ticker = _it_euro_compact(amt)
                direction = "flat"

        href = "/cashflow#category-composition-card"
        if year_month:
            href = f"/transactions?month={year_month}&category={quote(full)}"
        chips.append({
            "name": short,
            "full_name": full,
            "icon": cat.get("icon") or "",
            "color": cat.get("color") or "#94a3b8",
            "ticker": ticker,
            "direction": direction,
            "amount": amt,
            "href": href,
        })
    return chips

def _tx_blob(tx):
    def _val(key, default=""):
        try:
            if hasattr(tx, "keys") and key in tx.keys():
                v = tx[key]
            elif isinstance(tx, dict):
                v = tx.get(key, default)
            else:
                return default
            return default if v is None else v
        except Exception:
            return default

    return " ".join(
        str(_val(k) or "")
        for k in ("tags", "sub_category", "category", "description", "raw_description")
    ).lower()


def is_salary_inflow(tx):
    blob = _tx_blob(tx)
    return any(k in blob for k in ("stipendio", "emolumenti", "busta paga", "#stipendio"))


def is_expense_reimbursement(tx):
    blob = _tx_blob(tx)
    return any(
        k in blob
        for k in ("rimbors", "nota spese", "#rimborsi", "#rimborso", "reso ")
    )


def is_internal_giroconto(tx):
    """True for internal transfers: is_transfer flag, #giroconto, or subcategory Giroconto Interno."""
    if tx is None:
        return False
    if is_expense_reimbursement(tx):
        return False

    def _val(key, default=""):
        try:
            if hasattr(tx, "keys") and key in tx.keys():
                v = tx[key]
            elif isinstance(tx, dict):
                v = tx.get(key, default)
            else:
                return default
            return default if v is None else v
        except Exception:
            return default

    flag = _val("is_transfer", 0)
    if flag in (1, True, "1"):
        return True
    blob = f"{_val('tags')} {_val('sub_category')} {_val('category')}".lower()
    return "giroconto" in blob


def giroconto_transfer_flag(category="", sub_category="", tags=""):
    blob = f"{category or ''} {sub_category or ''} {tags or ''}".lower()
    return 1 if "giroconto" in blob else 0


_FIXED_STOP_TOKENS = frozenset({
    "srl", "spa", "ltd", "inc", "via", "street", "san", "com", "www",
    "http", "https", "pagamento", "addebito", "sdd", "pos", "bill",
})


def _row_get(row, key, default=None):
    try:
        if row is None:
            return default
        if hasattr(row, "keys") and key in row.keys():
            v = row[key]
            return default if v is None else v
        if isinstance(row, dict):
            v = row.get(key, default)
            return default if v is None else v
    except Exception:
        return default
    return default


def compile_fixed_pattern(raw):
    """Treat | as OR; escape the rest so PP*GOOGLE / RENDER.COM stay literal."""
    raw = (raw or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    if not parts:
        return None
    body = "|".join(re.escape(p) for p in parts)
    try:
        return re.compile(body, re.IGNORECASE)
    except re.error:
        return re.compile(re.escape(raw), re.IGNORECASE)


def _significant_needles(raw):
    text = re.sub(r"[^a-zA-Z0-9àèéìòù]+", " ", (raw or "").replace("|", " "))
    toks = []
    seen = set()
    for t in text.split():
        tl = t.lower()
        if len(tl) < 4 or tl.isdigit() or tl in _FIXED_STOP_TOKENS or tl in seen:
            continue
        seen.add(tl)
        toks.append(tl)
    toks.sort(key=len, reverse=True)
    return toks[:4]


def desc_matches_fixed_pattern(pat_raw, desc):
    desc = desc or ""
    pat_raw = (pat_raw or "").strip()
    if not pat_raw or not desc:
        return False
    rx = compile_fixed_pattern(pat_raw)
    if rx and rx.search(desc):
        return True
    blob = desc.lower()
    needles = _significant_needles(pat_raw)
    if not needles:
        return False
    hits = sum(1 for n in needles if n in blob)
    if hits >= 2:
        return True
    return hits == 1 and len(needles[0]) >= 6


def tx_matches_fixed_cost(fc, tx):
    if tx is None or is_internal_giroconto(tx):
        return False
    desc = " ".join(
        str(_row_get(tx, k) or "")
        for k in ("description", "raw_description", "tags")
    )
    pat = (_row_get(fc, "match_pattern") or _row_get(fc, "name") or "").strip()
    if "directa" in desc.lower() and "directa" not in pat.lower():
        return False
    amt = float(_row_get(tx, "amount") or 0)
    if _row_get(fc, "is_income"):
        if amt <= 0:
            return False
    elif amt >= 0:
        return False
    return desc_matches_fixed_pattern(pat, desc)


def assign_fixed_cost_matches(fixed_rows, tx_rows):
    """Each movement is hooked to at most one rule; closest amount wins."""
    ranked = []
    for fc in fixed_rows or []:
        pat = (_row_get(fc, "match_pattern") or _row_get(fc, "name") or "")
        ranked.append((
            -len(pat),
            -abs(float(_row_get(fc, "expected_amount") or 0)),
            _row_get(fc, "id"),
            fc,
        ))
    ranked.sort()
    used = set()
    out = {}
    for _, _, fid, fc in ranked:
        expected = abs(float(_row_get(fc, "expected_amount") or 0))
        hits = [
            tx for tx in (tx_rows or [])
            if _row_get(tx, "id") not in used and tx_matches_fixed_cost(fc, tx)
        ]
        hits.sort(key=lambda t: abs(abs(float(_row_get(t, "amount") or 0)) - expected))
        chosen = [hits[0]] if hits else []
        if chosen:
            used.add(_row_get(chosen[0], "id"))
        if fid is not None:
            out[fid] = chosen
    return out

def format_clean_tag_display(raw_name, tags="", match_pattern="", category="", amount=0.0):
    """
    Restituisce (display_title, clean_tag, tag_badge) puliti basandosi su tag e regole,
    evitando etichette generiche bancarie (es. DISPOSIZIONE, BONIFICO, PAGAMENTI DIVERSI).
    """
    raw_name_str = (raw_name or '').strip()
    tags_str = (tags or '').strip()
    pat_str = (match_pattern or '').strip().lstrip('#')
    cat_str = (category or '').strip()
    
    # Riconoscimento tag primario pulito
    primary_tag = None
    if tags_str:
        tag_list = [t.strip().lstrip('#') for t in tags_str.split() if t.strip()]
        for t in tag_list:
            t_low = t.lower()
            if t_low not in ['spese', 'generale', 'altro', 'casa', 'bonifico']:
                primary_tag = t
                break
        if not primary_tag and tag_list:
            primary_tag = tag_list[0]
            
    combined_hints = f"{raw_name_str} {tags_str} {pat_str} {cat_str}".lower()
    
    _generic_names = ('disposizione', 'bonifico', 'pagamento', 'rata', 'accredito')
    _is_generic = any(raw_name_str.lower().startswith(g) for g in _generic_names) or raw_name_str.upper() in ('DISPOSIZIONE', 'BONIFICO', 'PAGAMENTO')
    _is_mortgage_by_amt = (900.0 <= abs(amount) <= 1200.0 and _is_generic)
    
    # Helper per match su parole intere
    def has_kw(kw, text):
        return bool(re.search(r'\b' + re.escape(kw) + r'\b', text, re.IGNORECASE))

    # Commissioni bancarie hanno priorità se importo ridotto o parola chiave commissioni
    _is_commission = any(has_kw(k, combined_hints) for k in ['commissioni', 'comm.', 'commissione']) or (abs(amount) <= 1.5 and any(has_kw(k, combined_hints) for k in ['cbill', 'pagopa', 'bonifico', 'prepaga', 'directa']))
    
    # Riconoscimento intelligente dei casi noti (Directa/Investimenti hanno priorità su euristica importo mutuo)
    if _is_commission:
        display_title = "Canoni e Commissioni Bancarie"
        clean_tag = "CANONI_COMMISSIONI"
    elif any(has_kw(k, combined_hints) for k in ['directa', 'investimenti_pac', 'pac', 'etf']) and abs(amount) > 1.5:
        display_title = "Investimento PAC (Directa)"
        clean_tag = "DIRECTA"
    elif any(has_kw(k, combined_hints) for k in ['mutuo', 'prima casa']) or _is_mortgage_by_amt:
        display_title = "Rata Mutuo (BCC)"
        clean_tag = "MUTUO"
    elif has_kw('tari', combined_hints) or has_kw('pagopa', combined_hints) or (has_kw('comune', combined_hints) and has_kw('aquila', combined_hints)):
        display_title = "TARI (Tassa Rifiuti)"
        clean_tag = "TARI"
    elif has_kw('bollo', combined_hints) or has_kw('aci', combined_hints):
        display_title = "Bollo Auto (ACI)"
        clean_tag = "BOLLO"
    elif any(has_kw(k, combined_hints) for k in ['officina', 'tagliando', 'revisione']):
        display_title = "Manutenzione Auto / Tagliando"
        clean_tag = "TAGLIANDO"
    elif 'iliad' in combined_hints:
        if abs(amount) > 15.0 or 'fibra' in combined_hints:
            display_title = "Fibra Casa (Iliad)"
            clean_tag = "FIBRA"
        else:
            display_title = "SIM Mobile (Iliad)"
            clean_tag = "SIM"
    elif 'enel' in combined_hints:
        display_title = "Luce & Gas (Enel)"
        clean_tag = "BOLLETTE"
    elif 'telepass' in combined_hints:
        display_title = "Telepass & Autostrade"
        clean_tag = "TELEPASS"
    elif 'canone' in combined_hints and 'carta' in combined_hints or 'canone mensile' in combined_hints:
        display_title = "Canone Mensile Carta BPER"
        clean_tag = "CANONE"
    elif 'stipendio' in combined_hints or 'emolumenti' in combined_hints:
        display_title = "Stipendio Mensile"
        clean_tag = "STIPENDIO"
    elif primary_tag:
        display_title = primary_tag.replace('_', ' ').title()
        clean_tag = primary_tag.upper()
    elif _is_generic and pat_str:
        display_title = pat_str.title()
        clean_tag = pat_str.upper()
    else:
        # Pulisci prefissi categoria o stringhe troppo lunghe
        short_title = raw_name_str
        if cat_str and short_title.lower().startswith(f"{cat_str.lower()} - "):
            short_title = short_title[len(cat_str) + 3:].strip()
        display_title = short_title if len(short_title) <= 28 else short_title[:26].strip() + '...'
        clean_tag = (primary_tag or pat_str or '').upper() if (primary_tag or pat_str) else None

    return display_title, clean_tag

# ---------------------------------------------------------
# CATALOGO SCADENZE & TASSE FREQUENTI ITALIANE (PRECOMPILATE)
# ---------------------------------------------------------
DEADLINES_CATALOG = [
    {
        "id_key": "bollo_auto",
        "name": "Bollo Auto / Moto",
        "icon": "🚗",
        "category": "Auto & Mobilità",
        "default_amount": 240.00,
        "default_day": 30,
        "recurrence": "ANNUAL",
        "pattern": "bollo|aci|pagopa",
        "description": "Tassa automobilistica regionale (si ripete ogni anno nello stesso mese)"
    },
    {
        "id_key": "tari",
        "name": "Tassa Rifiuti (TARI)",
        "icon": "💡",
        "category": "Bollette & Utenze",
        "default_amount": 185.00,
        "default_day": 30,
        "recurrence": "ANNUAL",
        "pattern": "tari|rifiuti|tributi|pagopa",
        "description": "Tributo comunale sui rifiuti (Acconto o Saldo annuale)"
    },
    {
        "id_key": "revisione_auto",
        "name": "Revisione Auto (MCTC)",
        "icon": "🔧",
        "category": "Auto & Mobilità",
        "default_amount": 79.00,
        "default_day": 28,
        "recurrence": "BIENNIAL",
        "pattern": "revisione|mctc|officina",
        "description": "Revisione ministeriale obbligatoria ogni 2 anni (Biennale)"
    },
    {
        "id_key": "assicurazione_rc",
        "name": "Assicurazione RC Auto / Moto",
        "icon": "🛡️",
        "category": "Auto & Mobilità",
        "default_amount": 380.00,
        "default_day": 15,
        "recurrence": "ANNUAL",
        "pattern": "assicuraz|allianz|unipol|genial|prima|linear",
        "description": "Polizza veicolo (annuale o semestrale)"
    },
    {
        "id_key": "scuola_libri",
        "name": "Libri Scolastici & Iscrizioni",
        "icon": "🎒",
        "category": "Shopping & Abbigliamento",
        "default_amount": 250.00,
        "default_day": 15,
        "recurrence": "ANNUAL",
        "pattern": "librer|scuol|cartol",
        "description": "Spese per corredo scolastico e testi (si ripropone ogni Settembre)"
    },
    {
        "id_key": "cambio_gomme",
        "name": "Cambio Gomme Stagionale",
        "icon": "🛞",
        "category": "Auto & Mobilità",
        "default_amount": 50.00,
        "default_day": 15,
        "recurrence": "ANNUAL",
        "pattern": "gomm|pneumat",
        "description": "Montaggio pneumatici stagionali (Nov / Apr)"
    },
    {
        "id_key": "visita_dentista",
        "name": "Controllo Dentista / Visita Speciale",
        "icon": "🩺",
        "category": "Salute & Benessere",
        "default_amount": 180.00,
        "default_day": 20,
        "recurrence": "ANNUAL",
        "pattern": "dentist|stomatolog|odontoiatr|visita",
        "description": "Visite sanitarie programmate annuali (detraibili 730)"
    },
    {
        "id_key": "fondo_pensione",
        "name": "Versamento Fondo Pensione (Deduzione 730)",
        "icon": "📈",
        "category": "Risparmio & Investimenti",
        "default_amount": 500.00,
        "default_day": 20,
        "recurrence": "ANNUAL",
        "pattern": "pensione|fondo|cometa|fonchim|secondapensione",
        "description": "Versamento deducibile a fine anno per saturare il tetto 730 di 5.164 €"
    }
]

def init_fixed_costs_schema():
    """Ensures the fixed_costs and planned_deadlines tables exist."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS fixed_costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            profile_id INTEGER,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            expected_amount REAL NOT NULL,
            due_day INTEGER DEFAULT 1,
            frequency TEXT DEFAULT 'MONTHLY',
            active_months TEXT,
            match_pattern TEXT,
            is_income BOOLEAN DEFAULT 0,
            is_active BOOLEAN DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE SET NULL
        )
    ''')
    
    # 2. Planned Deadlines & Commitments Table (for one-off, seasonal, or recurring yearly spikes)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS planned_deadlines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace_id INTEGER NOT NULL,
            profile_id INTEGER,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            expected_amount REAL NOT NULL,
            year_month TEXT NOT NULL, -- 'YYYY-MM'
            due_day INTEGER DEFAULT 15,
            match_pattern TEXT,
            recurrence TEXT DEFAULT 'ANNUAL', -- 'ANNUAL', 'BIENNIAL', 'SEMIANNUAL', 'ONE_OFF'
            is_paid BOOLEAN DEFAULT 0,
            paid_amount REAL DEFAULT 0.0,
            paid_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE,
            FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE SET NULL
        )
    ''')
    
    # Safe migration: add frequency, active_months if missing in fixed_costs
    cursor.execute("PRAGMA table_info(fixed_costs)")
    cols = [col[1] for col in cursor.fetchall()]
    if "frequency" not in cols:
        cursor.execute("ALTER TABLE fixed_costs ADD COLUMN frequency TEXT DEFAULT 'MONTHLY'")
    if "active_months" not in cols:
        cursor.execute("ALTER TABLE fixed_costs ADD COLUMN active_months TEXT")
    if "life_bucket" not in cols:
        cursor.execute("ALTER TABLE fixed_costs ADD COLUMN life_bucket TEXT")
        
    # Safe migration: add recurrence if missing in planned_deadlines
    cursor.execute("PRAGMA table_info(planned_deadlines)")
    dl_cols = [col[1] for col in cursor.fetchall()]
    if "recurrence" not in dl_cols:
        cursor.execute("ALTER TABLE planned_deadlines ADD COLUMN recurrence TEXT DEFAULT 'ANNUAL'")
        
    conn.commit()
    conn.close()

# Smart recurring items with realistic cadence (e.g. Enel bimestrale mesi pari)
SMART_SEEDS = [
    {
        "name": "Mutuo Prima Casa (BCC)",
        "category": "Casa & Immobili",
        "expected_amount": 1050.00,
        "due_day": 4,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "mutuo",
        "is_income": 0
    },
    {
        "name": "Bolletta Luce & Gas (Enel Energia)",
        "category": "Bollette & Utenze",
        "expected_amount": 162.60,
        "due_day": 24,
        "frequency": "BIMONTHLY_EVEN", # Febbraio, Aprile, Giugno, Agosto, Ottobre, Dicembre
        "active_months": "2,4,6,8,10,12",
        "match_pattern": "enel",
        "is_income": 0
    },
    {
        "name": "Fibra Casa (Iliad)",
        "category": "Digitale, Tech & Tel",
        "expected_amount": 25.99,
        "due_day": 29,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "iliad",
        "is_income": 0
    },
    {
        "name": "SIM Mobile (Iliad)",
        "category": "Digitale, Tech & Tel",
        "expected_amount": 7.99,
        "due_day": 24,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "iliad",
        "is_income": 0
    },
    {
        "name": "Telepass & Pedaggi Autostrada",
        "category": "Auto & Mobilità",
        "expected_amount": 85.00,
        "due_day": 30,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "telepass",
        "is_income": 0
    },
    {
        "name": "Canone Mensile Carta BPER",
        "category": "Tasse, Fisco & Banche",
        "expected_amount": 0.50,
        "due_day": 7,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "canone mensile",
        "is_income": 0
    },
    {
        "name": "Stipendio Mensile (SMC Italia)",
        "category": "Lavoro & Entrate",
        "expected_amount": 3064.44,
        "due_day": 30,
        "frequency": "MONTHLY",
        "active_months": None,
        "match_pattern": "emolumenti|stipendio",
        "is_income": 1
    }
]

def seed_smart_fixed_costs(workspace_id, profile_id=None, force=False):
    """Initializes or refreshes the smart fixed costs rules (only for demo workspace 1 by default)."""
    init_fixed_costs_schema()
    if workspace_id != 1 and not force:
        return
    conn = get_db_connection()
    count = conn.execute("SELECT COUNT(*) FROM fixed_costs WHERE workspace_id = ?", (workspace_id,)).fetchone()[0]
    if count == 0 or force:
        if force:
            conn.execute("DELETE FROM fixed_costs WHERE workspace_id = ?", (workspace_id,))
        for seed in SMART_SEEDS:
            conn.execute('''
                INSERT INTO fixed_costs (workspace_id, profile_id, name, category, expected_amount, due_day, frequency, active_months, match_pattern, is_income, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ''', (workspace_id, profile_id, seed['name'], seed['category'], seed['expected_amount'], seed['due_day'], seed['frequency'], seed['active_months'], seed['match_pattern'], seed['is_income']))
        conn.commit()
    conn.close()

def is_cost_due_in_month(fc, month_num):
    """Determines if a recurring cost falls in the specified month (1-12)."""
    freq = (fc.get('frequency') or 'MONTHLY').upper()
    active_m = fc.get('active_months')
    
    if active_m:
        months_list = [int(x.strip()) for x in str(active_m).split(',') if x.strip().isdigit()]
        if months_list:
            return month_num in months_list
        
    if freq == 'MONTHLY':
        return True
    elif freq == 'BIMONTHLY_EVEN':
        return month_num % 2 == 0
    elif freq == 'BIMONTHLY_ODD':
        return month_num % 2 == 1
    elif freq == 'QUARTERLY':
        return month_num in [3, 6, 9, 12]
    elif freq == 'SEMIANNUAL':
        return month_num in [6, 12]
    elif freq in ('ANNUAL', 'CUSTOM_MONTHS', 'BIENNIAL'):
        return False
        
    return True


def frequency_label(fc):
    """Human Italian label for a fixed-cost cadence."""
    freq = (fc.get('frequency') or 'MONTHLY').upper()
    labels = {
        'MONTHLY': 'Mensile',
        'BIMONTHLY_EVEN': 'Bimestrale · mesi pari',
        'BIMONTHLY_ODD': 'Bimestrale · mesi dispari',
        'QUARTERLY': 'Trimestrale',
        'SEMIANNUAL': 'Semestrale',
        'ANNUAL': 'Annuale',
        'BIENNIAL': 'Biennale',
        'CUSTOM_MONTHS': 'Mesi personalizzati',
    }
    base = labels.get(freq, 'Fissa')
    if freq in ('BIMONTHLY_EVEN', 'BIMONTHLY_ODD', 'QUARTERLY', 'MONTHLY'):
        return base
    active_m = fc.get('active_months')
    if active_m:
        months = []
        for x in str(active_m).split(','):
            x = x.strip()
            if x.isdigit() and 1 <= int(x) <= 12:
                months.append(MONTH_NAMES_IT_SHORT[int(x)])
        if months:
            return f"{base} · {', '.join(months)}"
    return base


def next_due_month_label(fc, from_month):
    """Next calendar month (IT) in which this fixed cost is due, after from_month."""
    try:
        from_month = int(from_month)
    except (TypeError, ValueError):
        from_month = datetime.now().month
    for i in range(0, 12):
        m = ((from_month - 1 + i) % 12) + 1
        if i == 0 and is_cost_due_in_month(fc, m):
            return MONTH_NAMES_IT[m]
        if i > 0 and is_cost_due_in_month(fc, m):
            return MONTH_NAMES_IT[m]
    return None


def resolve_frequency_fields(frequency, custom_months=None, annual_month=None):
    """Maps UI frequency + optional months into (frequency, active_months)."""
    frequency = (frequency or 'MONTHLY').strip().upper()
    active_months = None
    if frequency == 'BIMONTHLY_EVEN':
        active_months = '2,4,6,8,10,12'
    elif frequency == 'BIMONTHLY_ODD':
        active_months = '1,3,5,7,9,11'
    elif frequency == 'QUARTERLY':
        active_months = '3,6,9,12'
    elif frequency == 'SEMIANNUAL':
        try:
            m = int(annual_month) if annual_month else 1
        except (TypeError, ValueError):
            m = 1
        m = max(1, min(12, m))
        m2 = ((m - 1 + 6) % 12) + 1
        active_months = f"{m},{m2}"
    elif frequency in ('ANNUAL', 'BIENNIAL'):
        try:
            m = int(annual_month) if annual_month else None
        except (TypeError, ValueError):
            m = None
        if m and 1 <= m <= 12:
            active_months = str(m)
    elif frequency == 'CUSTOM_MONTHS':
        nums = []
        if isinstance(custom_months, (list, tuple)):
            raw = custom_months
        elif custom_months:
            raw = str(custom_months).split(',')
        else:
            raw = []
        for x in raw:
            xs = str(x).strip()
            if xs.isdigit() and 1 <= int(xs) <= 12:
                nums.append(str(int(xs)))
        active_months = ','.join(nums) if nums else None
    return frequency, active_months


def monthly_equivalent(fc):
    """Rough monthly impact of a fixed cost, for registry KPIs."""
    try:
        amt = float(fc.get('expected_amount') or 0)
    except (TypeError, ValueError):
        amt = 0.0
    if fc.get('is_income'):
        return 0.0
    freq = (fc.get('frequency') or 'MONTHLY').upper()
    if freq == 'MONTHLY':
        return amt
    if freq in ('BIMONTHLY_EVEN', 'BIMONTHLY_ODD'):
        return amt / 2.0
    if freq == 'QUARTERLY':
        return amt / 3.0
    if freq == 'SEMIANNUAL':
        return amt / 6.0
    if freq in ('ANNUAL', 'BIENNIAL'):
        return amt / (12.0 if freq == 'ANNUAL' else 24.0)
    active_m = fc.get('active_months') or ''
    n = len([x for x in str(active_m).split(',') if x.strip().isdigit()])
    return (amt * n / 12.0) if n else amt / 12.0


WORK_NAME_RE = re.compile(
    r"render|cursor|antigravity|github|vercel|netlify|openai|chatgpt|"
    r"notion|figma|canva|adobe|jetbrains|aws|digitalocean|heroku",
    re.IGNORECASE,
)
FLEX_NAME_RE = re.compile(
    r"google\s*one|netflix|spotify|prime|disney|"
    r"youtube|icloud|playstation|xbox|dazn|now\s*tv|"
    r"apple\s*(one|tv)|microsoft\s*365|dropbox|nordvpn|expressvpn",
    re.IGNORECASE,
)
CONNECTIVITY_RE = re.compile(
    r"iliad|tim\b|vodafone|fastweb|windtre|wind\s*tre|fibra|sim\b|mobile|"
    r"adsl|internet|enel|acea|hera|a2a|mutuo|affitto|condominio|telepass",
    re.IGNORECASE,
)
ESSENTIAL_CATS = {
    "Casa & Immobili",
    "Bollette & Utenze",
    "Tasse, Fisco & Banche",
    "Spesa & Alimentari",
    "Salute & Benessere",
    "Lavoro & Entrate",
}
FLEX_CATS = {
    "Ristoranti & Bar",
    "Shopping & Abbigliamento",
    "Viaggi & Tempo Libero",
    "Digitale, Tech & Tel",
}


LIFE_BUCKETS = ("need", "work", "extra")
LIFE_BUCKET_META = (
    {"key": "need", "label": "Necessaria", "hint": "Casa, utenze, mutuo, SIM"},
    {"key": "work", "label": "Lavoro", "hint": "Tool e costi professionali"},
    {"key": "extra", "label": "Extra", "hint": "Abbonamenti e superfluo"},
)
_BUCKET_ALIASES = {
    "need": "need",
    "essential": "need",
    "necessaria": "need",
    "necessary": "need",
    "work": "work",
    "lavoro": "work",
    "income": "work",
    "extra": "extra",
    "flex": "extra",
}


def classify_spend_bucket(name, category, is_income=False):
    """Heuristic: need | work | extra."""
    if is_income:
        return "work"
    blob = f"{name or ''} {category or ''}"
    if WORK_NAME_RE.search(blob):
        return "work"
    if FLEX_NAME_RE.search(blob):
        return "extra"
    if CONNECTIVITY_RE.search(blob):
        return "need"
    cat = category or ""
    if cat in ESSENTIAL_CATS:
        return "need"
    if cat in FLEX_CATS:
        return "extra"
    if cat in ("Auto & Mobilità", "Auto & Trasporti"):
        return "need"
    return "need"


def normalize_life_bucket(raw, name=None, category=None, is_income=False):
    """Persisted value if valid, otherwise heuristic."""
    key = _BUCKET_ALIASES.get((raw or "").strip().lower())
    if key in LIFE_BUCKETS:
        return key
    return classify_spend_bucket(name, category, is_income)


def is_mortgage_fixed_item(fc):
    blob = f"{fc.get('name') or ''} {fc.get('match_pattern') or ''} {fc.get('category') or ''}".lower()
    try:
        amt = abs(float(fc.get("expected_amount") or 0))
    except (TypeError, ValueError):
        amt = 0.0
    if "mutuo" in blob or "prima casa" in blob:
        return True
    if 900 <= amt <= 1300 and ("casa" in blob or "immobili" in blob):
        return True
    return False


def next_life_bucket(current):
    order = list(LIFE_BUCKETS)
    try:
        i = order.index(current)
    except ValueError:
        i = 0
    return order[(i + 1) % len(order)]


def _build_fixed_board(due_items, skipped_items, mortgage_rule=None):
    board = {}
    for meta in LIFE_BUCKET_META:
        board[meta["key"]] = {
            "key": meta["key"],
            "label": meta["label"],
            "hint": meta["hint"],
            "due": [],
            "skipped": [],
            "due_total": 0.0,
        }
    for item in due_items or []:
        b = item.get("life_bucket") or "need"
        if b not in board:
            b = "need"
        board[b]["due"].append(item)
        if not item.get("is_income"):
            amt = item.get("actual_amount") if item.get("is_paid") else item.get("expected_amount")
            board[b]["due_total"] += float(amt or 0)
    for item in skipped_items or []:
        b = item.get("life_bucket") or "need"
        if b not in board:
            b = "need"
        board[b]["skipped"].append(item)
    if mortgage_rule and mortgage_rule.get("inactive"):
        b = mortgage_rule.get("life_bucket") or "need"
        if b not in board:
            b = "need"
        already = any(
            (it.get("id") == mortgage_rule.get("id"))
            for it in board[b]["due"] + board[b]["skipped"]
        )
        if not already:
            board[b]["due"].insert(0, mortgage_rule)
    for col in board.values():
        col["due_total"] = round(col["due_total"], 2)
        col["count"] = len(col["due"]) + len(col["skipped"])
    return [board[k] for k in LIFE_BUCKETS]


def build_spend_recap(
    expected_income,
    fixed_due,
    fixed_skipped,
    variable_txs,
    investments_total,
    deadlines_total,
):
    """Month recap: structural vs extra, so the user sees what can be cut."""
    income = float(expected_income or 0)
    essential_fixed = 0.0
    work_fixed = 0.0
    flex_fixed = 0.0
    essential_items = []
    flex_items = []

    for it in list(fixed_due or []) + list(fixed_skipped or []):
        if it.get("is_income"):
            continue
        amt = float(it.get("expected_amount") or 0)
        due = bool(it.get("is_due_this_month") or it.get("is_paid"))
        bucket = it.get("life_bucket") or classify_spend_bucket(it.get("name"), it.get("category"), False)
        row = {
            "id": it.get("id"),
            "name": it.get("name"),
            "amount": amt,
            "due_this_month": due,
            "frequency_label": it.get("frequency_label") or "",
            "bucket": bucket,
        }
        if bucket == "extra":
            flex_items.append(row)
            if due:
                flex_fixed += amt
        elif bucket == "work":
            if due:
                work_fixed += amt
        else:
            essential_items.append(row)
            if due:
                essential_fixed += amt

    flex_var = 0.0
    need_var = 0.0
    flex_var_by_cat = {}
    for tx in variable_txs or []:
        amt = float(tx.get("amount") or 0)
        bucket = classify_spend_bucket(tx.get("display_title") or tx.get("description"), tx.get("category"))
        if bucket == "extra":
            flex_var += amt
            cat = tx.get("category") or "Altro"
            flex_var_by_cat[cat] = flex_var_by_cat.get(cat, 0.0) + amt
        else:
            need_var += amt

    flex_var_cats = [
        {"name": k, "amount": v}
        for k, v in sorted(flex_var_by_cat.items(), key=lambda x: x[1], reverse=True)
    ][:6]
    flex_items.sort(key=lambda x: x["amount"], reverse=True)

    extra_this_month = flex_fixed + flex_var
    committed = essential_fixed + work_fixed + flex_fixed + float(deadlines_total or 0)
    inv = float(investments_total or 0)
    leftover = income - committed - flex_var - need_var - inv
    extra_pct = round((extra_this_month / income * 100), 1) if income > 0 else 0.0
    essential_pct = round(((essential_fixed + need_var) / income * 100), 1) if income > 0 else 0.0

    recoverable = flex_fixed
    top_cut = flex_items[:3]
    names = ", ".join(x["name"] for x in top_cut[:2]) if top_cut else ""

    if extra_this_month <= 0 and not flex_items:
        verdict = "Questo mese non vedo extra evidenti: quasi tutto è strutturale (casa, utenze, connettività)."
        tone = "ok"
    elif extra_pct >= 18:
        verdict = f"Le extra pesano {extra_pct}% delle entrate. C'è margine: {names} e le spese variabili di svago."
        tone = "warn"
    elif extra_pct >= 8:
        verdict = f"Extra sotto controllo ({extra_pct}% delle entrate). Tagliare {names or 'gli abbonamenti digitali'} libera circa {flex_fixed:.0f}€ sulle fisse."
        tone = "mid"
    else:
        verdict = f"Poco superfluo sulle fisse. Il grasso, se c'è, sta nelle variabili ({flex_var:.0f}€)."
        tone = "ok"

    def _pct(part):
        tot = max(income, committed + flex_var + need_var + inv, 1.0)
        return max(0.0, min(100.0, round(part / tot * 100, 1)))

    return {
        "essential_fixed": round(essential_fixed, 2),
        "work_fixed": round(work_fixed, 2),
        "flex_fixed": round(flex_fixed, 2),
        "need_variable": round(need_var, 2),
        "flex_variable": round(flex_var, 2),
        "investments": round(inv, 2),
        "deadlines": round(float(deadlines_total or 0), 2),
        "extra_this_month": round(extra_this_month, 2),
        "extra_pct": extra_pct,
        "essential_pct": essential_pct,
        "leftover": round(leftover, 2),
        "income": round(income, 2),
        "flex_items": flex_items,
        "flex_var_cats": flex_var_cats,
        "recoverable_fixed": round(recoverable, 2),
        "verdict": verdict,
        "tone": tone,
        "bar": {
            "essential": _pct(essential_fixed + need_var),
            "work": _pct(work_fixed),
            "flex": _pct(extra_this_month),
            "deadlines": _pct(float(deadlines_total or 0)),
            "investments": _pct(inv),
            "leftover": _pct(max(0.0, leftover)),
        },
    }


def list_fixed_costs_registry(workspace_id, profile_id=None):
    """All fixed-cost rules (active and inactive) for the management page."""
    init_fixed_costs_schema()
    conn = get_db_connection()
    q = "SELECT * FROM fixed_costs WHERE workspace_id = ?"
    params = [workspace_id]
    if profile_id:
        q += " AND (profile_id = ? OR profile_id IS NULL)"
        params.append(profile_id)
    q += " ORDER BY is_active DESC, is_income DESC, due_day ASC, name ASC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    today_m = datetime.now().month
    items = []
    for r in rows:
        item = dict(r)
        item['frequency_label'] = frequency_label(item)
        item['due_this_month'] = is_cost_due_in_month(item, today_m)
        nxt = next_due_month_label(item, today_m)
        item['next_due_label'] = nxt
        item['monthly_equivalent'] = round(monthly_equivalent(item), 2)
        item['life_bucket'] = normalize_life_bucket(
            item.get('life_bucket'),
            item.get('name'),
            item.get('category'),
            item.get('is_income'),
        )
        item['next_life_bucket'] = next_life_bucket(item['life_bucket'])
        items.append(item)
    return items

_LIFE_LABELS = {"need": "Necessaria", "work": "Lavoro", "extra": "Extra"}


def load_active_fixed_rules(workspace_id):
    """Compiled matchers for active fixed-cost rules."""
    init_fixed_costs_schema()
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT id, name, match_pattern, expected_amount, life_bucket, category, is_income
        FROM fixed_costs
        WHERE workspace_id = ? AND is_active = 1
        """,
        (workspace_id,),
    ).fetchall()
    conn.close()
    rules = []
    for r in rows:
        item = dict(r)
        raw = (item.get("match_pattern") or "").strip() or (item.get("name") or "").strip()
        if not raw:
            continue
        compiled = compile_fixed_pattern(raw)
        if not compiled:
            continue
        pat = raw
        bucket = normalize_life_bucket(
            item.get("life_bucket"),
            item.get("name"),
            item.get("category"),
            item.get("is_income"),
        )
        rules.append({
            "id": item["id"],
            "name": item["name"],
            "life_bucket": bucket,
            "life_label": _LIFE_LABELS.get(bucket, ""),
            "expected_amount": item.get("expected_amount"),
            "pattern": pat,
            "rx": compiled,
        })
    rules.sort(key=lambda x: len(x["pattern"]), reverse=True)
    return rules


def match_fixed_rule_for_text(text, rules):
    blob = text or ""
    blob_l = blob.lower()
    if not blob.strip() or not rules:
        return None
    for rule in rules:
        if "directa" in blob_l and "directa" not in (rule.get("pattern") or "").lower():
            continue
        if desc_matches_fixed_pattern(rule.get("pattern") or "", blob):
            return {
                "id": rule["id"],
                "name": rule["name"],
                "life_bucket": rule["life_bucket"],
                "life_label": rule["life_label"],
                "expected_amount": rule["expected_amount"],
            }
    return None


def annotate_fixed_cost_matches(tx_list, workspace_id, extra_groups=None):
    """Stamp `fixed_rule` on transactions (and optional merchant groups)."""
    rules = load_active_fixed_rules(workspace_id)
    for tx in tx_list or []:
        blob = f"{tx.get('description') or ''} {tx.get('raw_description') or ''}"
        tx["fixed_rule"] = match_fixed_rule_for_text(blob, rules)
    for group in extra_groups or []:
        blob = group.get("pattern") or group.get("name") or ""
        hit = match_fixed_rule_for_text(blob, rules)
        if not hit:
            for tx in group.get("transactions") or []:
                if tx.get("fixed_rule"):
                    hit = tx["fixed_rule"]
                    break
        group["fixed_rule"] = hit
    return rules


def calculate_average_monthly_income(conn, workspace_id, profile_id=None, exclude_month=None):
    """
    Calculates the realistic monthly income baseline:
    1. First checks for configured fixed income rules (e.g. Stipendio Base).
    2. Otherwise calculates median external salary inflows, ignoring internal transfers (ricariche prepagata/giroconti).
    """
    # 1. Check if an active fixed income rule exists for this profile/workspace
    fc_query = "SELECT SUM(expected_amount) as total_fixed_inc FROM fixed_costs WHERE workspace_id = ? AND is_income = 1 AND is_active = 1"
    fc_params = [workspace_id]
    if profile_id:
        fc_query += " AND (profile_id = ? OR profile_id IS NULL)"
        fc_params.append(profile_id)
    fc_row = conn.execute(fc_query, fc_params).fetchone()
    if fc_row and fc_row['total_fixed_inc'] and fc_row['total_fixed_inc'] > 0:
        return fc_row['total_fixed_inc']

    # 2. Historical query excluding internal transfers and card topups
    query = '''
        SELECT amount 
        FROM transactions
        WHERE workspace_id = ? 
          AND amount > 500
          AND is_transfer = 0
          AND LOWER(description) NOT LIKE '%ric.prep%'
          AND LOWER(description) NOT LIKE '%giroconto%'
          AND LOWER(description) NOT LIKE '%postagiro%'
    '''
    params = [workspace_id]
    if profile_id:
        query += " AND profile_id = ?"
        params.append(profile_id)
    if exclude_month:
        query += " AND substr(date, 1, 7) != ?"
        params.append(exclude_month)
        
    query += " ORDER BY date DESC LIMIT 6"
    rows = conn.execute(query, params).fetchall()
    
    if rows:
        amounts = sorted([r['amount'] for r in rows])
        # Use median to avoid 14th month / bonuses distorting standard budget
        mid = len(amounts) // 2
        median_val = amounts[mid] if len(amounts) % 2 != 0 else (amounts[mid-1] + amounts[mid]) / 2
        return median_val
            
    # For demo workspace 1, fallback to demo baseline. For real/new workspaces with no data, return 0.0
    if workspace_id == 1:
        return 3064.44 if (not profile_id or profile_id == 2) else 1980.00
    return 0.0


def estimate_thirteenth_salary(conn, workspace_id, profile_id, year, monthly_baseline):
    """Net 13ª attesa a dicembre: cedolino month=13, altrimenti extra EMOLUMENTI di dicembre scorso."""
    baseline = float(monthly_baseline or 0)
    ps_q = "SELECT net_amount FROM paystubs WHERE workspace_id = ? AND month = 13 AND net_amount > 0"
    ps_p = [workspace_id]
    if profile_id:
        ps_q += " AND (profile_id = ? OR profile_id IS NULL)"
        ps_p.append(profile_id)
    ps_q += " AND year IN (?, ?) ORDER BY year DESC LIMIT 1"
    ps_p.extend([year, year - 1])
    try:
        ps = conn.execute(ps_q, ps_p).fetchone()
    except Exception:
        ps = None
    if ps and ps["net_amount"]:
        return round(float(ps["net_amount"]), 2)

    tx_q = """
        SELECT amount, date, description, tags, category, sub_category, is_transfer
        FROM transactions
        WHERE workspace_id = ?
          AND amount > 500
          AND substr(date, 1, 4) = ?
          AND substr(date, 6, 2) = '12'
    """
    tx_p = [workspace_id, str(year - 1)]
    if profile_id:
        tx_q += " AND profile_id = ?"
        tx_p.append(profile_id)
    tx_q += " ORDER BY date ASC"
    salary_hits = []
    try:
        rows = conn.execute(tx_q, tx_p).fetchall()
    except Exception:
        rows = []
    for row in rows:
        if is_internal_giroconto(row):
            continue
        if is_salary_inflow(row):
            salary_hits.append(float(row["amount"] or 0))
    if len(salary_hits) >= 2:
        extra = round(sum(salary_hits) - baseline, 2)
        if extra >= baseline * 0.4:
            return extra
        return round(max(salary_hits), 2)
    if len(salary_hits) == 1 and salary_hits[0] >= baseline * 1.4:
        return round(salary_hits[0] - baseline, 2)
    if baseline > 0:
        return round(baseline, 2)
    return 0.0


def get_monthly_cashflow_data(workspace_id, profile_id=None, year_month=None):
    """
    Computes complete monthly budgeting based on POTENTIAL MONTHLY INCOME (Stipendio / Media Entrate),
    actual fixed expenses due for THIS specific month (with bimestral cadence support),
    and remaining disposable budget for the month.
    """
    init_fixed_costs_schema()
    seed_smart_fixed_costs(workspace_id, profile_id)
    now = datetime.now()
    conn = get_db_connection()
    
    if not year_month:
        # Dal 1° del mese il cashflow è sempre il mese di calendario corrente,
        # anche se non ci sono ancora movimenti importati.
        year_month = now.strftime("%Y-%m")
        
    seed_smart_fixed_costs(workspace_id, profile_id)
    
    try:
        y, m = map(int, year_month.split("-"))
    except Exception:
        y, m = now.year, now.month
        year_month = f"{y:04d}-{m:02d}"
        
    _, num_days_in_month = calendar.monthrange(y, m)
    is_current_month = (y == now.year and m == now.month)
    current_day = now.day if is_current_month else (num_days_in_month if (y < now.year or (y == now.year and m < now.month)) else 1)
    days_remaining = max(num_days_in_month - current_day, 1)

    # 1. Available Months in Database
    month_rows = conn.execute('''
        SELECT DISTINCT substr(date, 1, 7) as ym 
        FROM transactions 
        WHERE workspace_id = ? 
        ORDER BY ym DESC
    ''', (workspace_id,)).fetchall()
    available_months = [r['ym'] for r in month_rows if r['ym']]
    if year_month not in available_months:
        available_months.insert(0, year_month)
        available_months.sort(reverse=True)

    # 2. Total Accumulated Liquid Balance (Reserve)
    bal_query = "SELECT SUM(balance) as total FROM accounts WHERE workspace_id = ?"
    bal_params = [workspace_id]
    if profile_id:
        bal_query += " AND profile_id = ?"
        bal_params.append(profile_id)
    bal_row = conn.execute(bal_query, bal_params).fetchone()
    total_liquid_reserve = bal_row['total'] if bal_row and bal_row['total'] else 0.0

    # 3. Retrieve Transactions for Selected Month
    tx_query = "SELECT * FROM transactions WHERE workspace_id = ? AND substr(date, 1, 7) = ?"
    tx_params = [workspace_id, year_month]
    if profile_id:
        tx_query += " AND profile_id = ?"
        tx_params.append(profile_id)
    tx_rows = conn.execute(tx_query, tx_params).fetchall()
    
    actual_month_income = 0.0
    actual_month_expenses = 0.0
    actual_salary_income = 0.0
    actual_other_income = 0.0
    for tx in tx_rows:
        amt = tx['amount'] or 0.0
        if amt > 0 and is_expense_reimbursement(tx):
            actual_month_income += amt
            actual_other_income += amt
            continue
        if is_internal_giroconto(tx):
            continue
        if amt > 0:
            actual_month_income += amt
            if is_salary_inflow(tx):
                actual_salary_income += amt
            else:
                actual_other_income += amt
        else:
            actual_month_expenses += abs(amt)

    # 4. POTENTIAL / EXPECTED MONTHLY INCOME
    # Stipendio (regola fissa / media) + 13ª a dicembre + altre entrate già arrivate.
    avg_3m_income = calculate_average_monthly_income(conn, workspace_id, profile_id, exclude_month=year_month if is_current_month else None)
    thirteenth_expected = 0.0
    if m == 12:
        thirteenth_expected = estimate_thirteenth_salary(conn, workspace_id, profile_id, y, avg_3m_income)
    salary_pack = avg_3m_income + thirteenth_expected
    if actual_salary_income >= (salary_pack * 0.7) and actual_salary_income > 0:
        salary_expected = actual_salary_income
    else:
        salary_expected = max(actual_salary_income, salary_pack)
    expected_month_income = round(salary_expected + actual_other_income, 2)

    # 5. Fetch Fixed Costs & Filter ONLY THOSE DUE IN THIS SPECIFIC MONTH (m)
    fc_query = "SELECT * FROM fixed_costs WHERE workspace_id = ? AND is_active = 1"
    fc_params = [workspace_id]
    if profile_id:
        fc_query += " AND (profile_id = ? OR profile_id IS NULL)"
        fc_params.append(profile_id)
    fc_query += " ORDER BY is_income DESC, due_day ASC"
    
    all_fixed_rows = conn.execute(fc_query, fc_params).fetchall()
    assigned_fixed = assign_fixed_cost_matches(all_fixed_rows, tx_rows)
    
    fixed_items_due = []
    fixed_items_skipped = []
    
    total_fixed_expenses_expected = 0.0
    total_fixed_expenses_paid = 0.0
    total_fixed_expenses_pending = 0.0

    for fc in all_fixed_rows:
        item = dict(fc)
        due_this_month = is_cost_due_in_month(item, m)
        item['is_due_this_month'] = due_this_month
        
        matched_txs = assigned_fixed.get(fc['id'], [])
                    
        is_paid = len(matched_txs) > 0
        actual_amount = sum(abs(t['amount']) for t in matched_txs) if is_paid else 0.0
        paid_date = matched_txs[0]['date'] if is_paid else None
        
        tx_tags = " ".join([t['tags'] or '' for t in matched_txs]) if matched_txs else ""
        disp_title, clean_tg = format_clean_tag_display(
            raw_name=fc['name'],
            tags=tx_tags,
            match_pattern=fc['match_pattern'] or '',
            category=fc['category'] or '',
            amount=actual_amount if is_paid else fc['expected_amount']
        )
        item['display_title'] = disp_title
        item['clean_tag'] = clean_tg
        
        item['is_paid'] = is_paid
        item['actual_amount'] = actual_amount
        item['paid_date'] = paid_date
        item['matched_tx_ids'] = [t['id'] for t in matched_txs]
        item['frequency_label'] = frequency_label(item)
        item['next_due_label'] = next_due_month_label(item, m)
        item['life_bucket'] = normalize_life_bucket(
            item.get('life_bucket'),
            item.get('name'),
            item.get('category'),
            item.get('is_income'),
        )
        item['spend_bucket'] = item['life_bucket']
        item['next_life_bucket'] = next_life_bucket(item['life_bucket'])
        item['is_mortgage'] = is_mortgage_fixed_item(item)
        item['inactive'] = False
        
        if due_this_month or is_paid:
            exp_amt = fc['expected_amount']
            if not fc['is_income']:
                total_fixed_expenses_expected += exp_amt
                if is_paid:
                    total_fixed_expenses_paid += actual_amount
                else:
                    total_fixed_expenses_pending += exp_amt
            fixed_items_due.append(item)
        else:
            fixed_items_skipped.append(item)

    mort_query = "SELECT * FROM fixed_costs WHERE workspace_id = ? AND (is_income = 0 OR is_income IS NULL)"
    mort_params = [workspace_id]
    if profile_id:
        mort_query += " AND (profile_id = ? OR profile_id IS NULL)"
        mort_params.append(profile_id)
    mortgage_rule = None
    for mrow in conn.execute(mort_query, mort_params).fetchall():
        md = dict(mrow)
        if not is_mortgage_fixed_item(md):
            continue
        md["is_active"] = bool(md.get("is_active"))
        md["life_bucket"] = normalize_life_bucket(
            md.get("life_bucket"), md.get("name"), md.get("category"), False
        )
        md["frequency_label"] = frequency_label(md)
        md["is_mortgage"] = True
        md["inactive"] = not md["is_active"]
        md["is_paid"] = False
        md["is_income"] = 0
        if mortgage_rule is None or float(md.get("expected_amount") or 0) > float(mortgage_rule.get("expected_amount") or 0):
            mortgage_rule = md

    # 6.5. PLANNED DEADLINES / IMPEGNI DEL MESE (es. Bollo, TARI, Revisione)
    # Smart Auto-Rollover: If recurring deadlines exist in past years/months, automatically project them into this year_month!
    try:
        cur_year, cur_month = [int(x) for x in year_month.split('-')]
        all_recurring = conn.execute("""
            SELECT * FROM planned_deadlines 
            WHERE workspace_id = ? AND recurrence IN ('ANNUAL', 'BIENNIAL', 'SEMIANNUAL')
        """, (workspace_id,)).fetchall()
        
        for rec in all_recurring:
            rec_dict = dict(rec)
            rec_type = rec_dict.get('recurrence')
            orig_ym = rec_dict.get('year_month')
            
            should_exist = False
            if orig_ym:
                try:
                    orig_y, orig_m = [int(x) for x in orig_ym.split('-')]
                    if rec_type == 'ANNUAL' and orig_m == cur_month:
                        should_exist = True
                    elif rec_type == 'BIENNIAL' and orig_m == cur_month and ((cur_year - orig_y) % 2 == 0):
                        should_exist = True
                    elif rec_type == 'SEMIANNUAL' and (orig_m == cur_month or (orig_m + 6 - 1) % 12 + 1 == cur_month):
                        should_exist = True
                except Exception:
                    pass
            
            if should_exist:
                check_existing = conn.execute("""
                    SELECT id FROM planned_deadlines 
                    WHERE workspace_id = ? AND year_month = ? AND (name = ? OR match_pattern = ?)
                """, (workspace_id, year_month, rec_dict['name'], rec_dict.get('match_pattern'))).fetchone()
                
                if not check_existing:
                    try:
                        conn.execute("""
                            INSERT INTO planned_deadlines (
                                workspace_id, profile_id, name, category, expected_amount,
                                year_month, due_day, recurrence, match_pattern, is_paid
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """, (
                            workspace_id,
                            rec_dict.get('profile_id'),
                            rec_dict['name'],
                            rec_dict.get('category') or 'Spese Straordinarie',
                            rec_dict.get('expected_amount') or 0.0,
                            year_month,
                            rec_dict.get('due_day') or 1,
                            rec_type,
                            rec_dict.get('match_pattern')
                        ))
                        conn.commit()
                    except Exception:
                        pass
    except Exception:
        pass

    dl_query = "SELECT * FROM planned_deadlines WHERE workspace_id = ? AND year_month = ?"
    dl_params = [workspace_id, year_month]
    if profile_id:
        dl_query += " AND (profile_id = ? OR profile_id IS NULL)"
        dl_params.append(profile_id)
    dl_query += " ORDER BY due_day ASC, id ASC"
    
    deadlines_rows = conn.execute(dl_query, dl_params).fetchall()
    
    planned_deadlines_list = []
    total_deadlines_expected = 0.0
    total_deadlines_paid = 0.0
    total_deadlines_pending = 0.0
    
    for dl in deadlines_rows:
        item = dict(dl)
        pat = dl['match_pattern'] or dl['name']
        
        # Check if matched in this month's transactions
        matched_txs = []
        for tx in tx_rows:
            if is_internal_giroconto(tx):
                continue
            desc = (tx['description'] or '') + " " + (tx['raw_description'] or '')
            if desc_matches_fixed_pattern(pat, desc) and tx['amount'] < 0:
                matched_txs.append(tx)
                
        auto_matched = len(matched_txs) > 0
        is_paid = bool(item.get('is_paid')) or auto_matched
        paid_amt = sum(abs(t['amount']) for t in matched_txs) if auto_matched else (item.get('paid_amount') or item['expected_amount']) if is_paid else 0.0
        paid_dt = matched_txs[0]['date'] if auto_matched else (item.get('paid_date') or None)
        
        tx_tags = " ".join([t['tags'] or '' for t in matched_txs]) if matched_txs else ""
        disp_title, clean_tg = format_clean_tag_display(
            raw_name=dl['name'],
            tags=tx_tags,
            match_pattern=dl['match_pattern'] or '',
            category=dl['category'] or '',
            amount=paid_amt if is_paid else dl['expected_amount']
        )
        item['display_title'] = disp_title
        item['clean_tag'] = clean_tg
        
        item['is_paid'] = is_paid
        item['auto_matched'] = auto_matched
        item['actual_amount'] = paid_amt
        item['paid_date'] = paid_dt
        item['matched_tx_ids'] = [t['id'] for t in matched_txs]
        
        total_deadlines_expected += item['expected_amount']
        if is_paid:
            total_deadlines_paid += paid_amt
        else:
            total_deadlines_pending += item['expected_amount']
            
        planned_deadlines_list.append(item)

    # 6.6. Extract Variable Transactions & Separate Investments / PAC
    all_matched_ids = set()
    for fi in fixed_items_due:
        for tid in fi.get('matched_tx_ids', []):
            all_matched_ids.add(tid)
    for dl in planned_deadlines_list:
        for tid in dl.get('matched_tx_ids', []):
            all_matched_ids.add(tid)
            
    variable_tx_list = []
    investment_tx_list = []
    
    for tx in tx_rows:
        if is_internal_giroconto(tx):
            continue
        if tx['amount'] < 0 and tx['id'] not in all_matched_ids:
            tx_tags_raw = (tx['tags'] or '').strip()
            vt_title, vt_tag = format_clean_tag_display(
                raw_name=tx['description'],
                tags=tx_tags_raw,
                match_pattern="",
                category=tx['category'] or '',
                amount=abs(tx['amount'])
            )
            
            tx_data_item = {
                'id': tx['id'],
                'date': tx['date'],
                'amount': abs(tx['amount']),
                'category': tx['category'] or 'Altro',
                'description': tx['description'] or 'Spesa',
                'display_title': vt_title,
                'clean_tag': vt_tag
            }
            
            # Check if this transaction is an investment (e.g. Directa, ETF, PAC, broker)
            is_inv = (
                (vt_tag in ['DIRECTA', 'PAC', 'ETF', 'INVESTIMENTI', 'INVESTIMENTI_PAC'])
                or ('directa' in (tx['description'] or '').lower())
                or ('investiment' in (tx['category'] or '').lower())
                or ('investiment' in tx_tags_raw.lower())
            )
            
            if is_inv:
                investment_tx_list.append(tx_data_item)
            else:
                variable_tx_list.append(tx_data_item)
            
    # Sort by date descending
    variable_tx_list.sort(key=lambda x: x['date'], reverse=True)
    investment_tx_list.sort(key=lambda x: x['date'], reverse=True)

    # Variable Expenses & Investments totals
    variable_expenses = sum(t['amount'] for t in variable_tx_list)
    total_investments_month = sum(t['amount'] for t in investment_tx_list)

    # 7. MONTHLY BUDGET & DISPOSABLE INCOME (Calibrato su stipendio, costi fissi, tutte le scadenze del mese e investimenti!)
    # Se il mese presenta scadenze straordinarie (es. Bollo, TARI) sia pagate che pendenti, vanno entrambe dedotte dal budget mensile.
    total_all_deadlines = total_deadlines_paid + total_deadlines_pending
    monthly_net_margin = max(0.0, expected_month_income - total_fixed_expenses_expected)
    committed_out = (
        variable_expenses
        + total_fixed_expenses_expected
        + total_all_deadlines
        + total_investments_month
    )
    cash_left_this_month = round(expected_month_income - committed_out, 2)
    monthly_safe_to_spend = max(0.0, cash_left_this_month)
    monthly_budget_overrun = max(0.0, committed_out - expected_month_income)
    daily_safe_budget = (
        round(monthly_safe_to_spend / days_remaining, 2) if days_remaining > 0 else 0.0
    )
    burn_rate_daily = actual_month_expenses / current_day if current_day > 0 else 0.0

    MESI_IT = ["Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"]
    month_name_it = f"{MESI_IT[m-1]} {y}"
    daily_avg_spend = actual_month_expenses / num_days_in_month if num_days_in_month > 0 else 0.0

    # Extended Month List with Italian names
    available_months_extended = []
    for ym in available_months:
        try:
            ey, em_idx = map(int, ym.split("-"))
            em_name = f"{MESI_IT[em_idx-1]} {ey}"
        except Exception:
            em_name = ym
        is_cur = (ym == datetime.now().strftime("%Y-%m"))
        available_months_extended.append({
            "value": ym,
            "label": f"{em_name} (Mese Corrente)" if is_cur else em_name,
            "is_current": is_cur
        })

    # 7.5. RETROSPECTIVE & HISTORICAL MONTH PERFORMANCE ANALYTICS
    net_savings = actual_month_income - actual_month_expenses
    savings_rate = round((net_savings / actual_month_income * 100), 1) if actual_month_income > 0 else 0.0

    # Previous Month Calculation (for Month-over-Month MoM Comparison)
    if m == 1:
        prev_y, prev_m = y - 1, 12
    else:
        prev_y, prev_m = y, m - 1
    prev_year_month = f"{prev_y:04d}-{prev_m:02d}"
    prev_month_name_it = f"{MESI_IT[prev_m-1]} {prev_y}"

    # Next Month Calculation
    if m == 12:
        next_y, next_m = y + 1, 1
    else:
        next_y, next_m = y, m + 1
    next_year_month = f"{next_y:04d}-{next_m:02d}"
    next_month_name_it = f"{MESI_IT[next_m-1]} {next_y}"

    prev_tx_query = "SELECT t.*, a.name as account_name FROM transactions t LEFT JOIN accounts a ON t.account_id = a.id WHERE t.workspace_id = ? AND substr(t.date, 1, 7) = ?"
    prev_tx_params = [workspace_id, prev_year_month]
    if profile_id:
        prev_tx_query += " AND t.profile_id = ?"
        prev_tx_params.append(profile_id)
    prev_tx_rows = conn.execute(prev_tx_query, prev_tx_params).fetchall()

    prev_month_expenses = 0.0
    prev_category_totals = {}
    for ptx in prev_tx_rows:
        if is_internal_giroconto(ptx):
            continue
        if ptx['amount'] < 0:
            p_amt = abs(ptx['amount'])
            prev_month_expenses += p_amt
            p_cat = ptx['category'] or 'Altro'
            prev_category_totals[p_cat] = prev_category_totals.get(p_cat, 0.0) + p_amt

    mom_diff_expenses = actual_month_expenses - prev_month_expenses
    mom_diff_pct = round((mom_diff_expenses / prev_month_expenses * 100), 1) if prev_month_expenses > 0 else None
    
    # Category Metadata: Colors & Icons dynamically built from MACRO_CATEGORIES
    CATEGORY_META = {
        k: {"icon": v["icon"], "color": v["color"]}
        for k, v in MACRO_CATEGORIES.items()
    }
    # Backward-compatibility aliases for any legacy custom named categories
    CATEGORY_META.update({
        "Casa & Utenze": {"icon": "🏠", "color": "#3b82f6"},
        "Svago & Ristoranti": {"icon": "🍽️", "color": "#f97316"},
        "Auto & Trasporti": {"icon": "🚗", "color": "#f59e0b"},
        "Tasse & Finanza": {"icon": "🏛️", "color": "#6366f1"},
        "Shopping & Personale": {"icon": "🛍️", "color": "#ec4899"},
        "Lavoro & Formazione": {"icon": "💼", "color": "#a855f7"},
        "Risparmio & Futuro": {"icon": "📈", "color": "#059669"},
        "Altro": {"icon": "📦", "color": "#94a3b8"}
    })

    # Category Breakdown & Transactions Drill-down for this month
    category_totals_dict = {}
    category_txs_dict = {}
    
    # Fetch accounts map for tx description enrichment if needed
    for tx in tx_rows:
        if is_internal_giroconto(tx):
            continue
        if tx['amount'] < 0:
            c = tx['category'] or 'Altro'
            amt_val = abs(tx['amount'])
            category_totals_dict[c] = category_totals_dict.get(c, 0.0) + amt_val
            if c not in category_txs_dict:
                category_txs_dict[c] = []
            category_txs_dict[c].append({
                'id': tx['id'],
                'date': tx['date'],
                'amount': amt_val,
                'description': tx['description'] or 'Spesa',
                'raw_description': tx['raw_description'] if ('raw_description' in tx.keys() if hasattr(tx, 'keys') else 'raw_description' in tx) and tx['raw_description'] else '',
                'category': c,
                'sub_category': tx['sub_category'] if ('sub_category' in tx.keys() if hasattr(tx, 'keys') else 'sub_category' in tx) and tx['sub_category'] else '',
                'tags': tx['tags'] if ('tags' in tx.keys() if hasattr(tx, 'keys') else 'tags' in tx) and tx['tags'] else ''
            })
            
    category_breakdown = []
    chart_colors = []
    chart_labels = []
    chart_values = []

    for c_name, c_amt in sorted(category_totals_dict.items(), key=lambda x: x[1], reverse=True):
        c_pct = round((c_amt / actual_month_expenses * 100), 1) if actual_month_expenses > 0 else 0.0
        meta = CATEGORY_META.get(c_name, {"icon": "🏷️", "color": "#94a3b8"})
        
        # Sort category transactions by amount descending (highest impact first), then date
        c_txs = category_txs_dict.get(c_name, [])
        c_txs.sort(key=lambda x: (x['amount'], x['date']), reverse=True)

        # MoM comparison for this category
        prev_c_amt = prev_category_totals.get(c_name, 0.0)
        c_diff_amt = c_amt - prev_c_amt
        c_diff_pct = round((c_diff_amt / prev_c_amt * 100), 1) if prev_c_amt > 0 else None

        category_breakdown.append({
            "name": c_name,
            "icon": meta["icon"],
            "color": meta["color"],
            "amount": c_amt,
            "percent": c_pct,
            "tx_count": len(c_txs),
            "transactions": c_txs,
            "prev_amount": prev_c_amt,
            "diff_amount": c_diff_amt,
            "diff_pct": c_diff_pct
        })
        chart_labels.append(f"{meta['icon']} {c_name}")
        chart_values.append(round(c_amt, 2))
        chart_colors.append(meta["color"])
        
    # Month financial verdict
    if net_savings > 0:
        if savings_rate >= 20:
            verdict_title = "🌟 Mese Eccellente"
            verdict_badge = "success"
            verdict_desc = f"Hai accantonato il {savings_rate}% del reddito ({net_savings:+.2f} € di risparmio netto)!"
        else:
            verdict_title = "🟢 Mese Positivo"
            verdict_badge = "success"
            verdict_desc = f"Chiusura in attivo con {net_savings:+.2f} € risparmiati ({savings_rate}% delle entrate)."
    elif net_savings == 0:
        verdict_title = "⚖️ Pareggio Perfetto"
        verdict_badge = "warning"
        verdict_desc = "Le entrate del mese hanno coperto esattamente le uscite sostenute."
    else:
        verdict_title = "🔴 Mese in Disavanzo"
        verdict_badge = "danger"
        verdict_desc = f"Le uscite hanno superato le entrate di {abs(net_savings):.2f} €. Il disavanzo è stato assorbito dalla riserva liquida."

    # 7.8. Daily Expenses Breakdown & Peaks Analytics (Giorno per Giorno)
    GIORNI_IT = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"]
    MESI_SHORT_IT = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
    
    daily_breakdown = []
    daily_labels = []
    daily_series_full = []
    daily_series_no_mortgage = []
    daily_is_weekend = []
    daily_is_today = []
    
    peak_day_full = None
    peak_amount_full = 0.0
    peak_label_full = "-"
    
    peak_day_no_mortgage = None
    peak_amount_no_mortgage = 0.0
    peak_label_no_mortgage = "-"
    
    total_mortgage_month = 0.0
    
    # Pre-index transactions by day
    txs_by_day = {d: [] for d in range(1, num_days_in_month + 1)}
    for tx in tx_rows:
        if is_internal_giroconto(tx) or tx['amount'] >= 0:
            continue
        try:
            tx_dt = datetime.strptime(tx['date'][:10], "%Y-%m-%d")
            if tx_dt.year == y and tx_dt.month == m:
                txs_by_day[tx_dt.day].append(tx)
        except Exception:
            pass

    def clean_friendly_tx_title(desc, raw_desc='', sub_cat='', cat=''):
        full_text = f"{desc or ''} {raw_desc or ''}".strip()
        full_upper = full_text.upper()
        
        if "MUTUO" in full_upper:
            return "Mutuo Casa (BCC)"
        if "COMMISSIONI" in full_upper and ("BONIFIC" in full_upper or "BONIFICO" in full_upper):
            return "Commissione Bonifico"
        if "COMMISSIONI" in full_upper and "CBILL" in full_upper:
            return "Commissione CBILL"
        if "CBILL" in full_upper and "ACI" in full_upper:
            return "Bollo Auto (ACI CBILL)"
        if "CBILL" in full_upper:
            return "Bollettino CBILL"
        if "ENEL" in full_upper:
            return "Enel Energia"
        if "ILIAD" in full_upper:
            return "Iliad"
        if "TELEPASS" in full_upper or "AUTOSTRADE" in full_upper:
            return "Telepass"
        if "CONAD" in full_upper:
            return "Conad"
        if "COOP" in full_upper:
            return "Coop"
        if "CARREFOUR" in full_upper:
            return "Carrefour"
        if "ACQUA & SAPONE" in full_upper or "ACQUA E SAPONE" in full_upper:
            return "Acqua & Sapone"
        if "CANONE MENSILE" in full_upper:
            return "Canone Mensile Carta"
            
        if sub_cat and sub_cat not in ['Altro', 'Generale', 'Spese Generali']:
            return sub_cat
            
        clean = (desc or raw_desc or 'Spesa').strip()
        clean = re.sub(r'(?i)PAGAMENTI DIVERSI DA INTERNET BANKING E CSA', '', clean)
        clean = re.sub(r'(?i)PAGAMENTO BOLLETTINO CBILL \d+', 'Bollettino CBILL', clean)
        clean = re.sub(r'(?i)TRAMITE I\.B\. / CSA', '', clean)
        clean = re.sub(r'(?i)DEL \d{2}/\d{2}/\d{4}', '', clean)
        clean = re.sub(r'(?i)Bonifico num\. [\w\-]+', '', clean)
        clean = re.sub(r'(?i)RIF\.? \d+[\/\d]*', '', clean)
        clean = re.sub(r'(?i)DISPOSIZIONE a favore di ([\w\s]+) BCC.*', r'Bonifico \1', clean)
        clean = re.sub(r'\s+', ' ', clean).strip(' -:,/')
        
        if len(clean) > 32:
            return clean[:30].strip() + '...'
        return clean if clean else (cat or 'Spesa')

    for d in range(1, num_days_in_month + 1):
        d_date = datetime(y, m, d)
        day_name_short = GIORNI_IT[d_date.weekday()]
        is_wknd = (d_date.weekday() >= 5) # Sat or Sun
        is_td = (is_current_month and d == now.day)
        
        d_txs = txs_by_day.get(d, [])
        d_total = 0.0
        d_no_mortgage = 0.0
        d_mortgage = 0.0
        d_tx_details = []
        
        for t in d_txs:
            t_amt = abs(t['amount'])
            d_total += t_amt
            
            # Identify Mortgage transactions
            t_cat = (t['category'] or '').strip()
            t_sub = (t['sub_category'] if ('sub_category' in t.keys() if hasattr(t, 'keys') else 'sub_category' in t) and t['sub_category'] else '').strip()
            t_tags = (t['tags'] if ('tags' in t.keys() if hasattr(t, 'keys') else 'tags' in t) and t['tags'] else '').strip().lower()
            raw_d = (t['raw_description'] if ('raw_description' in t.keys() if hasattr(t, 'keys') else 'raw_description' in t) and t['raw_description'] else '')
            t_desc = ((t['description'] or '') + " " + raw_d).lower()
            
            is_mortgage = (
                t_sub.lower() == 'mutuo' or 
                '#mutuo' in t_tags or 
                'mutuo' in t_desc or 
                'addebito mutuo' in t_desc or
                (t_cat in ['Casa & Immobili', 'Casa & Utenze'] and 'mutuo' in t_desc)
            )
            
            if is_mortgage:
                d_mortgage += t_amt
                total_mortgage_month += t_amt
            else:
                d_no_mortgage += t_amt
                
            friendly_name = clean_friendly_tx_title(t['description'], raw_d, t_sub, t_cat)
            meta = CATEGORY_META.get(t_cat, {"icon": "🏷️", "color": "#94a3b8"})
            d_tx_details.append({
                "description": friendly_name,
                "amount": t_amt,
                "category": t_cat,
                "icon": meta["icon"],
                "color": meta["color"],
                "is_mortgage": is_mortgage
            })
            
        # Format label (e.g. "10 Gio (Oggi)" or "1 Mar")
        lbl = f"{d} {day_name_short}"
        if is_td:
            lbl += " (Oggi)"
            
        daily_labels.append(lbl)
        daily_series_full.append(round(d_total, 2))
        daily_series_no_mortgage.append(round(d_no_mortgage, 2))
        daily_is_weekend.append(is_wknd)
        daily_is_today.append(is_td)
        
        if d_total > peak_amount_full:
            peak_amount_full = d_total
            peak_day_full = d
            peak_label_full = f"{d} {day_name_short}"
            
        if d_no_mortgage > peak_amount_no_mortgage:
            peak_amount_no_mortgage = d_no_mortgage
            peak_day_no_mortgage = d
            peak_label_no_mortgage = f"{d} {day_name_short}"
            
        daily_breakdown.append({
            "day": d,
            "date_str": d_date.strftime("%Y-%m-%d"),
            "day_name": day_name_short,
            "label": lbl,
            "is_weekend": is_wknd,
            "is_today": is_td,
            "total_expenses": round(d_total, 2),
            "total_no_mortgage": round(d_no_mortgage, 2),
            "mortgage_amount": round(d_mortgage, 2),
            "has_mortgage": (d_mortgage > 0),
            "tx_count": len(d_tx_details),
            "transactions": d_tx_details
        })

    today_formatted_it = f"{now.day} {MESI_SHORT_IT[now.month-1]} {now.year}"
    has_mortgage_in_month = (total_mortgage_month > 0)

    # 8. SMART HYBRID ENGINE: Auto-Discovery & Anomaly / Churn Detection
    smart_alerts = []
    
    # Check for overdue fixed costs or deadlines ONLY if current month
    if is_current_month:
        for it in fixed_items_due:
            if not it['is_income'] and not it['is_paid']:
                if current_day > (it['due_day'] + 5):
                    smart_alerts.append({
                        "type": "OVERDUE",
                        "id": it['id'],
                        "title": f"Addebito non ancora rilevato: {it['name']}",
                        "message": f"Scadenza prevista il giorno {it['due_day']}. L'addebito di ~{it['expected_amount']:.2f} € non è ancora comparso.",
                        "action_text": "Verifica Movimenti"
                    })

        for dl in planned_deadlines_list:
            if not dl['is_paid'] and current_day > dl['due_day']:
                smart_alerts.append({
                    "type": "DEADLINE_OVERDUE",
                    "id": dl['id'],
                    "title": f"Scadenza del mese non ancora saldata: {dl['name']}",
                    "message": f"Era prevista entro il giorno {dl['due_day']}. Importo: ~{dl['expected_amount']:.2f} €.",
                    "action_text": "Segna Pagato o Verifica"
                })

    conn.close()

    data_dict = {
        "year_month": year_month,
        "month_name": calendar.month_name[m],
        "month_name_it": month_name_it,
        "month_number": m,
        "year_number": y,
        "available_months": available_months,
        "available_months_extended": available_months_extended,
        "prev_year_month": prev_year_month,
        "prev_month_name_it": prev_month_name_it,
        "next_year_month": next_year_month,
        "next_month_name_it": next_month_name_it,
        "prev_month_expenses": prev_month_expenses,
        "mom_diff_expenses": mom_diff_expenses,
        "mom_diff_pct": mom_diff_pct,
        "chart_labels": chart_labels,
        "chart_values": chart_values,
        "chart_colors": chart_colors,
        "is_current_month": is_current_month,
        "current_day": current_day,
        "days_in_month": num_days_in_month,
        "days_remaining": days_remaining,
        "total_liquid_reserve": total_liquid_reserve,
        "expected_month_income": expected_month_income,
        "avg_3m_income": avg_3m_income,
        "salary_expected": round(salary_expected, 2),
        "thirteenth_expected": round(thirteenth_expected, 2),
        "other_income": round(actual_other_income, 2),
        "actual_salary_income": round(actual_salary_income, 2),
        "actual_month_income": actual_month_income,
        "actual_month_expenses": actual_month_expenses,
        "net_savings": net_savings,
        "savings_rate": savings_rate,
        "daily_avg_spend": daily_avg_spend,
        "category_breakdown": category_breakdown,
        "hero_spend_chips": build_hero_spend_chips(category_breakdown, year_month),
        "daily_breakdown": daily_breakdown,
        "daily_labels": daily_labels,
        "daily_series_full": daily_series_full,
        "daily_series_no_mortgage": daily_series_no_mortgage,
        "daily_is_weekend": daily_is_weekend,
        "daily_is_today": daily_is_today,
        "peak_day_full": peak_day_full,
        "peak_amount_full": peak_amount_full,
        "peak_label_full": peak_label_full,
        "peak_day_no_mortgage": peak_day_no_mortgage,
        "peak_amount_no_mortgage": peak_amount_no_mortgage,
        "peak_label_no_mortgage": peak_label_no_mortgage,
        "total_mortgage_month": total_mortgage_month,
        "has_mortgage_in_month": has_mortgage_in_month,
        "today_formatted_it": today_formatted_it,
        "verdict_title": verdict_title,
        "verdict_badge": verdict_badge,
        "verdict_desc": verdict_desc,
        "variable_expenses": variable_expenses,
        "variable_transactions": variable_tx_list,
        "total_investments_month": total_investments_month,
        "investment_transactions": investment_tx_list,
        "fixed_items": fixed_items_due,
        "fixed_items_skipped": fixed_items_skipped,
        "fixed_board": _build_fixed_board(fixed_items_due, fixed_items_skipped, mortgage_rule),
        "mortgage_rule": mortgage_rule,
        "life_bucket_meta": [dict(x) for x in LIFE_BUCKET_META],
        "planned_deadlines": planned_deadlines_list,
        "deadlines_catalog": DEADLINES_CATALOG,
        "total_deadlines_expected": total_deadlines_expected,
        "total_deadlines_paid": total_deadlines_paid,
        "total_deadlines_pending": total_deadlines_pending,
        "total_fixed_expenses_expected": total_fixed_expenses_expected,
        "total_fixed_expenses_paid": total_fixed_expenses_paid,
        "total_fixed_expenses_pending": total_fixed_expenses_pending,
        "monthly_net_margin": monthly_net_margin,
        "cash_left_this_month": cash_left_this_month,
        "monthly_safe_to_spend": monthly_safe_to_spend,
        "monthly_budget_overrun": monthly_budget_overrun,
        "total_all_deadlines": total_all_deadlines,
        "daily_safe_budget": daily_safe_budget,
        "burn_rate_daily": burn_rate_daily,
        "smart_alerts": smart_alerts,
        "spend_recap": build_spend_recap(
            expected_month_income,
            fixed_items_due,
            fixed_items_skipped,
            variable_tx_list,
            total_investments_month,
            total_all_deadlines,
        ),
    }

    # Holistic Personal Finance Health Index: FiscMoney Score (0 - 1000)
    data_dict["fiscmoney_score"] = calculate_fiscmoney_score(data_dict, workspace_id, profile_id)

    return data_dict


def calculate_fiscmoney_score(cashflow_data, workspace_id, profile_id=None):
    """
    Calcola il 'FiscMoney Score' (0 - 1000): indice personalizzato di salute finanziaria
    e 3 azioni concrete ('Come arrivare a 800?') per stimolare il ritorno continuo nell'app.

    5 Pilastri (max 200 pt ciascuno):
    1. Risparmio (Tasso di risparmio, margine safe-to-spend, rispetto del budget)
    2. Abbonamenti (Incidenza abbonamenti streaming/tech/ricorrenti su stipendio)
    3. Liquidità (Runway / mesi di cuscinetto di emergenza su spese fisse)
    4. Spese ricorrenti (Rapporto costi fissi / entrate, benchmark 50/30/20)
    5. Situazione fiscale (730, spese detraibili tracciate, deduzioni previdenza)
    """
    conn = get_db_connection()
    try:
        expected_income = float(cashflow_data.get('expected_month_income', 3000.0) or 3000.0)
        actual_income = float(cashflow_data.get('actual_month_income', 0.0) or 0.0)
        income_base = max(expected_income, actual_income, 1200.0)

        safe_to_spend = float(cashflow_data.get('monthly_safe_to_spend', 0.0) or 0.0)
        budget_overrun = float(cashflow_data.get('monthly_budget_overrun', 0.0) or 0.0)
        savings_rate = float(cashflow_data.get('savings_rate', 0.0) or 0.0)
        days_remaining = int(cashflow_data.get('days_remaining', 1) or 1)

        # ----------------------------------------------------
        # PILLAR 1: RISPARMIO (Max 200 pts)
        # ----------------------------------------------------
        if budget_overrun > 0:
            overrun_ratio = budget_overrun / income_base
            p1_score = max(45, int(90 - (overrun_ratio * 120)))
            p1_status = "in sofferenza" if p1_score < 80 else "migliorabile"
            p1_icon = "🔴" if p1_score < 80 else "🟡"
            p1_badge_class = "danger" if p1_score < 80 else "warning"
            p1_note = f"Disavanzo di {budget_overrun:,.2f} € nel mese"
        else:
            margin_ratio = safe_to_spend / income_base
            if margin_ratio >= 0.22 or savings_rate >= 22:
                p1_score = min(200, int(172 + (margin_ratio * 90)))
                p1_status = "ottimo"
                p1_icon = "🟢"
                p1_badge_class = "success"
            elif margin_ratio >= 0.10 or savings_rate >= 12:
                p1_score = int(135 + ((margin_ratio - 0.10) / 0.12 * 35))
                p1_status = "buono"
                p1_icon = "🟢"
                p1_badge_class = "success"
            elif margin_ratio >= 0.03 or savings_rate >= 3:
                p1_score = int(95 + ((margin_ratio - 0.03) / 0.07 * 35))
                p1_status = "migliorabile"
                p1_icon = "🟡"
                p1_badge_class = "warning"
            else:
                p1_score = int(75 + (margin_ratio / 0.03 * 18))
                p1_status = "migliorabile"
                p1_icon = "🟡"
                p1_badge_class = "warning"
            p1_note = f"Margine disponibile di {safe_to_spend:,.2f} €"

        # ----------------------------------------------------
        # PILLAR 2: ABBONAMENTI (Max 200 pts)
        # ----------------------------------------------------
        sub_keywords = [
            'netflix', 'spotify', 'prime', 'disney', 'iliad', 'tim', 'vodafone',
            'wind', 'dazn', 'apple', 'google', 'chatgpt', 'openai', 'claude',
            'palestra', 'canone', 'icloud', 'abbonament', 'software', 'sky',
            'nowtv', 'playstation', 'xbox', 'youtube', 'audible', 'telepass'
        ]

        sub_fixed_total = 0.0
        sub_count = 0
        sub_names = []
        for fc in cashflow_data.get('fixed_items', []):
            if fc.get('is_income'):
                continue
            nm = (fc.get('name', '') or '').lower()
            cat = (fc.get('category', '') or '').lower()
            amt = float(fc.get('expected_amount', 0.0) or 0.0)
            if any(k in nm for k in sub_keywords) or 'digitale' in cat or 'tech' in cat or 'tel' in cat:
                sub_fixed_total += amt
                sub_count += 1
                sub_names.append(fc.get('name'))

        sub_tx_total = 0.0
        for vt in cashflow_data.get('variable_transactions', []):
            desc = (vt.get('description', '') or '').lower()
            cat = (vt.get('category', '') or '').lower()
            tags = (vt.get('tags', '') or '').lower()
            amt = float(vt.get('amount', 0.0) or 0.0)
            if (any(k in desc for k in sub_keywords) or
                'digitale' in cat or 'tech' in cat or
                '#streaming' in tags or '#software_ai' in tags or '#telefonia' in tags):
                sub_tx_total += amt
                clean_name = vt.get('description', '')[:14]
                if not any(clean_name.lower() in s.lower() for s in sub_names):
                    sub_count += 1
                    sub_names.append(clean_name)

        total_sub_monthly = sub_fixed_total + sub_tx_total
        sub_ratio = total_sub_monthly / income_base

        if total_sub_monthly <= 40 or sub_ratio <= 0.015:
            p2_score = min(200, int(185 + (max(0, 40 - total_sub_monthly) / 40 * 15)))
            p2_status = "ottimo"
            p2_icon = "🟢"
            p2_badge_class = "success"
        elif total_sub_monthly <= 80 or sub_ratio <= 0.035:
            p2_score = int(145 + ((80 - total_sub_monthly) / 40 * 35))
            p2_status = "buono"
            p2_icon = "🟢"
            p2_badge_class = "success"
        elif total_sub_monthly <= 150 or sub_ratio <= 0.065:
            p2_score = int(105 + ((150 - total_sub_monthly) / 70 * 35))
            p2_status = "migliorabile"
            p2_icon = "🟡"
            p2_badge_class = "warning"
        else:
            p2_score = max(50, int(100 - ((total_sub_monthly - 150) / 100 * 45)))
            p2_status = "elevati"
            p2_icon = "🔴"
            p2_badge_class = "danger"
        p2_note = f"{total_sub_monthly:,.2f} €/mese ({sub_count} servizi attivi)"

        # ----------------------------------------------------
        # PILLAR 3: LIQUIDITÀ (Max 200 pts)
        # ----------------------------------------------------
        total_liquid = float(cashflow_data.get('total_liquid_reserve', 0.0) or 0.0)
        fixed_expected = float(cashflow_data.get('total_fixed_expenses_expected', 1000.0) or 1000.0)
        monthly_burn_baseline = max(fixed_expected, 750.0)
        runway_months = round(total_liquid / monthly_burn_baseline, 1)

        if runway_months >= 6.0:
            p3_score = min(200, int(180 + min(20, (runway_months - 6.0) * 3)))
            p3_status = "ottima"
            p3_icon = "🟢"
            p3_badge_class = "success"
            p3_note = f"Cuscinetto di {runway_months} mesi ({total_liquid:,.2f} €)"
        elif runway_months >= 3.0:
            p3_score = int(145 + ((runway_months - 3.0) / 3.0 * 33))
            p3_status = "buona"
            p3_icon = "🟢"
            p3_badge_class = "success"
            p3_note = f"Cuscinetto di {runway_months} mesi ({total_liquid:,.2f} €)"
        elif runway_months >= 1.5:
            p3_score = int(100 + ((runway_months - 1.5) / 1.5 * 40))
            p3_status = "migliorabile"
            p3_icon = "🟡"
            p3_badge_class = "warning"
            p3_note = f"Cuscinetto di {runway_months} mesi ({total_liquid:,.2f} €)"
        else:
            p3_score = max(40, int(50 + (runway_months / 1.5 * 45)))
            p3_status = "vulnerabile"
            p3_icon = "🔴"
            p3_badge_class = "danger"
            p3_note = f"Cuscinetto di soli {runway_months} mesi ({total_liquid:,.2f} €)"

        # ----------------------------------------------------
        # PILLAR 4: SPESE RICORRENTI (Max 200 pts)
        # ----------------------------------------------------
        fixed_ratio = (fixed_expected / income_base) * 100
        if fixed_ratio <= 35:
            p4_score = 200
            p4_status = "ottime"
            p4_icon = "🟢"
            p4_badge_class = "success"
            p4_note = f"Solo il {fixed_ratio:.1f}% delle entrate"
        elif fixed_ratio <= 45:
            p4_score = int(160 + ((45 - fixed_ratio) / 10 * 35))
            p4_status = "buone"
            p4_icon = "🟢"
            p4_badge_class = "success"
            p4_note = f"Costi fissi al {fixed_ratio:.1f}% delle entrate"
        elif fixed_ratio <= 55:
            p4_score = int(120 + ((55 - fixed_ratio) / 10 * 35))
            p4_status = "migliorabile"
            p4_icon = "🟡"
            p4_badge_class = "warning"
            p4_note = f"Costi fissi al {fixed_ratio:.1f}% delle entrate"
        elif fixed_ratio <= 68:
            p4_score = int(80 + ((68 - fixed_ratio) / 13 * 35))
            p4_status = "elevate"
            p4_icon = "🔴"
            p4_badge_class = "danger"
            p4_note = f"Costi fissi al {fixed_ratio:.1f}% delle entrate"
        else:
            p4_score = max(40, int(75 - ((fixed_ratio - 68) * 1.5)))
            p4_status = "elevate"
            p4_icon = "🔴"
            p4_badge_class = "danger"
            p4_note = f"Costi fissi al {fixed_ratio:.1f}% delle entrate"

        # ----------------------------------------------------
        # PILLAR 5: SITUAZIONE FISCALE (Max 200 pts)
        # ----------------------------------------------------
        tax_count = conn.execute("SELECT count(*) FROM tax_declarations_730 WHERE workspace_id = ?", (workspace_id,)).fetchone()[0]
        detr_count = conn.execute("SELECT count(*) FROM transactions WHERE workspace_id = ? AND tags LIKE '%#detraibile_730%'", (workspace_id,)).fetchone()[0]

        if tax_count > 0 and detr_count >= 5:
            p5_score = 195
            p5_status = "ottima"
            p5_icon = "🟢"
            p5_badge_class = "success"
            p5_note = f"Modello 730 presente e {detr_count} spese detraibili"
        elif tax_count > 0 or detr_count >= 3:
            p5_score = 160
            p5_status = "buona"
            p5_icon = "🟢"
            p5_badge_class = "success"
            p5_note = f"730 registrato o {detr_count} spese detraibili collegate"
        elif detr_count > 0:
            p5_score = 120
            p5_status = "migliorabile"
            p5_icon = "🟡"
            p5_badge_class = "warning"
            p5_note = f"{detr_count} spese detraibili tracciate"
        else:
            p5_score = 80
            p5_status = "da attivare"
            p5_icon = "🟡"
            p5_badge_class = "warning"
            p5_note = "Nessun 730 caricato o spese detraibili taggate"

    finally:
        conn.close()

    # Total Score
    total_score = p1_score + p2_score + p3_score + p4_score + p5_score
    total_score = max(100, min(1000, total_score))

    # Next Target Milestone: e.g. 742 -> 800, 815 -> 850, 620 -> 700, etc.
    if total_score < 600:
        next_target = 650 if total_score < 550 else 700
    elif total_score < 750:
        next_target = 800
    elif total_score < 800:
        next_target = 800
    elif total_score < 850:
        next_target = 850
    elif total_score < 900:
        next_target = 900
    elif total_score < 950:
        next_target = 950
    else:
        next_target = 1000

    points_to_target = max(0, next_target - total_score)

    # SVG Progress Ring Dashoffset Calculation (r=50 -> circumference = 314.16)
    ring_circumference = 314.16
    ring_dashoffset = round(ring_circumference * (1.0 - (total_score / 1000.0)), 1)

    # Visual Theme based on Score Tier
    if total_score >= 820:
        overall_status = "Eccellente"
        tier_color = "#10b981"
        tier_gradient = "linear-gradient(135deg, #10b981, #06b6d4)"
        tier_bg = "rgba(16, 185, 129, 0.15)"
        tier_border = "rgba(16, 185, 129, 0.4)"
        tier_icon = "🚀"
    elif total_score >= 700:
        overall_status = "Buono"
        tier_color = "#38bdf8"
        tier_gradient = "linear-gradient(135deg, #38bdf8, #6366f1)"
        tier_bg = "rgba(56, 189, 248, 0.15)"
        tier_border = "rgba(56, 189, 248, 0.4)"
        tier_icon = "🛡️"
    elif total_score >= 550:
        overall_status = "Migliorabile"
        tier_color = "#f59e0b"
        tier_gradient = "linear-gradient(135deg, #f59e0b, #f97316)"
        tier_bg = "rgba(245, 158, 11, 0.15)"
        tier_border = "rgba(245, 158, 11, 0.4)"
        tier_icon = "⚡"
    else:
        overall_status = "Sotto Pressione"
        tier_color = "#ef4444"
        tier_gradient = "linear-gradient(135deg, #ef4444, #f43f5e)"
        tier_bg = "rgba(239, 68, 68, 0.15)"
        tier_border = "rgba(239, 68, 68, 0.4)"
        tier_icon = "⚠️"

    # Determine 3 Concrete High-Impact Actions
    actions_pool = []

    # Risparmio action
    if p1_score < 190:
        gap = 200 - p1_score
        pts = min(45, max(20, int(gap * 0.45)))
        if budget_overrun > 0:
            actions_pool.append({
                "pillar": "Risparmio",
                "icon": "🎯",
                "title": "Frena le spese variabili nei prossimi giorni",
                "description": f"Sei a -{budget_overrun:,.2f} € dal budget mensile. Limita le uscite discrezionali a max 15€/giorno nei restanti {days_remaining} giorni per rientrare nel pareggio.",
                "points": f"+{pts} pt",
                "points_num": pts,
                "gap": gap,
                "action_url": "/cashflow",
                "action_label": "Verifica Velocità Spesa"
            })
        else:
            actions_pool.append({
                "pillar": "Risparmio",
                "icon": "💰",
                "title": "Automatizza un 'Pay Yourself First'",
                "description": "Imposta un bonifico ricorrente di 100-150€ verso un conto risparmio/deposito il giorno dello stipendio per proteggere il tuo margine mensile prima di spenderlo.",
                "points": f"+{pts} pt",
                "points_num": pts,
                "gap": gap,
                "action_url": "/cashflow",
                "action_label": "Controlla Risparmio"
            })

    # Abbonamenti action
    if p2_score < 190:
        gap = 200 - p2_score
        pts = min(35, max(15, int(gap * 0.4)))
        actions_pool.append({
            "pillar": "Abbonamenti",
            "icon": "✂️",
            "title": "Revisiona gli abbonamenti digitali & streaming",
            "description": f"Rilevati ~{total_sub_monthly:,.2f} €/mese tra servizi streaming, telco e tool ({sub_count} attivi). Sospendere anche 1 solo servizio poco usato fa recuperare fino a 150€/anno.",
            "points": f"+{pts} pt",
            "points_num": pts,
            "gap": gap,
            "action_url": "/transactions?search=streaming",
            "action_label": "Revisiona Abbonamenti"
        })

    # Liquidità action
    if p3_score < 190:
        gap = 200 - p3_score
        pts = min(40, max(20, int(gap * 0.45)))
        target_buffer = monthly_burn_baseline * 3
        actions_pool.append({
            "pillar": "Liquidità",
            "icon": "🛡️",
            "title": "Rafforza il cuscinetto di emergenza",
            "description": f"Porta la riserva liquida a quota {target_buffer:,.0f} € (pari a 3 mesi di spese fisse protette) su un conto remunerato o libero per azzerare i rischi di imprevisti.",
            "points": f"+{pts} pt",
            "points_num": pts,
            "gap": gap,
            "action_url": "/accounts",
            "action_label": "Vedi Conti & Saldi"
        })

    # Spese Ricorrenti action
    if p4_score < 190:
        gap = 200 - p4_score
        pts = min(35, max(15, int(gap * 0.4)))
        actions_pool.append({
            "pillar": "Spese Ricorrenti",
            "icon": "📌",
            "title": "Ottimizza i costi fissi (utenze & polizze)",
            "description": f"I costi fissi assorbono il {fixed_ratio:.1f}% delle entrate. Rinegoziare la tariffa luce/gas o la polizza auto può liberare fino a 40-60€ al mese di budget libero.",
            "points": f"+{pts} pt",
            "points_num": pts,
            "gap": gap,
            "action_url": "/fixed-costs",
            "action_label": "Gestisci Spese Fisse"
        })

    # Situazione Fiscale action
    if p5_score < 190:
        gap = 200 - p5_score
        pts = min(40, max(20, int(gap * 0.45)))
        if tax_count == 0:
            actions_pool.append({
                "pillar": "Situazione Fiscale",
                "icon": "🏛️",
                "title": "Carica il tuo Modello 730 in FiscMoney",
                "description": "Importa il PDF del tuo 730 per sbloccare la verifica delle detrazioni fiscali (farmacia, mutuo prima casa, spese mediche) e massimizzare il rimborso IRPEF.",
                "points": f"+{pts} pt",
                "points_num": pts,
                "gap": gap,
                "action_url": "/tax-730",
                "action_label": "Carica Modello 730"
            })
        else:
            actions_pool.append({
                "pillar": "Situazione Fiscale",
                "icon": "🏷️",
                "title": "Etichetta le spese sanitarie #detraibile_730",
                "description": "Assegna il tag #detraibile_730 agli scontrini della farmacia e parcelle sanitarie per recuperare il 19% nella prossima dichiarazione dei redditi.",
                "points": f"+{pts} pt",
                "points_num": pts,
                "gap": gap,
                "action_url": "/transactions?search=farmacia",
                "action_label": "Mappa Spese 730"
            })

    # Fallback pro-actions if pool has fewer than 3 items (user is doing great in most pillars)
    if len(actions_pool) < 3:
        actions_pool.append({
            "pillar": "Previdenza & Futuro",
            "icon": "📈",
            "title": "Sfrutta la deduzione del Fondo Pensione",
            "description": "Versare fino a 5.164,57 € annui nel Fondo Pensione integrativo ti restituisce un risparmio IRPEF immediato fino al 43% in busta paga.",
            "points": "+25 pt",
            "points_num": 25,
            "gap": 40,
            "action_url": "/tax-730",
            "action_label": "Scopri Deduzioni 730"
        })
    if len(actions_pool) < 3:
        actions_pool.append({
            "pillar": "Automazione Smartphone",
            "icon": "📱",
            "title": "Attiva Notifiche Automatiche con MacroDroid",
            "description": "Collega la tua banca con le notifiche push automatiche per registrare le spese all'istante senza inserimento manuale.",
            "points": "+20 pt",
            "points_num": 20,
            "gap": 35,
            "action_url": "/settings/integrations",
            "action_label": "Configura MacroDroid"
        })

    # Sort actions by largest gap to target, then by point boost
    actions_pool.sort(key=lambda x: (x.get('gap', 0), x.get('points_num', 0)), reverse=True)
    top_3_actions = actions_pool[:3]

    return {
        "total_score": total_score,
        "max_score": 1000,
        "overall_status": overall_status,
        "tier_color": tier_color,
        "tier_gradient": tier_gradient,
        "tier_bg": tier_bg,
        "tier_border": tier_border,
        "tier_icon": tier_icon,
        "ring_circumference": ring_circumference,
        "ring_dashoffset": ring_dashoffset,
        "next_target": next_target,
        "points_to_target": points_to_target,
        "pillars": {
            "risparmio": {
                "name": "Risparmio",
                "score": p1_score,
                "max": 200,
                "status": p1_status,
                "icon": p1_icon,
                "badge_class": p1_badge_class,
                "note": p1_note
            },
            "abbonamenti": {
                "name": "Abbonamenti",
                "score": p2_score,
                "max": 200,
                "status": p2_status,
                "icon": p2_icon,
                "badge_class": p2_badge_class,
                "note": p2_note
            },
            "liquidita": {
                "name": "Liquidità",
                "score": p3_score,
                "max": 200,
                "status": p3_status,
                "icon": p3_icon,
                "badge_class": p3_badge_class,
                "note": p3_note
            },
            "spese_ricorrenti": {
                "name": "Spese ricorrenti",
                "score": p4_score,
                "max": 200,
                "status": p4_status,
                "icon": p4_icon,
                "badge_class": p4_badge_class,
                "note": p4_note
            },
            "fiscale": {
                "name": "Situazione fiscale",
                "score": p5_score,
                "max": 200,
                "status": p5_status,
                "icon": p5_icon,
                "badge_class": p5_badge_class,
                "note": p5_note
            }
        },
        "actions": top_3_actions
    }



def get_multi_month_trend_data(workspace_id, profile_id=None, months_count=12):
    """
    Computes historical monthly trend (Income, Expenses, Net Savings, Savings Rate, Target Savings)
    for the last `months_count` calendar months based on registered transactions in the workspace.
    """
    from database import get_db_connection
    conn = get_db_connection()
    
    # 1. Determine months window (anchor to current month, or latest month with registered data)
    now = datetime.now()
    cur_ym = now.strftime("%Y-%m")
    
    has_curr = conn.execute("SELECT 1 FROM transactions WHERE workspace_id = ? AND substr(date, 1, 7) >= ? LIMIT 1", (workspace_id, cur_ym)).fetchone()
    
    anchor_y, anchor_m = now.year, now.month
    if not has_curr:
        max_tx = conn.execute("SELECT MAX(date) FROM transactions WHERE workspace_id = ?", (workspace_id,)).fetchone()
        max_ps = conn.execute("SELECT MAX(year), MAX(month) FROM paystubs WHERE workspace_id = ?", (workspace_id,)).fetchone()
        
        if max_tx and max_tx[0]:
            try:
                parts = max_tx[0].split('-')
                anchor_y, anchor_m = int(parts[0]), int(parts[1])
            except Exception:
                pass
        elif max_ps and max_ps[0] and max_ps[1]:
            try:
                anchor_y, anchor_m = int(max_ps[0]), int(max_ps[1])
            except Exception:
                pass

    cur_y = anchor_y
    cur_m = anchor_m
    
    # Generate list of month keys: YYYY-MM in chronological order
    months_keys = []
    for i in range(months_count - 1, -1, -1):
        target_m = cur_m - i
        target_y = cur_y
        while target_m <= 0:
            target_m += 12
            target_y -= 1
        months_keys.append(f"{target_y:04d}-{target_m:02d}")
        
    MONTH_NAMES_IT_SHORT = {
        1: "Gen", 2: "Feb", 3: "Mar", 4: "Apr", 5: "Mag", 6: "Giu",
        7: "Lug", 8: "Ago", 9: "Set", 10: "Ott", 11: "Nov", 12: "Dic"
    }

    # Query all transactions within this workspace and profile filter
    query = '''
        SELECT amount, date, category, sub_category, tags, is_transfer
        FROM transactions
        WHERE workspace_id = ?
    '''
    params = [workspace_id]
    if profile_id and str(profile_id).lower() != 'all':
        try:
            p_val = int(profile_id)
            query += " AND profile_id = ?"
            params.append(p_val)
        except (ValueError, TypeError):
            pass
        
    tx_rows = conn.execute(query, params).fetchall()
    
    # Also check if there are paystubs to complement income if no bank transactions exist
    paystub_query = "SELECT month, year, net_amount FROM paystubs WHERE workspace_id = ?"
    paystub_params = [workspace_id]
    if profile_id and str(profile_id).lower() != 'all':
        try:
            p_val = int(profile_id)
            paystub_query += " AND profile_id = ?"
            paystub_params.append(p_val)
        except (ValueError, TypeError):
            pass
    paystub_rows = conn.execute(paystub_query, paystub_params).fetchall()
    conn.close()

    # Aggregate by month
    monthly_data = {ym: {"income": 0.0, "expenses": 0.0, "tx_count": 0} for ym in months_keys}
    
    for tx in tx_rows:
        d_str = tx['date'] or ''
        amt = tx['amount'] or 0.0
        cat = tx['category'] or ''
        tags = tx['tags'] or ''
        
        # Parse month key YYYY-MM
        ym = None
        if len(d_str) >= 7 and d_str[4] == '-': # YYYY-MM-DD
            ym = d_str[:7]
        elif len(d_str) >= 10 and d_str[2] == '/': # DD/MM/YYYY
            parts = d_str.split('/')
            if len(parts) == 3 and len(parts[2]) == 4:
                ym = f"{parts[2]}-{parts[1].zfill(2)}"
                
        if ym and ym in monthly_data:
            if is_internal_giroconto(tx):
                continue
                
            if amt > 0:
                monthly_data[ym]["income"] += amt
            else:
                monthly_data[ym]["expenses"] += abs(amt)
            monthly_data[ym]["tx_count"] += 1

    # Optional Paystub income injection for months with 0 bank income if paystub exists
    paystub_income_by_month = {}
    for ps in paystub_rows:
        ps_m = ps['month']
        ps_y = ps['year']
        if ps_m and ps_y:
            ps_ym = f"{int(ps_y):04d}-{int(ps_m):02d}"
            p_net = ps['net_amount'] or 0.0
            paystub_income_by_month[ps_ym] = paystub_income_by_month.get(ps_ym, 0.0) + p_net

    # Build final trend items
    chart_labels = []
    income_series = []
    expense_series = []
    savings_series = []
    target_series = []
    savings_rate_series = []
    months_list = []
    
    total_period_income = 0.0
    total_period_expenses = 0.0
    total_period_savings = 0.0
    best_month = None
    max_savings = -float('inf')

    cur_ym_str = f"{anchor_y:04d}-{anchor_m:02d}"
    for ym in months_keys:
        y_int, m_int = int(ym.split('-')[0]), int(ym.split('-')[1])
        y_short = str(y_int)[2:]
        is_current = (ym == cur_ym_str)
        if is_current:
            label = f"📍 {MONTH_NAMES_IT_SHORT.get(m_int, '')} {y_short} (In Corso)"
        else:
            label = f"{MONTH_NAMES_IT_SHORT.get(m_int, '')} {y_short} (FY{y_short})"
        
        raw_inc = monthly_data[ym]["income"]
        # If no bank income recorded but paystub exists, use paystub net salary
        if raw_inc == 0.0 and ym in paystub_income_by_month:
            raw_inc = paystub_income_by_month[ym]
            
        raw_exp = monthly_data[ym]["expenses"]
        net_sav = raw_inc - raw_exp
        sav_rate = round((net_sav / raw_inc * 100), 1) if raw_inc > 0 else 0.0
        target_sav = round(raw_inc * 0.20, 2) if raw_inc > 0 else 300.00 # Default target: 20% of income or min 300€
        is_target_met = (net_sav >= target_sav) if raw_inc > 0 else False
        
        item = {
            "year_month": ym,
            "label": label,
            "month_name_it": f"{MONTH_NAMES_IT_SHORT.get(m_int, '')} {y_int}",
            "income": round(raw_inc, 2),
            "expenses": round(raw_exp, 2),
            "net_savings": round(net_sav, 2),
            "savings_rate": sav_rate,
            "target_savings": target_sav,
            "is_target_met": is_target_met,
            "is_current_month": is_current,
            "tx_count": monthly_data[ym]["tx_count"]
        }
        
        months_list.append(item)
        chart_labels.append(label)
        income_series.append(round(raw_inc, 2))
        expense_series.append(round(raw_exp, 2))
        savings_series.append(round(net_sav, 2))
        target_series.append(round(target_sav, 2))
        savings_rate_series.append(sav_rate)
        
        total_period_income += raw_inc
        total_period_expenses += raw_exp
        total_period_savings += net_sav
        
        if net_sav > max_savings and (raw_inc > 0 or raw_exp > 0):
            max_savings = net_sav
            best_month = item

    avg_savings_rate = round((total_period_savings / total_period_income * 100), 1) if total_period_income > 0 else 0.0

    return {
        "chart_labels": chart_labels,
        "income_series": income_series,
        "expense_series": expense_series,
        "savings_series": savings_series,
        "target_series": target_series,
        "savings_rate_series": savings_rate_series,
        "months_list": months_list,
        "total_period_income": round(total_period_income, 2),
        "total_period_expenses": round(total_period_expenses, 2),
        "total_period_savings": round(total_period_savings, 2),
        "avg_savings_rate": avg_savings_rate,
        "best_month": best_month,
        "months_count": months_count
    }

def format_eur_advisor(val):
    if val is None:
        return "0,00"
    return f"{float(val):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

def get_macro_advisor_insights(workspace_id, profile_id=None):
    """
    Computes comprehensive executive Macro Advisor insights:
    1. Financial Runway & Emergency Fund (Autonomia Finanziaria in mesi e giorni)
    2. Historical Savings Rate & Net Capital Accumulated
    3. Average Monthly Cashflow & Free Net Margin
    4. Main Expense Driver (Mutuo / Casa / Spese Fisse)
    5. Discretionary / Extra-Housing Spends (Aree di Ottimizzazione)
    """
    from database import get_db_connection
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Calculate Current Total Balance from Accounts
    acc_query = "SELECT SUM(balance) FROM accounts WHERE workspace_id = ?"
    acc_params = [workspace_id]
    if profile_id and str(profile_id).lower() != 'all':
        try:
            acc_query += " AND profile_id = ?"
            acc_params.append(int(profile_id))
        except (ValueError, TypeError):
            pass
    bal_row = cursor.execute(acc_query, acc_params).fetchone()
    current_balance = float(bal_row[0]) if bal_row and bal_row[0] is not None else 0.0

    # 2. Query Historical Transactions (Excluding internal giroconti / transfers)
    tx_query = """
        SELECT date, amount, category, sub_category, tags, description
        FROM transactions
        WHERE workspace_id = ?
    """
    tx_params = [workspace_id]
    if profile_id and str(profile_id).lower() != 'all':
        try:
            tx_query += " AND profile_id = ?"
            tx_params.append(int(profile_id))
        except (ValueError, TypeError):
            pass
            
    tx_rows = cursor.execute(tx_query, tx_params).fetchall()
    conn.close()

    if not tx_rows:
        return []

    # Group by month and category
    months_dict = {}
    category_totals = {}
    total_income = 0.0
    total_expense = 0.0

    for tx in tx_rows:
        d_str = tx['date'] or ''
        amt = float(tx['amount'] or 0.0)
        cat = tx['category'] or 'Altro'
        subcat = tx['sub_category'] or ''
        tags = (tx['tags'] or '').lower()

        # Exclude Giroconto from pure expense/income consumption
        if '#giroconto' in tags or 'giroconto' in subcat.lower() or 'giroconto' in cat.lower():
            continue

        ym = d_str[:7] if len(d_str) >= 7 and d_str[4] == '-' else None
        if ym:
            if ym not in months_dict:
                months_dict[ym] = {"income": 0.0, "expense": 0.0}
            if amt > 0:
                months_dict[ym]["income"] += amt
                total_income += amt
            elif amt < 0:
                abs_amt = abs(amt)
                months_dict[ym]["expense"] += abs_amt
                total_expense += abs_amt
                category_totals[cat] = category_totals.get(cat, 0.0) + abs_amt

    months_count = len(months_dict) if len(months_dict) > 0 else 1
    avg_monthly_income = total_income / months_count if months_count > 0 else 0.0
    avg_monthly_expense = total_expense / months_count if months_count > 0 else 0.0
    avg_monthly_net = avg_monthly_income - avg_monthly_expense
    net_savings_total = total_income - total_expense
    savings_rate = (net_savings_total / total_income * 100) if total_income > 0 else 0.0

    runway_months = round(current_balance / avg_monthly_expense, 1) if avg_monthly_expense > 0 else 0.0
    runway_days = int(runway_months * 30.5)

    insights = []

    # 1. Autonomia Finanziaria & Fondo Emergenza
    runway_badge = "success" if runway_months >= 6 else ("info" if runway_months >= 3 else "warning")
    insights.append({
        "type": runway_badge,
        "icon": "🛡️",
        "title": "Autonomia Finanziaria & Fondo Emergenza",
        "text": f"Con il tuo Saldo Attuale di <strong>€ {format_eur_advisor(current_balance)}</strong> ed uscite medie mensili di <strong>€ {format_eur_advisor(avg_monthly_expense)}/mese</strong>, la tua riserva garantisce un'autonomia finanziaria di <strong>{runway_months} mesi</strong> (circa {runway_days} giorni) per coprire ogni spesa a uscite invariate."
    })

    # 2. Tasso di Risparmio Globale
    if savings_rate >= 20:
        insights.append({
            "type": "success",
            "icon": "📈",
            "title": "Eccellente Tasso di Risparmio",
            "text": f"Nel periodo analizzato ({months_count} mesi), hai risparmiato il <strong>{savings_rate:.1f}%</strong> delle entrate complessive, accumulando una giacenza netta di <strong>+€ {format_eur_advisor(net_savings_total)}</strong>."
        })
    elif savings_rate > 0:
        insights.append({
            "type": "info",
            "icon": "📈",
            "title": "Saldo Storico Positivo",
            "text": f"Nel periodo analizzato ({months_count} mesi), il tuo tasso di risparmio globale è del <strong>{savings_rate:.1f}%</strong>, con un risparmio accumulato di <strong>+€ {format_eur_advisor(net_savings_total)}</strong>."
        })
    else:
        insights.append({
            "type": "warning",
            "icon": "⚠️",
            "title": "Attenzione al Deficit Cumulato",
            "text": f"Nel periodo analizzato ({months_count} mesi), le uscite complessive (€ {format_eur_advisor(total_expense)}) hanno superato le entrate. Il saldo netto storico registra un disavanzo di <strong>€ {format_eur_advisor(net_savings_total)}</strong>."
        })

    # 3. Principale Voce di Spesa
    sorted_cats = sorted(category_totals.items(), key=lambda x: x[1], reverse=True)
    if sorted_cats:
        top_cat_name, top_cat_tot = sorted_cats[0]
        top_cat_pct = round((top_cat_tot / total_expense * 100), 1) if total_expense > 0 else 0.0
        insights.append({
            "type": "purple",
            "icon": "🛍️",
            "title": f"Principale Voce di Spesa: {top_cat_name}",
            "text": f"La macro-categoria <strong>{top_cat_name}</strong> costituisce il <strong>{top_cat_pct}%</strong> delle tue uscite totali storiche (€ {format_eur_advisor(top_cat_tot)})."
        })

    # 4. Flusso di Cassa Medio Mensile
    flow_type = "success" if avg_monthly_net >= 0 else "warning"
    if avg_monthly_net >= 0:
        flow_text = f"In media registri <strong>€ {format_eur_advisor(avg_monthly_income)}/mese</strong> di entrate a fronte di <strong>€ {format_eur_advisor(avg_monthly_expense)}/mese</strong> di uscite. Il margine libero medio è di <strong>+€ {format_eur_advisor(avg_monthly_net)} / mese</strong>."
    else:
        flow_text = f"In media registri <strong>€ {format_eur_advisor(avg_monthly_income)}/mese</strong> di entrate a fronte di <strong>€ {format_eur_advisor(avg_monthly_expense)}/mese</strong> di uscite (disavanzo medio di <strong>-€ {format_eur_advisor(abs(avg_monthly_net))} / mese</strong>)."

    insights.append({
        "type": flow_type,
        "icon": "⚖️",
        "title": "Flusso di Cassa Medio Mensile",
        "text": flow_text
    })

    # 5. Macro Analisi Spese Extra-Casa / Extra-Mutuo (Aree da Arginare)
    non_housing_cats = [c for c in sorted_cats if not any(kw in c[0].upper() for kw in ['MUTUO', 'FINANZIAMENT', 'CASA & UTENZE'])]
    total_expense_no_housing = sum(c[1] for c in non_housing_cats)
    housing_total = total_expense - total_expense_no_housing

    if non_housing_cats and total_expense_no_housing > 0:
        top_impacts = []
        for c_name, c_tot in non_housing_cats[:3]:
            pct_no_h = round((c_tot / total_expense_no_housing) * 100, 1)
            top_impacts.append(f"<strong>{c_name}</strong> (€ {format_eur_advisor(c_tot)} — {pct_no_h}% del totale extra-casa)")
        
        impact_str = ", ".join(top_impacts)
        insights.append({
            "type": "amber",
            "icon": "✂️",
            "title": "Macro Analisi Spese Comprimibili (Aree di Ottimizzazione)",
            "text": f"Escludendo le spese fisse obbligate di Casa & Utenze (€ {format_eur_advisor(housing_total)}), le 3 voci che impattano maggiormente sulle tue uscite sono: {impact_str}. Monitorare queste categorie e ridurre gli addebiti non categorizzati ('Altro') costituisce la principale leva per arginare gli sprechi ed elevare il tuo margine di risparmio annuo."
        })

    return insights


def get_monthly_forecast_and_considerations(cashflow_data, custom_salary=None, custom_target=None, profile_name="Leopoldo"):
    """
    Computes real-time Current Month Forecast Strip & 7 Smart Tactical Considerations:
    1. Forecast Strip (Giacenza/Margine Oggi, Stima Risparmio Fine Mese, Stima Saldo Conto a Fine Mese, Budget Max Rimanente)
    2. 7 Tactical Insights (Scadenze saldate/pendenti, Costi Fissi Residui, Obiettivo Raggiungibile, Stima a Fine Mese, Tagli Comprimibili, Dettaglio Saldo, Consiglio FONDAPI)
    """
    if not cashflow_data:
        return {"forecast": {}, "considerations": []}

    is_current = cashflow_data.get('is_current_month', True)
    days_passed = cashflow_data.get('current_day', 1)
    days_in_month = cashflow_data.get('days_in_month', 30)
    days_remaining = cashflow_data.get('days_remaining', 0) if is_current else 0
    current_balance = cashflow_data.get('total_liquid_reserve', 0.0)
    
    # Stipendio (custom o atteso) + altre entrate già incassate (rimborsi, bonus)
    other_income = float(cashflow_data.get("other_income", 0.0) or 0.0)
    if custom_salary is not None:
        effective_income = float(custom_salary) + other_income
    else:
        effective_income = float(cashflow_data.get("expected_month_income", 3000.00) or 0.0)
    target_savings = float(custom_target) if custom_target is not None else 500.00
    
    actual_income = float(cashflow_data.get('actual_month_income', 0.0))
    expense = float(cashflow_data.get('actual_month_expenses', 0.0))
    variable_expenses = float(cashflow_data.get('variable_expenses', 0.0))
    
    unpaid_fixed_items = [f for f in cashflow_data.get('fixed_items', []) if not f.get('is_paid') and not f.get('is_income')]
    unpaid_fixed_total = float(cashflow_data.get('total_fixed_expenses_pending', 0.0))
    
    unpaid_upcoming_items = [d for d in cashflow_data.get('planned_deadlines', []) if not d.get('is_paid')]
    unpaid_upcoming_total = float(cashflow_data.get('total_deadlines_pending', 0.0))
    paid_upcoming_items = [d for d in cashflow_data.get('planned_deadlines', []) if d.get('is_paid')]
    paid_upcoming_total = float(cashflow_data.get('total_deadlines_paid', 0.0))

    # A) Variable Daily Trend
    var_daily_avg = (variable_expenses / max(1, days_passed)) if days_passed > 0 else 0.0
    projected_variable_remaining = round(var_daily_avg * days_remaining, 2) if days_remaining > 0 else 0.0

    # B) Projected Total Expense & Savings
    if days_remaining > 0:
        projected_total_expense = round(expense + unpaid_upcoming_total + unpaid_fixed_total + projected_variable_remaining, 2)
    else:
        projected_total_expense = round(expense, 2)

    current_savings_today = round(effective_income - expense, 2)
    projected_savings_end = round(effective_income - projected_total_expense, 2)

    max_expense_allowed_for_target = effective_income - target_savings
    remaining_budget_total = max(0.0, round(max_expense_allowed_for_target - expense, 2))
    
    remaining_projected_expense = max(0.0, round(unpaid_upcoming_total + unpaid_fixed_total + projected_variable_remaining, 2))
    projected_end_balance = round(current_balance - remaining_projected_expense, 2)

    max_daily_budget_remaining = round(remaining_budget_total / days_remaining, 2) if days_remaining > 0 else 0.0

    forecast = {
        "effective_income": effective_income,
        "other_income": round(other_income, 2),
        "salary_expected": round(float(cashflow_data.get("salary_expected", 0) or 0), 2),
        "projected_variable_remaining": projected_variable_remaining,
        "unpaid_fixed_total": unpaid_fixed_total,
        "unpaid_upcoming_total": unpaid_upcoming_total,
        "target_savings": target_savings,
        "current_balance": current_balance,
        "current_savings_today": current_savings_today,
        "projected_savings_end": projected_savings_end,
        "projected_end_balance": projected_end_balance,
        "projected_total_expense": projected_total_expense,
        "remaining_projected_expense": remaining_projected_expense,
        "remaining_budget_total": remaining_budget_total,
        "max_daily_budget_remaining": max_daily_budget_remaining,
        "days_passed": days_passed,
        "days_in_month": days_in_month,
        "days_remaining": days_remaining,
        "is_current_month": is_current
    }

    considerations = []

    # 1. Scadenze in Programma imminenti o saldate (es. TARI)
    if unpaid_upcoming_items:
        up_list_str = ", ".join([f"<strong>{u['name']}</strong> (€ {format_eur_advisor(u.get('expected_amount', 0))})" for u in unpaid_upcoming_items])
        considerations.append({
            'type': 'amber',
            'icon': '📌',
            'title': 'Scadenze in Programma nel Mese',
            'text': f"Nel mese di riferimento hai <strong>{len(unpaid_upcoming_items)}</strong> spesa/e in programma dallo Scadenzario per un totale di <strong>€ {format_eur_advisor(unpaid_upcoming_total)}</strong>: {up_list_str}. Tale importo è stato incluso nel calcolo della previsione di fine mese."
        })
    elif paid_upcoming_items:
        paid_list_str = ", ".join([f"<strong>{u['name']}</strong> (€ {format_eur_advisor(u.get('actual_amount') or u.get('expected_amount', 0))} saldata il {u.get('paid_date') or cashflow_data.get('year_month', '')})" for u in paid_upcoming_items])
        considerations.append({
            'type': 'success',
            'icon': '📌',
            'title': 'Scadenze del Mese Saldate',
            'text': f"✅ Complimenti! Hai già saldato la scadenza in programma per questo mese: {paid_list_str}. L'importo è ora correttamente contabilizzato nelle tue uscite reali."
        })

    # 2. Costi Fissi Residui
    if unpaid_fixed_items and days_remaining > 0:
        sample_names = ", ".join([f['name'] for f in unpaid_fixed_items[:4]])
        if len(unpaid_fixed_items) > 4:
            sample_names += f" e altre {len(unpaid_fixed_items)-4} voci"
        considerations.append({
            'type': 'purple',
            'icon': '🏠',
            'title': 'Costi Fissi Mensili Residui',
            'text': f"Restano ancora da contabilizzare circa <strong>€ {format_eur_advisor(unpaid_fixed_total)}</strong> di Costi Fissi mensili ricorrenti ({len(unpaid_fixed_items)} voci tra cui {sample_names})."
        })

    # 3. Obiettivo Raggiungibile / Margine ad Oggi
    margin_fmt = f"+€ {format_eur_advisor(current_savings_today)}" if current_savings_today >= 0 else f"-€ {format_eur_advisor(abs(current_savings_today))}"
    if current_savings_today >= target_savings:
        considerations.append({
            'type': 'success',
            'icon': '🎯',
            'title': 'Obiettivo Raggiungibile!',
            'text': f"Ad oggi hai sostenuto spese per € {format_eur_advisor(expense)} a fronte di entrate di € {format_eur_advisor(effective_income)} (stipendio + rimborsi/extra). Il tuo margine attuale nel mese è di <strong>{margin_fmt}</strong>."
        })
    else:
        considerations.append({
            'type': 'amber' if current_savings_today >= 0 else 'warning',
            'icon': '⚠️',
            'title': 'Stima Margine Mese',
            'text': f"Nel mese hai speso € {format_eur_advisor(expense)} su € {format_eur_advisor(effective_income)} di entrate (stipendio + rimborsi/extra). Ad oggi il tuo margine è di <strong>{margin_fmt}</strong>."
        })

    # 4. Stima a Fine Mese
    proj_margin_fmt = f"+€ {format_eur_advisor(projected_savings_end)}" if projected_savings_end >= 0 else f"-€ {format_eur_advisor(abs(projected_savings_end))}"
    if days_remaining > 0:
        if projected_savings_end >= target_savings:
            considerations.append({
                'type': 'info',
                'icon': '📈',
                'title': 'Stima a Fine Mese Favorevole',
                'text': f"Mancano {days_remaining} giorni alla fine del mese. Considerando le uscite contabilizzate (€ {format_eur_advisor(expense)}), i costi fissi residui (€ {format_eur_advisor(unpaid_fixed_total)}) e le scadenze in programma (€ {format_eur_advisor(unpaid_upcoming_total)}), sosterrai circa € {format_eur_advisor(projected_total_expense)} di spese totali, accumulando circa <strong>{proj_margin_fmt}</strong> a fine mese!"
            })
        else:
            considerations.append({
                'type': 'warning',
                'icon': '🎯',
                'title': 'Consiglio sul Budget Giornaliero',
                'text': f"Per guadagnare/risparmiare almeno € {format_eur_advisor(target_savings)} a fine mese, nei restanti {days_remaining} giorni dovresti spendere al massimo € {format_eur_advisor(max_daily_budget_remaining)}/giorno (budget residuo totale: € {format_eur_advisor(remaining_budget_total)})."
            })
    else:
        if current_savings_today >= target_savings:
            considerations.append({
                'type': 'success',
                'icon': '🏆',
                'title': 'Mese Chiuso in Positivo!',
                'text': f"Hai chiuso il mese con un guadagno/risparmio netto di <strong>{margin_fmt}</strong>, superando il tuo obiettivo di € {format_eur_advisor(target_savings)}!"
            })
        else:
            considerations.append({
                'type': 'warning',
                'icon': '⚠️',
                'title': 'Risparmio Sotto Obiettivo',
                'text': f"Il mese si è chiuso con un margine netto di <strong>{margin_fmt}</strong> rispetto allo stipendio di riferimento di € {format_eur_advisor(effective_income)}."
            })

    # 5. Consigli mirati sui tagli delle spese discrezionali/evitabili
    # (NOTA: Escludiamo 'RISPARMIO', 'INVESTIMENTI', 'FONDO PENSIONE' perché costituiscono accumulo patrimoniale virtuoso, non sprechi di consumo!)
    discretionary_items = []
    investment_items_total = 0.0
    for cat in cashflow_data.get('category_breakdown', []):
        c_amt = cat.get('amount', 0.0)
        if c_amt > 0:
            c_name_upper = cat['name'].upper()
            is_investment = any(kw in c_name_upper for kw in ['RISPARMIO', 'INVESTIMENT', 'PATRIMONIO', 'PAC'])
            if is_investment:
                investment_items_total += c_amt
                continue

            is_fixed = any(kw in c_name_upper for kw in ['MUTUO', 'FINANZIAMENT', 'BOLLETT', 'UTENZ', 'CASA', 'TASSE', 'BANCA', 'COMMISSION', 'GIROCONTO', 'PREPAGATA'])
            if not is_fixed:
                discretionary_items.append(cat)

    discretionary_items.sort(key=lambda x: x['amount'], reverse=True)

    # Nota Strategica PAC & Investimenti se presenti nel mese
    if investment_items_total > 0:
        real_consumption_expense = max(0.0, expense - investment_items_total)
        real_saving_with_invest = round(effective_income - real_consumption_expense, 2)
        real_saving_rate = round((real_saving_with_invest / effective_income * 100), 1) if effective_income > 0 else 0.0
        
        considerations.append({
            'type': 'info',
            'icon': '📈',
            'title': 'Investimenti & Accumulo PAC del Mese',
            'text': f"Nel mese hai destinato <strong>€ {format_eur_advisor(investment_items_total)}</strong> a <strong>Risparmio & Investimenti (PAC / ETF / Broker)</strong>. Questa uscita riduce la liquidità spendibile sul conto corrente ma <strong>accresce il tuo patrimonio netto</strong>: le tue spese vive reali di consumo sono di € {format_eur_advisor(real_consumption_expense)}, portando il tuo reale tasso di risparmio/accumulo al <strong>{real_saving_rate}%</strong>!"
        })

    if days_remaining > 0 and discretionary_items:
        top_disc_names = [f"<strong>{cat['name']}</strong> (€ {format_eur_advisor(cat['amount'])})" for cat in discretionary_items[:3]]
        disc_text = ", ".join(top_disc_names)
        
        considerations.append({
            'type': 'purple',
            'icon': '✂️',
            'title': 'Consiglio sui Tagli di Spesa (Prossimi Giorni)',
            'text': f"Per difendere il tuo budget ed evitare sprechi nei restanti {days_remaining} giorni, le categorie comprimibili/evitabili in cui hai speso di più in questo mese sono: {disc_text}. Contenere le uscite estemporanee o ricreative in queste voci ti consentirà di proteggere il tuo target di risparmio."
        })

    # 6. Dettaglio Stima Saldo a Fine Mese
    if days_remaining > 0:
        actual_income = float(cashflow_data.get('actual_month_income', 0.0))
        salary_already_received = actual_income >= (effective_income * 0.7)
        proj_with_salary = round(projected_end_balance + effective_income, 2)

        if salary_already_received:
            salary_text = f"la tua giacenza bancaria stimata al termine del mese sarà di <strong>€ {format_eur_advisor(projected_end_balance)}</strong> (lo stipendio del mese di € {format_eur_advisor(effective_income)} è già contabilizzato nel saldo attuale)"
        else:
            salary_text = f"la tua giacenza bancaria stimata a fine mese prima dello stipendio sarà di <strong>€ {format_eur_advisor(projected_end_balance)}</strong>, che raggiungerà <strong>€ {format_eur_advisor(proj_with_salary)}</strong> con l'accredito dello stipendio di riferimento (+€ {format_eur_advisor(effective_income)})"

        considerations.append({
            'type': 'info',
            'icon': '💳',
            'title': 'Dettaglio Stima Saldo a Fine Mese',
            'text': f"Partendo dal tuo Saldo Attuale di <strong>€ {format_eur_advisor(current_balance)}</strong> (registrato al giorno {days_passed}), stimiamo uscite per circa <strong>€ {format_eur_advisor(remaining_projected_expense)}</strong> nei restanti {days_remaining} giorni del mese. Di conseguenza, {salary_text}."
        })

    # 7. Piano Deducibilità FONDAPI (Consiglio Strategico 2026 - Attivo verso fine mese con margine reale al netto di costi fissi)
    show_fondapi_timing = (not is_current) or (days_remaining <= 10 or days_passed >= 20)
    free_net_margin = projected_savings_end if is_current else (actual_income - expense)
    current_fondapi = 1369.16
    max_fondapi = 5300.00
    remaining_cap = max(0.0, max_fondapi - current_fondapi)

    if show_fondapi_timing and free_net_margin >= 250 and remaining_cap > 0:
        suggested_transfer = min(remaining_cap, max(150.0, round(((free_net_margin * 0.50) / 50.0)) * 50.0))
        irpef_saved = suggested_transfer * 0.43
        net_cost = suggested_transfer - irpef_saved
        user_name_salute = profile_name if profile_name else "Leopoldo"

        considerations.append({
            'type': 'amber',
            'icon': '💰',
            'title': 'Piano Deducibilità FONDAPI (Consiglio Strategico 2026)',
            'text': f"{user_name_salute}, considerando le entrate di riferimento di <strong>€ {format_eur_advisor(effective_income)}</strong>, le spese sostenute e tutti i costi fissi/scadenze del mese (per complessivi € {format_eur_advisor(projected_total_expense)}), a fine mese disporrai di un <strong>margine libero netto stimato di +€ {format_eur_advisor(free_net_margin)}</strong>! Che ne dici di destinare <strong>€ {format_eur_advisor(suggested_transfer)}</strong> a FONDAPI senza intaccare il tuo budget quotidiano? Questo versamento ti restituirà <strong>+€ {format_eur_advisor(irpef_saved)} netti di sconto IRPEF nel 730</strong> (costo effettivo netto per te: € {format_eur_advisor(net_cost)})."
        })

    return {
        "forecast": forecast,
        "considerations": considerations
    }


def get_saved_category_monthly_budgets(workspace_id, year_month, profile_id=None):
    """Recupera i budget personalizzati per categoria salvati dall'utente per un dato mese."""
    conn = get_db_connection()
    q = "SELECT category, custom_budget FROM category_monthly_budgets WHERE workspace_id = ? AND year_month = ?"
    params = [workspace_id, year_month]
    if profile_id:
        q += " AND (profile_id = ? OR profile_id IS NULL)"
        params.append(profile_id)
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return {r['category']: float(r['custom_budget']) for r in rows}


def save_category_monthly_budgets(workspace_id, year_month, budgets_map, profile_id=None):
    """Salva o aggiorna i budget preventivati delle categorie per il mese specificato."""
    conn = get_db_connection()
    for cat_name, budget_amt in budgets_map.items():
        conn.execute("""
            INSERT INTO category_monthly_budgets (workspace_id, profile_id, year_month, category, custom_budget)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(workspace_id, year_month, category) DO UPDATE SET
                custom_budget = excluded.custom_budget,
                updated_at = CURRENT_TIMESTAMP
        """, (workspace_id, profile_id, year_month, cat_name, float(budget_amt)))
    conn.commit()
    conn.close()


def calculate_smart_budget_copilot(workspace_id, profile_id=None, year_month=None, custom_salary=None, custom_target_savings=None, extra_simulation_expense=0.0, custom_category_budgets=None):
    """
    CO-PILOTA & SMART BUDGET MENSILE 2.0 (VISIONE COMPLESSIVA 100% & POTENZIOMETRI DINAMICI)
    1. Spesa Totale Reale 100%: corrisponde esattamente alla ciambella e a tutte le uscite bancarie del mese.
    2. Composizione interna per categoria: distingue la quota ordinaria dalla quota impegni fissi/scadenze.
    3. Potenziometri interattivi per categoria con persistenza su DB (category_monthly_budgets).
    4. Vasi comunicanti con il Risparmio Obiettivo:
       Entrate - Somma(Budget Categorie) = Risparmio Netto del Mese.
    """
    now = datetime.now()
    if not year_month:
        year_month = now.strftime("%Y-%m")
    
    y, m = map(int, year_month.split("-"))
    num_days_in_month = calendar.monthrange(y, m)[1]
    is_current_month = (y == now.year and m == now.month)
    current_day = now.day if is_current_month else num_days_in_month
    days_remaining = max(0, num_days_in_month - current_day) if is_current_month else 0

    # 1. Recupera dati cash flow di base
    cf_data = get_monthly_cashflow_data(workspace_id, profile_id, year_month)
    
    other_income = float(cf_data.get("other_income", 0.0) or 0.0)
    if custom_salary is not None:
        effective_income = float(custom_salary) + other_income
    else:
        effective_income = float(cf_data.get("expected_month_income", 3000.00) or 0.0)
    if effective_income <= 0:
        effective_income = float(cf_data.get("actual_month_income", 0.0) or 0.0)

    target_savings = float(custom_target_savings) if custom_target_savings is not None else 500.00
    extra_expense = max(0.0, float(extra_simulation_expense or 0.0))

    # Totale uscite reali sostenute nel mese (esattamente come la ciambella del consuntivo)
    actual_month_expenses = float(cf_data.get('actual_month_expenses', 0.0))

    # Recupera i budget salvati su DB per questo mese
    saved_budgets = get_saved_category_monthly_budgets(workspace_id, year_month, profile_id)
    if custom_category_budgets and isinstance(custom_category_budgets, dict):
        saved_budgets.update({k: float(v) for k, v in custom_category_budgets.items()})

    # 2. Analisi storica ultimi 3 mesi su TUTTE le spese per categoria (esclusi solo trasferimenti)
    past_months = []
    cy, cm = y, m
    for _ in range(3):
        if cm == 1:
            cy, cm = cy - 1, 12
        else:
            cm -= 1
        past_months.append(f"{cy:04d}-{cm:02d}")

    conn = get_db_connection()
    placeholders = ",".join(["?"] * len(past_months))
    hist_params = [workspace_id] + past_months
    hist_query = f"""
        SELECT category, SUM(ABS(amount)) as total_cat_amt
        FROM transactions
        WHERE workspace_id = ? 
          AND is_transfer = 0 
          AND amount < 0
          AND IFNULL(LOWER(tags), '') NOT LIKE '%giroconto%'
          AND IFNULL(LOWER(sub_category), '') NOT LIKE '%giroconto%'
          AND IFNULL(LOWER(category), '') NOT LIKE '%giroconto%'
          AND substr(date, 1, 7) IN ({placeholders})
    """
    if profile_id:
        hist_query += " AND profile_id = ?"
        hist_params.append(profile_id)
    hist_query += " GROUP BY category"

    hist_rows = conn.execute(hist_query, hist_params).fetchall()
    conn.close()

    excluded_cats = ['Giroconto', 'Trasferimento', 'Entrate & Stipendio', 'Giroconti & Trasferimenti']
    hist_cat_averages = {}
    total_hist_spend = 0.0
    
    for r in hist_rows:
        cat_name = r['category'] or 'Altro'
        if cat_name in excluded_cats:
            continue
        avg_amt = round(float(r['total_cat_amt']) / max(1, len(past_months)), 2)
        if avg_amt > 2.0:
            hist_cat_averages[cat_name] = avg_amt
            total_hist_spend += avg_amt

    # Spesa reale corrente al 100% per categoria (dal consuntivo della ciambella)
    current_cat_spent_map = {}
    current_cat_txs_map = {}
    for cat_item in cf_data.get('category_breakdown', []):
        cname = cat_item['name']
        current_cat_spent_map[cname] = float(cat_item['amount'])
        current_cat_txs_map[cname] = cat_item.get('transactions', [])

    # Elenco completo delle categorie
    all_cats = set(hist_cat_averages.keys()).union(current_cat_spent_map.keys())
    if not all_cats:
        all_cats = {"Casa & Immobili", "Auto & Mobilità", "Spesa & Alimentari", "Ristoranti & Bar", "Shopping & Abbigliamento", "Bollette & Utenze", "Digitale, Tech & Tel", "Salute & Benessere"}

    # Budget spendibile teorico totale prima del risparmio: entrate attese
    # Se non ci sono budget salvati, allocazione proporzionale sui pesi storici in modo che la somma = Entrate - target_savings
    ideal_total_budget = max(0.0, effective_income - target_savings)

    default_weights = {
        "Casa & Immobili": 0.35,
        "Auto & Mobilità": 0.15,
        "Spesa & Alimentari": 0.12,
        "Shopping & Abbigliamento": 0.08,
        "Bollette & Utenze": 0.08,
        "Ristoranti & Bar": 0.06,
        "Salute & Benessere": 0.05,
        "Digitale, Tech & Tel": 0.04,
        "Viaggi & Tempo Libero": 0.04,
        "Tasse, Fisco & Banche": 0.02,
        "Altro": 0.01
    }

    categories_budget = []
    total_allocated_budget = 0.0

    for cat_name in all_cats:
        if cat_name in excluded_cats:
            continue

        meta = MACRO_CATEGORIES.get(cat_name, {"icon": "🏷️", "color": "#94a3b8"})
        spent_amt = round(current_cat_spent_map.get(cat_name, 0.0), 2)
        cat_txs = [t for t in current_cat_txs_map.get(cat_name, []) if not is_internal_giroconto(t)]

        # Dettaglio composizione interna (es. quante spese sono fisse/scadenze vs ordinarie)
        # Cerchiamo transazioni con tag ricorrenti o legate a mutuo/bollo/utenze
        fixed_and_deadlines_amt = 0.0
        for t in cat_txs:
            td = (t.get('description') or '') + ' ' + (t.get('raw_description') or '') + ' ' + (t.get('tags') or '')
            t_low = td.lower()
            if any(k in t_low for k in ['mutuo', 'bollo', 'tari', 'revisione', 'assicuraz', 'enel', 'iliad', 'telepass', 'canone']):
                fixed_and_deadlines_amt += float(t.get('amount', 0.0))
        fixed_and_deadlines_amt = round(fixed_and_deadlines_amt, 2)
        ordinary_spent_amt = round(max(0.0, spent_amt - fixed_and_deadlines_amt), 2)

        # Determina il budget preventivato per la categoria
        if cat_name in saved_budgets:
            cat_budget_amt = round(saved_budgets[cat_name], 2)
            is_custom = True
        else:
            is_custom = False
            # Se la categoria ha impegni storici o attuali, calcoliamo un default sensato
            if total_hist_spend > 0 and cat_name in hist_cat_averages:
                weight = hist_cat_averages[cat_name] / total_hist_spend
            else:
                weight = default_weights.get(cat_name, 0.05)

            # Il budget proposto copre la media storica scalata sul margine, oppure garantisce almeno la copertura degli impegni noti del mese
            cat_budget_amt = round(max(spent_amt, ideal_total_budget * weight), 2)

        total_allocated_budget += cat_budget_amt
        remaining_amt = round(cat_budget_amt - spent_amt, 2)
        pct_spent = round((spent_amt / cat_budget_amt * 100), 1) if cat_budget_amt > 0 else (100.0 if spent_amt > 0 else 0.0)

        # Stato e semaforo:
        # Se budget == 0 e spesa == 0: categoria disattivata / a zero
        # Se spesa > budget: 🔴 Sforato (effettivo sforamento)
        # Se spesa <= budget:
        #    pct_spent <= 80% -> 🟢 In linea
        #    80% < pct_spent <= 100% -> 🟡 Attenzione (o quasi a limite)
        is_deactivated = (cat_budget_amt == 0.0 and spent_amt == 0.0)

        if is_deactivated:
            status_color = "#64748b"
            status_badge = "neutral"
            status_icon = "⏸️"
            status_text = "Disattivata"
        elif spent_amt > cat_budget_amt:
            status_color = "#ef4444"
            status_badge = "danger"
            status_icon = "🔴"
            status_text = "Sforato"
        elif pct_spent >= 85.0:
            status_color = "#f59e0b"
            status_badge = "warning"
            status_icon = "🟡"
            status_text = "Attenzione"
        else:
            status_color = "#10b981"
            status_badge = "success"
            status_icon = "🟢"
            status_text = "In linea"

        # Step suggerito per il potenziometro (slider)
        max_slider = max(cat_budget_amt * 2.0, spent_amt * 1.5, 300.0)
        # arrotonda a multiplo di 50
        max_slider = float(int((max_slider + 49) / 50) * 50)

        categories_budget.append({
            "name": cat_name,
            "icon": meta.get("icon", "🏷️"),
            "color": meta.get("color", "#94a3b8"),
            "historical_avg": hist_cat_averages.get(cat_name, 0.0),
            "allocated_budget": cat_budget_amt,
            "is_custom": is_custom,
            "is_deactivated": is_deactivated,
            "spent": spent_amt,
            "ordinary_spent": ordinary_spent_amt,
            "fixed_deadlines_spent": fixed_and_deadlines_amt,
            "remaining": remaining_amt,
            "pct_spent": min(pct_spent, 100.0),
            "raw_pct_spent": pct_spent,
            "status_badge": status_badge,
            "status_color": status_color,
            "status_icon": status_icon,
            "status_text": status_text,
            "slider_max": max_slider,
            "tx_count": len(cat_txs)
        })

    # Ordina per spesa decrescente (le categorie più importanti in cima)
    categories_budget.sort(key=lambda x: (x['spent'], x['allocated_budget']), reverse=True)

    # Vasi Comunicanti: Risparmio Netto Pianificato
    # Risparmio stimato = Entrate - Somma(Budget delle categorie) - Spese extra simulate
    planned_savings = round(effective_income - total_allocated_budget - extra_expense, 2)
    
    # Residuo spendibile complessivo ancora da consumare
    total_spent_all = round(sum(c['spent'] for c in categories_budget), 2)
    remaining_total_budget = round(max(0.0, total_allocated_budget - total_spent_all), 2)
    daily_spendable_budget = round(remaining_total_budget / max(1, days_remaining), 2) if days_remaining > 0 else 0.0

    overall_pct = round((total_spent_all / total_allocated_budget * 100), 1) if total_allocated_budget > 0 else 100.0
    if overall_pct <= 75.0:
        overall_status = "HEALTHY"
        overall_badge = "success"
        overall_icon = "🟢"
        overall_headline = f"In piena rotta: {daily_spendable_budget:.0f} €/giorno disponibili"
    elif overall_pct <= 95.0:
        overall_status = "WARNING"
        overall_badge = "warning"
        overall_icon = "🟡"
        overall_headline = f"Attenzione: ti restano {daily_spendable_budget:.0f} €/giorno"
    else:
        overall_status = "CRITICAL"
        overall_badge = "danger"
        overall_icon = "🔴"
        overall_headline = "Budget complessivo quasi esaurito o sforato!"

    # Stima finale proiettata
    if days_remaining > 0 and current_day > 0:
        daily_burn = total_spent_all / current_day
        proj_remaining = daily_burn * days_remaining
        projected_total_month_expense = round(total_spent_all + proj_remaining + extra_expense, 2)
    else:
        projected_total_month_expense = round(total_spent_all + extra_expense, 2)

    projected_savings_end = round(effective_income - projected_total_month_expense, 2)
    target_difference = round(projected_savings_end - target_savings, 2)

    return {
        "year_month": year_month,
        "is_current_month": is_current_month,
        "days_remaining": days_remaining,
        "current_day": current_day,
        "num_days_in_month": num_days_in_month,
        "effective_income": effective_income,
        "target_savings": target_savings,
        "extra_simulation_expense": extra_expense,
        "total_allocated_budget": total_allocated_budget,
        "planned_savings": planned_savings,
        "total_variable_spent": total_spent_all,
        "actual_month_expenses": actual_month_expenses,
        "remaining_variable_budget": remaining_total_budget,
        "daily_spendable_budget": daily_spendable_budget,
        "overall_pct": min(overall_pct, 100.0),
        "raw_overall_pct": overall_pct,
        "overall_status": overall_status,
        "overall_badge": overall_badge,
        "overall_icon": overall_icon,
        "overall_headline": overall_headline,
        "projected_total_month_expense": projected_total_month_expense,
        "projected_savings_end": projected_savings_end,
        "target_difference": target_difference,
        "target_achieved": (projected_savings_end >= target_savings),
        "categories_budget": categories_budget
    }


def get_category_trend_intelligence(workspace_id, category_name, period="3M", profile_id=None, current_year_month=None):
    """
    Calcola l'intelligence e il trend storico per una categoria specifica.
    - period: '3M' (ultimi 3 mesi completi), '6M' (ultimi 6 mesi), 'ALL' (tutto lo storico fino a 24 mesi)
    - Distingue quota fissa/ricorrente da ordinaria
    - Calcola media, min, max, variabilità e genera la proposta consigliata dal Co-Pilota
    """
    now = datetime.now()
    if not current_year_month:
        current_year_month = now.strftime("%Y-%m")

    try:
        cur_y, cur_m = map(int, current_year_month.split("-"))
    except Exception:
        cur_y, cur_m = now.year, now.month

    # Determina l'orizzonte dei mesi passati
    if period == "3M":
        num_months = 3
    elif period == "6M":
        num_months = 6
    else:  # 'ALL'
        num_months = 18

    past_months = []
    cy, cm = cur_y, cur_m
    for _ in range(num_months):
        if cm == 1:
            cy, cm = cy - 1, 12
        else:
            cm -= 1
        past_months.append(f"{cy:04d}-{cm:02d}")

    # Ordine cronologico dal più vecchio al più recente
    chronological_months = list(reversed(past_months))

    conn = get_db_connection()
    placeholders = ",".join(["?"] * len(past_months))
    params = [workspace_id, category_name, f"{category_name}%"] + past_months
    
    query = f"""
        SELECT 
            substr(date, 1, 7) as ym,
            id,
            date,
            description,
            raw_description,
            tags,
            amount,
            category,
            sub_category
        FROM transactions
        WHERE workspace_id = ?
          AND (category = ? OR category LIKE ?)
          AND is_transfer = 0
          AND IFNULL(LOWER(tags), '') NOT LIKE '%giroconto%'
          AND IFNULL(LOWER(sub_category), '') NOT LIKE '%giroconto%'
          AND amount < 0
          AND substr(date, 1, 7) IN ({placeholders})
    """
    if profile_id:
        query += " AND profile_id = ?"
        params.append(profile_id)
    
    query += " ORDER BY date ASC"
    rows = conn.execute(query, params).fetchall()

    # Rileva anche le spese fisse e scadenze già registrate nel MESE CORRENTE per questa categoria
    cur_fixed_query = """
        SELECT amount, description, raw_description, tags
        FROM transactions
        WHERE workspace_id = ?
          AND (category = ? OR category LIKE ?)
          AND is_transfer = 0
          AND IFNULL(LOWER(tags), '') NOT LIKE '%giroconto%'
          AND amount < 0
          AND substr(date, 1, 7) = ?
    """
    cur_fixed_params = [workspace_id, category_name, f"{category_name}%", current_year_month]
    if profile_id:
        cur_fixed_query += " AND profile_id = ?"
        cur_fixed_params.append(profile_id)
    cur_rows = conn.execute(cur_fixed_query, cur_fixed_params).fetchall()
    conn.close()

    fixed_keywords = ['mutuo', 'bollo', 'tari', 'revisione', 'assicuraz', 'enel', 'iliad', 'telepass', 'canone', 'affitto', 'abbonamento', 'vodafone', 'tim', 'wind', 'comune', 'pagopa', 'tribut', 'imposta']

    current_month_fixed_spent = 0.0
    for cr in cur_rows:
        td = f"{cr['description'] or ''} {cr['raw_description'] or ''} {cr['tags'] or ''}".lower()
        if any(k in td for k in fixed_keywords):
            current_month_fixed_spent += abs(float(cr['amount']))
    current_month_fixed_spent = round(current_month_fixed_spent, 2)

    # Raggruppa per mese
    month_data_map = {ym: {"total": 0.0, "fixed": 0.0, "ordinary": 0.0, "tx_count": 0} for ym in chronological_months}

    for r in rows:
        ym = r['ym']
        if ym not in month_data_map:
            continue
        amt = abs(float(r['amount']))
        month_data_map[ym]["total"] += amt
        month_data_map[ym]["tx_count"] += 1

        td = f"{r['description'] or ''} {r['raw_description'] or ''} {r['tags'] or ''}".lower()
        if any(k in td for k in fixed_keywords):
            month_data_map[ym]["fixed"] += amt
        else:
            month_data_map[ym]["ordinary"] += amt

    MESI_SHORT = ["Gen", "Feb", "Mar", "Apr", "Mag", "Giu", "Lug", "Ago", "Set", "Ott", "Nov", "Dic"]
    
    monthly_trend = []
    totals_list = []
    fixed_list = []
    ordinary_list = []

    for ym in chronological_months:
        d = month_data_map[ym]
        tot = round(d["total"], 2)
        fix = round(d["fixed"], 2)
        ord_amt = round(max(0.0, tot - fix), 2)
        totals_list.append(tot)
        fixed_list.append(fix)
        ordinary_list.append(ord_amt)

        y_part, m_part = ym.split("-")
        label = f"{MESI_SHORT[int(m_part)-1]} '{y_part[2:]}"
        monthly_trend.append({
            "year_month": ym,
            "label": label,
            "total": tot,
            "fixed": fix,
            "ordinary": ord_amt,
            "tx_count": d["tx_count"]
        })

    # Calcolo statistiche
    non_zero_totals = [t for t in totals_list if t > 0]
    total_months_considered = len(chronological_months)
    active_months_count = len(non_zero_totals)
    
    avg_total = round(sum(totals_list) / max(1, total_months_considered), 2)
    avg_active = round(sum(non_zero_totals) / max(1, active_months_count), 2) if active_months_count > 0 else 0.0
    avg_fixed = round(sum(fixed_list) / max(1, total_months_considered), 2)
    avg_ordinary = round(sum(ordinary_list) / max(1, total_months_considered), 2)
    
    min_spend = round(min(non_zero_totals), 2) if non_zero_totals else 0.0
    max_spend = round(max(totals_list), 2) if totals_list else 0.0

    # Algoritmo di Proposta Consigliata Co-Pilota:
    # 1. Deve garantire la copertura ALMENO delle spese fisse/scadenze del mese corrente (es. TARI 387€)
    #    oppure della quota fissa storica se superiore
    # 2. Somma la media ordinarie con cuscinetto del 5%
    # 3. Arrotonda al multiplo di 10 € superiore
    effective_fixed = max(current_month_fixed_spent, avg_fixed)
    base_calc = effective_fixed + (avg_ordinary * 1.05 if avg_ordinary > 0 else 0.0)
    if base_calc <= 0:
        suggested_budget = 0.0
    else:
        suggested_budget = float(int((base_calc + 9.99) / 10) * 10)
    
    meta = MACRO_CATEGORIES.get(category_name, {"icon": "🏷️", "color": "#94a3b8"})

    return {
        "category": category_name,
        "icon": meta.get("icon", "🏷️"),
        "color": meta.get("color", "#94a3b8"),
        "period": period,
        "months_analyzed": total_months_considered,
        "active_months": active_months_count,
        "avg_total": avg_total,
        "avg_active": avg_active,
        "avg_fixed": avg_fixed,
        "avg_ordinary": avg_ordinary,
        "min_spend": min_spend,
        "max_spend": max_spend,
        "suggested_budget": suggested_budget,
        "monthly_trend": monthly_trend
    }






