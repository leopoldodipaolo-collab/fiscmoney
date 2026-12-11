"""Cibo — diario alimentare privato (SQLite separato da FiscMoney)."""
from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path


def cibo_db_path() -> Path:
    """Stesso disco di FiscMoney in produzione: DATABASE_PATH=/data/fiscmoney.db → /data/cibo.db."""
    explicit = os.environ.get("CIBO_DATABASE_PATH", "").strip()
    if explicit:
        return Path(explicit)
    fm = os.environ.get("DATABASE_PATH", "").strip()
    if fm:
        return Path(fm).expanduser().resolve().parent / "cibo.db"
    return Path(__file__).resolve().parent.parent / "cibo.db"


CIBO_DB_PATH = cibo_db_path()

SLOTS = [
    ("colazione", "Colazione", "🌅"),
    ("merenda_am", "Mattina", "🍎"),
    ("pranzo", "Pranzo", "☀️"),
    ("merenda", "Pomeriggio", "🍪"),
    ("cena", "Cena", "🌙"),
]
SLOT_ORDER = [s[0] for s in SLOTS]
SLOT_META = {k: (label, icon) for k, label, icon in SLOTS}
# Tre lastre per pasto. Famiglie vicine finiscono nella stessa colonna.
SLOT_MATRIX = {
    "colazione": [("bevande", "Caffè"), ("dolci", "Dolci"), ("frutta", "Frutta")],
    "merenda_am": [("frutta", "Frutta"), ("frutta_secca", "Secca"), ("dolci", "Dolci")],
    "merenda": [("frutta", "Frutta"), ("dolci", "Dolci"), ("bevande", "Bevande")],
    "pranzo": [("proteine", "Proteine"), ("carboidrati", "Piatti"), ("verdure", "Contorno")],
    "cena": [("proteine", "Proteine"), ("carboidrati", "Primo"), ("verdure", "Contorno")],
}
SLOT_MATRIX_ALIAS = {
    "pranzo": {"latticini": "proteine", "pane": "carboidrati"},
    "cena": {"latticini": "proteine", "pane": "carboidrati"},
    "colazione": {"latticini": "bevande"},
}

SIZE_MULT = {"S": 0.70, "M": 1.00, "L": 1.40}

FAMILY_LABELS = {
    "carboidrati": "Carboidrati",
    "proteine": "Proteine",
    "verdure": "Verdure",
    "frutta": "Frutta",
    "frutta_secca": "Frutta secca",
    "latticini": "Latticini",
    "grassi": "Grassi",
    "dolci": "Dolci",
    "bevande": "Bevande",
    "pane": "Pane",
    "ristorante": "Ristorante",
}

# name, family, kcal_per_unit, typical_slot, extras, brand, unit
# unit: porzione | pezzo | fetta | tazza
# extras: coffee | pezzi | fetta | sugo | olio | cottura | condimento
SEED_FOODS = [
    ("Caffè", "bevande", 5, "colazione", "coffee", None, "tazza"),
    ("Cappuccino", "bevande", 120, "colazione", None, None, "tazza"),
    ("Latte", "latticini", 120, "colazione", None, None, "tazza"),
    ("Yogurt", "latticini", 130, "colazione", None, None, "porzione"),
    ("Fette biscottate", "carboidrati", 35, "colazione", "pezzi", None, "pezzo"),
    ("Marmellata", "dolci", 50, "colazione", None, None, "porzione"),
    ("Cornetto", "dolci", 280, "colazione", None, None, "pezzo"),
    ("Ciambellone", "dolci", 210, "colazione", "fetta", "casa", "fetta"),
    ("Panettone", "dolci", 220, "colazione", "fetta", None, "fetta"),
    ("Pandoro", "dolci", 240, "colazione", "fetta", None, "fetta"),
    ("Torta", "dolci", 240, "merenda", "pezzi", None, "pezzo"),
    ("Torta di frutta", "dolci", 220, "merenda", "pezzi", None, "pezzo"),
    ("Tiramisu", "dolci", 280, "merenda", "pezzi", None, "pezzo", "cena"),
    ("Crostata", "dolci", 200, "colazione", "pezzi", None, "pezzo"),
    ("Cheesecake", "dolci", 310, "merenda", "pezzi", None, "pezzo"),
    ("Plumcake classico", "dolci", 146, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Pangoccioli", "dolci", 178, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Gocciole", "dolci", 47, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Pan di Stelle", "dolci", 49, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Abbracci", "dolci", 40, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Macine", "dolci", 45, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Mela", "frutta", 80, "colazione", "pezzi", None, "pezzo"),
    ("Banana", "frutta", 95, "colazione", "pezzi", None, "pezzo"),
    ("Pera", "frutta", 80, "merenda_am", "pezzi", None, "pezzo"),
    ("Pesca", "frutta", 60, "merenda_am", "pezzi", None, "pezzo"),
    ("Albicocca", "frutta", 20, "merenda_am", "pezzi", None, "pezzo"),
    ("Prugna", "frutta", 30, "merenda_am", "pezzi", None, "pezzo"),
    ("Arancia", "frutta", 70, "merenda_am", "pezzi", None, "pezzo"),
    ("Mandarino", "frutta", 40, "merenda_am", "pezzi", None, "pezzo"),
    ("Kiwi", "frutta", 45, "merenda_am", "pezzi", None, "pezzo"),
    ("Uva", "frutta", 70, "merenda", None, None, "porzione"),
    ("Fragole", "frutta", 50, "merenda", None, None, "porzione"),
    ("Ciliegie", "frutta", 60, "merenda", None, None, "porzione"),
    ("Cocomero", "frutta", 70, "merenda", "fetta", None, "fetta"),
    ("Melone", "frutta", 50, "merenda", "fetta", None, "fetta"),
    ("Ananas", "frutta", 55, "merenda", "fetta", None, "fetta"),
    ("Fico", "frutta", 50, "merenda_am", "pezzi", None, "pezzo"),
    ("Mandorle", "frutta_secca", 7, "merenda_am", "pezzi", None, "pezzo"),
    ("Noci", "frutta_secca", 30, "merenda_am", "pezzi", None, "pezzo"),
    ("Nocciole", "frutta_secca", 9, "merenda_am", "pezzi", None, "pezzo"),
    ("Anacardi", "frutta_secca", 8, "merenda_am", "pezzi", None, "pezzo"),
    ("Pistacchi", "frutta_secca", 4, "merenda_am", "pezzi", None, "pezzo"),
    ("Frutta secca mista", "frutta_secca", 100, "merenda_am", None, None, "porzione"),
    ("Datteri", "frutta_secca", 23, "merenda", "pezzi", None, "pezzo"),
    ("Fichi secchi", "frutta_secca", 50, "merenda", "pezzi", None, "pezzo"),
    ("Pasta", "carboidrati", 380, "pranzo", "sugo,condimento", None, "porzione", "lavoro"),
    ("Pasta alle verdure", "carboidrati", 400, "pranzo", "sugo,condimento", None, "porzione", "weekend_pranzo"),
    ("Riso", "carboidrati", 350, "pranzo", "sugo,condimento", None, "porzione", "lavoro"),
    ("Insalata di pollo", "proteine", 380, "pranzo", "olio,con_pane", None, "porzione", "lavoro"),
    ("Insalata di riso", "carboidrati", 420, "pranzo", "condimento,olio", None, "porzione", "lavoro"),
    ("Panino affettati", "carboidrati", 450, "pranzo", None, None, "porzione", "lavoro"),
    ("Ceci", "proteine", 290, "pranzo", "olio,con_pane", None, "porzione", "lavoro"),
    ("Fagioli", "proteine", 300, "pranzo", "olio,con_pane", None, "porzione", "lavoro"),
    ("Pizza", "carboidrati", 700, "pranzo", "pizza", None, "porzione", "lavoro"),
    ("Pizza e patatine", "carboidrati", 920, "cena", None, None, "porzione", "weekend"),
    ("Hamburger di vitello", "proteine", 210, "pranzo", "pezzi", "casa", "pezzo", "lavoro"),
    ("Hamburger fast food", "proteine", 680, "cena", None, None, "porzione", "weekend"),
    ("Wurstel e patatine", "proteine", 750, "cena", None, None, "porzione", "weekend"),
    ("Patatine", "carboidrati", 380, "cena", None, None, "porzione", "weekend"),
    ("Pane", "pane", 80, "pranzo", "fetta", None, "fetta", "lavoro"),
    ("Pollo", "proteine", 220, "pranzo", "cottura,con_pane", None, "porzione"),
    ("Manzo", "proteine", 280, "cena", "cottura", None, "porzione"),
    ("Pesce", "proteine", 200, "cena", "cottura,con_pane", None, "porzione"),
    ("Uova", "proteine", 160, "colazione", "cottura,con_pane", None, "porzione"),
    ("Affettati", "proteine", 180, "cena", "con_pane", None, "porzione"),
    ("Carne", "proteine", 320, "cena", "cottura,con_pane", None, "porzione", "cena"),
    ("Pastina", "carboidrati", 240, "cena", "sugo,condimento", None, "porzione", "cena"),
    ("Vellutata", "verdure", 190, "cena", None, None, "porzione", "cena"),
    ("Scamorza", "latticini", 280, "cena", "con_pane", None, "porzione", "cena"),
    ("Patate e peperoni", "verdure", 260, "cena", "olio", None, "porzione", "cena"),
    ("Insalata", "verdure", 40, "cena", "olio,con_pane", None, "porzione", "contorno"),
    ("Patate", "verdure", 180, "cena", "olio", None, "porzione", "contorno"),
    ("Verdure cotte", "verdure", 70, "cena", "olio,con_pane", None, "porzione", "contorno"),
    ("Minestra", "verdure", 150, "cena", "condimento", None, "porzione", "cena"),
    ("Formaggio", "latticini", 90, "cena", "pezzi,con_pane", None, "pezzo", "cena"),
    ("Parmigiano", "latticini", 80, "cena", "pezzi", None, "pezzo", "cena"),
    ("Gorgonzola", "latticini", 95, "cena", "pezzi", None, "pezzo", "cena"),
    ("Asiago", "latticini", 85, "cena", "pezzi", None, "pezzo", "cena"),
    ("Olio extra", "grassi", 90, "pranzo", None, None, "porzione"),
    ("Gelato", "dolci", 220, "merenda", None, None, "porzione"),
    ("Frutta mista", "frutta", 90, "merenda_am", "pezzi", None, "pezzo"),
    ("Biscotti", "dolci", 45, "colazione", "pezzi", None, "pezzo"),
    ("Cioccolato", "dolci", 55, "merenda", "pezzi", None, "pezzo"),
    ("Acqua", "bevande", 0, "pranzo", None, None, "tazza"),
    ("Vino", "bevande", 85, "cena", "drink", None, "tazza"),
    ("Birra", "bevande", 40, "cena", "drink", None, "tazza"),
    ("Coca-Cola", "bevande", 42, "cena", "drink", None, "tazza"),
    ("Coca-Cola Zero", "bevande", 1, "cena", "drink", None, "tazza"),
    ("Fanta", "bevande", 39, "cena", "drink", None, "tazza"),
    ("Spritz", "bevande", 110, "cena", "drink", None, "tazza"),
    ("Prosecco", "bevande", 70, "cena", "drink", None, "tazza"),
    ("Spremuta", "frutta", 45, "colazione", "drink", None, "tazza"),
    ("Ristorante", "ristorante", 0, "cena", "ristorante", None, "porzione", "ristorante"),
    ("Antipasto affettati", "proteine", 280, "cena", None, None, "porzione", "ristorante"),
    ("Antipasto pesce", "proteine", 220, "cena", None, None, "porzione", "ristorante"),
    ("Antipasto formaggi", "latticini", 290, "cena", None, None, "porzione", "ristorante"),
    ("Antipasto verdure", "verdure", 140, "cena", None, None, "porzione", "ristorante"),
    ("Dolce ristorante", "dolci", 360, "cena", None, None, "porzione", "ristorante"),
]

COFFEE_KCAL = {"corto": 3, "medio": 5, "lungo": 8, "macchiato": 18}
# kcal_portion_m delle bevande = kcal per 100 ml. Misure: 0.2 / 0.4 / 0.5 L.
DRINK_LITERS = {"0.2": 0.2, "0.4": 0.4, "0.5": 0.5, "ristorante": 0.15}

PIZZA_LABELS = {
    "bianca": "Bianca",
    "margherita": "Margherita",
    "patate": "Patate",
    "verdure": "Verdure",
    "carne": "Carne",
    "salumi": "Salumi",
    "pesce": "Pesce",
    "diavola": "Diavola",
    "quattro_stagioni": "4 Stagioni",
    "capricciosa": "Capricciosa",
    "tonno": "Tonno",
}
PIZZA_TEGLIA_KCAL = {
    "bianca": 170,
    "margherita": 200,
    "patate": 250,
    "verdure": 190,
    "carne": 270,
    "salumi": 280,
    "pesce": 230,
}
PIZZA_PIATTO_KCAL = {
    "margherita": 720,
    "diavola": 850,
    "quattro_stagioni": 900,
    "capricciosa": 940,
    "verdure": 760,
    "tonno": 820,
}
PIZZA_TO_PLATE = {
    "margherita": "formaggio",
    "patate": "verdure",
    "verdure": "verdure",
    "carne": "carne",
    "salumi": "affettati",
    "pesce": "pesce",
    "diavola": "carne",
    "quattro_stagioni": "carne",
    "capricciosa": "carne",
    "tonno": "pesce",
}

DRINK_KINDS = {
    "bicchiere": ("Bicchiere", 200),
    "bottiglietta": ("Bottiglietta", 500),
    "thermos": ("Thermos", 400),
    "bottiglia": ("Bottiglia 1 L", 1000),
}
DRINK_TARGET_ML = 2000

CONDIMENTO_LABELS = {
    "carne": "Carne",
    "pesce": "Pesce",
    "uova": "Uova",
    "verdure": "Verdure",
    "legumi": "Legumi",
    "formaggio": "Formaggio",
    "pomodoro": "Sugo semplice",
    "affettati": "Affettati",
}
# Delta rispetto a pasta/riso con sugo pomodoro normale (già nel base).
CONDIMENTO_KCAL = {
    "pomodoro": 0,
    "verdure": 25,
    "legumi": 70,
    "uova": 90,
    "formaggio": 80,
    "carne": 130,
    "pesce": 100,
}
SUGO_KCAL = {"scarso": -60, "normale": 0, "abbondante": 80}

# Se il piatto è già proteina/verdura, il mix si capisce dal nome.
FOOD_PLATE_KIND = {
    "Pollo": "carne",
    "Manzo": "carne",
    "Carne": "carne",
    "Affettati": "affettati",
    "Panino affettati": "affettati",
    "Antipasto affettati": "affettati",
    "Antipasto pesce": "pesce",
    "Antipasto formaggi": "formaggio",
    "Antipasto verdure": "verdure",
    "Insalata di pollo": "carne",
    "Hamburger": "carne",
    "Hamburger di vitello": "carne",
    "Hamburger fast food": "carne",
    "Wurstel e patatine": "carne",
    "Pesce": "pesce",
    "Uova": "uova",
    "Ceci": "legumi",
    "Fagioli": "legumi",
    "Insalata": "verdure",
    "Insalata di riso": "verdure",
    "Verdure cotte": "verdure",
    "Patate": "verdure",
    "Patate e peperoni": "verdure",
    "Vellutata": "verdure",
    "Pasta alle verdure": "verdure",
    "Formaggio": "formaggio",
    "Parmigiano": "formaggio",
    "Gorgonzola": "formaggio",
    "Asiago": "formaggio",
    "Scamorza": "formaggio",
    "Yogurt": "formaggio",
}


def get_cibo_conn() -> sqlite3.Connection:
    path = cibo_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _food_columns(conn) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(foods)").fetchall()}


def _item_columns(conn) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(meal_items)").fetchall()}


def _ensure_column(conn, table: str, name: str, ddl: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if name not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_cibo_db() -> None:
    conn = get_cibo_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS foods (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                family TEXT NOT NULL,
                kcal_portion_m INTEGER NOT NULL,
                typical_slot TEXT,
                extras TEXT,
                is_active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS meals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                meal_date TEXT NOT NULL,
                slot TEXT NOT NULL,
                notes TEXT,
                UNIQUE(user_id, meal_date, slot)
            );
            CREATE TABLE IF NOT EXISTS meal_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meal_id INTEGER NOT NULL REFERENCES meals(id) ON DELETE CASCADE,
                food_id INTEGER NOT NULL REFERENCES foods(id),
                size TEXT NOT NULL DEFAULT 'M',
                extra_sugo TEXT,
                extra_formaggio INTEGER NOT NULL DEFAULT 0,
                extra_cottura TEXT,
                extra_olio INTEGER NOT NULL DEFAULT 0,
                kcal INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS drinks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                drink_date TEXT NOT NULL,
                kind TEXT NOT NULL,
                qty INTEGER NOT NULL DEFAULT 1,
                ml INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS food_stats (
                user_id INTEGER NOT NULL,
                food_id INTEGER NOT NULL,
                use_count INTEGER NOT NULL DEFAULT 0,
                last_used TEXT,
                PRIMARY KEY (user_id, food_id)
            );
            CREATE TABLE IF NOT EXISTS activity_days (
                user_id INTEGER NOT NULL,
                activity_date TEXT NOT NULL,
                active_kcal INTEGER NOT NULL DEFAULT 0,
                resting_kcal INTEGER NOT NULL DEFAULT 0,
                note TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, activity_date)
            );
            """
        )
        _ensure_column(conn, "foods", "brand", "brand TEXT")
        _ensure_column(conn, "foods", "unit", "unit TEXT DEFAULT 'porzione'")
        _ensure_column(conn, "meal_items", "qty", "qty INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "meal_items", "extra_note", "extra_note TEXT")
        _ensure_column(conn, "meal_items", "condimento", "condimento TEXT")
        _ensure_column(conn, "foods", "context", "context TEXT")
        conn.execute(
            "UPDATE foods SET name = 'Ristorante' WHERE name = 'Cena al ristorante'"
        )
        for row in SEED_FOODS:
            if len(row) == 7:
                name, family, kcal, slot, extras, brand, unit = row
                context = None
            else:
                name, family, kcal, slot, extras, brand, unit, context = row
            existing = conn.execute("SELECT id FROM foods WHERE name = ?", (name,)).fetchone()
            if existing:
                conn.execute(
                    """UPDATE foods SET family=?, kcal_portion_m=?, typical_slot=?, extras=?, brand=?, unit=?, context=?, is_active=1
                       WHERE id=?""",
                    (family, kcal, slot, extras, brand, unit, context, existing["id"]),
                )
            else:
                conn.execute(
                    """INSERT INTO foods (name, family, kcal_portion_m, typical_slot, extras, brand, unit, context)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (name, family, kcal, slot, extras, brand, unit, context),
                )
        conn.execute("UPDATE foods SET is_active=0 WHERE name = ?", ("Hamburger",))
        conn.commit()
    finally:
        conn.close()


def _parse_day(raw: str | None) -> date:
    if raw:
        text = raw.strip()[:10]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return date.today()


def format_day_it(value) -> str:
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def plate_kind(name: str | None, condimento: str | None) -> str | None:
    if condimento:
        if condimento in PIZZA_TO_PLATE:
            return PIZZA_TO_PLATE[condimento]
        if condimento in CONDIMENTO_LABELS:
            return condimento
    return FOOD_PLATE_KIND.get(name or "")


def extra_kcal(
    food_extras: str | None,
    sugo: str | None,
    formaggio: bool,
    cottura: str | None,
    olio: bool,
    condimento: str | None = None,
) -> int:
    extra = 0
    kinds = _kinds(food_extras)
    if "sugo" in kinds:
        extra += SUGO_KCAL.get(sugo or "normale", 0)
    if "condimento" in kinds and condimento in CONDIMENTO_KCAL:
        extra += CONDIMENTO_KCAL[condimento]
    if "olio" in kinds and olio:
        extra += 90
    if formaggio:
        extra += 70
    if "cottura" in kinds and cottura == "padella":
        extra += 80
    return extra


def _kinds(food_extras: str | None) -> list[str]:
    return [k.strip() for k in (food_extras or "").split(",") if k.strip()]


def calc_kcal(
    base_m: int,
    size: str,
    food_extras: str | None,
    sugo=None,
    formaggio=False,
    cottura=None,
    olio=False,
    qty: int = 1,
    extra_note: str | None = None,
    unit: str | None = None,
    condimento: str | None = None,
) -> int:
    kinds = _kinds(food_extras)
    qty = max(1, int(qty or 1))
    if "coffee" in kinds:
        return COFFEE_KCAL.get(extra_note or "medio", 5) * qty
    if "drink" in kinds:
        liters = DRINK_LITERS.get(str(extra_note or "0.4"), 0.4)
        return max(0, int(round(int(base_m) * liters * 10)) * qty)
    if "pizza" in kinds:
        if extra_note == "teglia":
            return PIZZA_TEGLIA_KCAL.get(condimento or "margherita", 200) * qty
        return PIZZA_PIATTO_KCAL.get(condimento or "margherita", 720)
    if "pezzi" in kinds or unit == "pezzo":
        return max(0, int(base_m) * qty)
    size = size if size in SIZE_MULT else "M"
    if "fetta" in kinds or unit == "fetta":
        return max(0, int(round(base_m * SIZE_MULT[size])) * qty)
    raw = int(round(base_m * SIZE_MULT[size])) + extra_kcal(
        food_extras, sugo, bool(formaggio), cottura, bool(olio), condimento
    )
    return max(0, raw * qty)


def list_foods(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM foods WHERE is_active = 1 ORDER BY typical_slot, name"
    ).fetchall()
    return [dict(r) for r in rows]


def frequent_foods(conn: sqlite3.Connection, user_id: int, limit: int = 12) -> list[dict]:
    rows = conn.execute(
        """
        SELECT f.*, COALESCE(s.use_count, 0) AS use_count, s.last_used
        FROM foods f
        LEFT JOIN food_stats s ON s.food_id = f.id AND s.user_id = ?
        WHERE f.is_active = 1
        ORDER BY COALESCE(s.use_count, 0) DESC, f.name
        LIMIT ?
        """,
        (user_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def _get_or_create_meal(conn, user_id: int, meal_date: str, slot: str) -> int:
    row = conn.execute(
        "SELECT id FROM meals WHERE user_id = ? AND meal_date = ? AND slot = ?",
        (user_id, meal_date, slot),
    ).fetchone()
    if row:
        return row["id"]
    cur = conn.execute(
        "INSERT INTO meals (user_id, meal_date, slot) VALUES (?, ?, ?)",
        (user_id, meal_date, slot),
    )
    return cur.lastrowid


def add_custom_food(
    name: str,
    kcal: int,
    family: str = "dolci",
    brand: str | None = None,
    unit: str = "pezzo",
    slot: str = "colazione",
) -> dict:
    init_cibo_db()
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "Nome prodotto obbligatorio"}
    try:
        kcal = int(kcal)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Kcal non valida"}
    if kcal < 0 or kcal > 2000:
        return {"ok": False, "error": "Kcal fuori range"}
    extras = "pezzi" if unit in ("pezzo", "pezzi") else ("fetta" if unit == "fetta" else None)
    if unit == "tazza" and "caff" in name.lower():
        extras = "coffee"
    conn = get_cibo_conn()
    try:
        label = f"{name} ({brand})" if brand else name
        existing = conn.execute("SELECT id FROM foods WHERE name = ?", (label,)).fetchone()
        if existing:
            conn.execute(
                """UPDATE foods SET kcal_portion_m=?, family=?, typical_slot=?, extras=?, brand=?, unit=?, is_active=1
                   WHERE id=?""",
                (kcal, family, slot, extras, brand, unit if unit != "pezzi" else "pezzo", existing["id"]),
            )
            conn.commit()
            return {"ok": True, "id": existing["id"], "updated": True}
        cur = conn.execute(
            """INSERT INTO foods (name, family, kcal_portion_m, typical_slot, extras, brand, unit)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (label, family, kcal, slot, extras, brand, unit if unit != "pezzi" else "pezzo"),
        )
        conn.commit()
        return {"ok": True, "id": cur.lastrowid, "updated": False}
    except sqlite3.IntegrityError:
        return {"ok": False, "error": "Prodotto già presente"}
    finally:
        conn.close()


def add_item(
    user_id: int,
    meal_date: str,
    slot: str,
    food_id: int,
    size: str = "M",
    sugo: str | None = None,
    formaggio: bool = False,
    cottura: str | None = None,
    olio: bool = False,
    qty: int = 1,
    extra_note: str | None = None,
    condimento: str | None = None,
) -> dict:
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        food = conn.execute("SELECT * FROM foods WHERE id = ?", (food_id,)).fetchone()
        if not food:
            return {"ok": False, "error": "Piatto non trovato"}
        if slot not in SLOT_ORDER:
            return {"ok": False, "error": "Pasto non valido"}
        unit = food["unit"] if "unit" in food.keys() else "porzione"
        kcal = calc_kcal(
            food["kcal_portion_m"],
            size,
            food["extras"],
            sugo,
            formaggio,
            cottura,
            olio,
            qty=qty,
            extra_note=extra_note,
            unit=unit,
            condimento=condimento,
        )
        meal_id = _get_or_create_meal(conn, user_id, meal_date, slot)
        conn.execute(
            """INSERT INTO meal_items
               (meal_id, food_id, size, extra_sugo, extra_formaggio, extra_cottura, extra_olio, kcal, created_at, qty, extra_note, condimento)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                meal_id,
                food_id,
                size,
                sugo,
                1 if formaggio else 0,
                cottura,
                1 if olio else 0,
                kcal,
                datetime.now().isoformat(timespec="seconds"),
                max(1, int(qty or 1)),
                extra_note,
                condimento if condimento in CONDIMENTO_LABELS or condimento in PIZZA_LABELS else None,
            ),
        )
        conn.execute(
            """INSERT INTO food_stats (user_id, food_id, use_count, last_used)
               VALUES (?, ?, 1, ?)
               ON CONFLICT(user_id, food_id) DO UPDATE SET
                 use_count = use_count + 1,
                 last_used = excluded.last_used""",
            (user_id, food_id, meal_date),
        )
        conn.commit()
        return {"ok": True, "kcal": kcal}
    finally:
        conn.close()


def add_pane_slices(user_id: int, meal_date: str, slot: str, qty: int) -> dict:
    try:
        qty = int(qty or 0)
    except (TypeError, ValueError):
        qty = 0
    if qty <= 0:
        return {"ok": True, "skipped": True}
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        food = conn.execute(
            "SELECT id FROM foods WHERE name = ? AND is_active = 1",
            ("Pane",),
        ).fetchone()
        if not food:
            return {"ok": False, "error": "Pane non in catalogo"}
        food_id = food["id"]
    finally:
        conn.close()
    return add_item(user_id, meal_date, slot, food_id, size="M", qty=qty)


def _food_id_by_name(name: str) -> int | None:
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        row = conn.execute(
            "SELECT id FROM foods WHERE name = ? AND is_active = 1",
            (name,),
        ).fetchone()
        return row["id"] if row else None
    finally:
        conn.close()


def add_restaurant_dinner(user_id: int, meal_date: str, data: dict) -> dict:
    """Menu fuori: ogni portata è una riga, così il mix carne/pesce/affettati resta vero."""
    slot = data.get("slot") or "cena"
    if slot not in SLOT_ORDER:
        slot = "cena"
    total = 0

    def _int(key, default=0):
        try:
            return int(data.get(key) or default)
        except (TypeError, ValueError):
            return default

    def take(name, **kwargs):
        nonlocal total
        fid = _food_id_by_name(name)
        if not fid:
            return {"ok": False, "error": f"Manca {name} nel catalogo"}
        res = add_item(user_id, meal_date, slot, fid, **kwargs)
        if res.get("ok"):
            total += int(res.get("kcal") or 0)
        return res

    antipasto = data.get("antipasto") or "none"
    anti_map = {
        "affettati": "Antipasto affettati",
        "pesce": "Antipasto pesce",
        "formaggi": "Antipasto formaggi",
        "verdure": "Antipasto verdure",
    }
    if antipasto == "misto":
        take("Antipasto affettati", size="S", extra_note="ristorante")
        take("Antipasto pesce", size="S", extra_note="ristorante")
    elif antipasto in anti_map:
        take(anti_map[antipasto], extra_note="ristorante")

    n_primi = min(2, max(0, _int("primi", 0)))
    for i in range(1, n_primi + 1):
        tipo = data.get(f"primo{i}_tipo") or "pasta"
        nome = "Riso" if tipo == "risotto" else "Pasta"
        take(
            nome,
            size="L",
            sugo=data.get(f"primo{i}_sugo") or "normale",
            condimento=data.get(f"primo{i}_condimento") or "pomodoro",
            extra_note=f"{i}° primo",
        )

    secondo = data.get("secondo") or "none"
    secondo_map = {"carne": "Carne", "pesce": "Pesce", "affettati": "Affettati"}
    if secondo in secondo_map:
        take(
            secondo_map[secondo],
            size="L",
            cottura="padella" if secondo == "carne" else "griglia",
            extra_note="secondo",
        )

    contorno = data.get("contorno") or "none"
    if contorno == "verdure":
        take("Verdure cotte", extra_note="ristorante")
    elif contorno == "patate":
        take("Patate", extra_note="ristorante")

    if (data.get("dolce") or "") in ("1", "on", "si", "sì"):
        take("Dolce ristorante", extra_note="ristorante")

    vino = min(8, max(0, _int("vino", 0)))
    if vino:
        take("Vino", qty=vino, extra_note="ristorante")

    pane = min(12, max(0, _int("pane_qty", 0)))
    if pane:
        res = add_pane_slices(user_id, meal_date, slot, pane)
        if res.get("ok") and res.get("kcal"):
            total += int(res["kcal"])

    if total <= 0:
        return {"ok": False, "error": "Segna almeno una portata del menu."}
    return {"ok": True, "kcal": total}


def add_drink(user_id: int, drink_date: str, kind: str, qty: int = 1) -> dict:
    init_cibo_db()
    if kind not in DRINK_KINDS:
        return {"ok": False, "error": "Tipo di bevanda non valido"}
    qty = max(1, int(qty or 1))
    label, unit_ml = DRINK_KINDS[kind]
    ml = unit_ml * qty
    conn = get_cibo_conn()
    try:
        conn.execute(
            """INSERT INTO drinks (user_id, drink_date, kind, qty, ml, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, drink_date, kind, qty, ml, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
        return {"ok": True, "ml": ml, "label": label}
    finally:
        conn.close()


def delete_drink(user_id: int, drink_id: int) -> bool:
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        row = conn.execute(
            "SELECT id FROM drinks WHERE id = ? AND user_id = ?",
            (drink_id, user_id),
        ).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM drinks WHERE id = ?", (drink_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def delete_item(user_id: int, item_id: int) -> bool:
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        row = conn.execute(
            """SELECT mi.id FROM meal_items mi
               JOIN meals m ON m.id = mi.meal_id
               WHERE mi.id = ? AND m.user_id = ?""",
            (item_id, user_id),
        ).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM meal_items WHERE id = ?", (item_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def upsert_activity(
    user_id: int,
    activity_date: str,
    total_kcal: int | None = None,
    active_kcal: int | None = None,
    resting_kcal: int | None = None,
) -> dict:
    try:
        if total_kcal is not None and str(total_kcal).strip() != "":
            burn = max(0, int(total_kcal))
            active_kcal, resting_kcal = 0, burn
        else:
            active_kcal = max(0, int(active_kcal or 0))
            resting_kcal = max(0, int(resting_kcal or 0))
            burn = active_kcal + resting_kcal
    except (TypeError, ValueError):
        return {"ok": False, "error": "Kcal Garmin non valide"}
    if burn > 12000:
        return {"ok": False, "error": "Valore Garmin fuori range"}
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        conn.execute(
            """INSERT INTO activity_days (user_id, activity_date, active_kcal, resting_kcal, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(user_id, activity_date) DO UPDATE SET
                 active_kcal = excluded.active_kcal,
                 resting_kcal = excluded.resting_kcal,
                 updated_at = excluded.updated_at""",
            (
                user_id,
                activity_date,
                active_kcal,
                resting_kcal,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
        burn = int(active_kcal) + int(resting_kcal)
        return {
            "ok": True,
            "burn_kcal": burn,
            "active_kcal": int(active_kcal),
            "resting_kcal": int(resting_kcal),
        }
    finally:
        conn.close()


def copy_yesterday(user_id: int, meal_date: str) -> int:
    init_cibo_db()
    d = _parse_day(meal_date)
    prev = (d - timedelta(days=1)).isoformat()
    conn = get_cibo_conn()
    copied = 0
    try:
        meals = conn.execute(
            "SELECT * FROM meals WHERE user_id = ? AND meal_date = ?",
            (user_id, prev),
        ).fetchall()
        for meal in meals:
            items = conn.execute(
                "SELECT * FROM meal_items WHERE meal_id = ?", (meal["id"],)
            ).fetchall()
            if not items:
                continue
            dest = _get_or_create_meal(conn, user_id, d.isoformat(), meal["slot"])
            for it in items:
                conn.execute(
                    """INSERT INTO meal_items
                       (meal_id, food_id, size, extra_sugo, extra_formaggio, extra_cottura, extra_olio, kcal, created_at, qty, extra_note, condimento)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        dest,
                        it["food_id"],
                        it["size"],
                        it["extra_sugo"],
                        it["extra_formaggio"],
                        it["extra_cottura"],
                        it["extra_olio"],
                        it["kcal"],
                        datetime.now().isoformat(timespec="seconds"),
                        it["qty"] if "qty" in it.keys() else 1,
                        it["extra_note"] if "extra_note" in it.keys() else None,
                        it["condimento"] if "condimento" in it.keys() else None,
                    ),
                )
                copied += 1
        conn.commit()
        return copied
    finally:
        conn.close()


def _dish_hint(it: dict) -> str:
    note = it.get("extra_note") or ""
    skip_note = note in ("ristorante", "secondo", "menu") or "primo" in note
    bits = []
    if note == "teglia":
        bits.append("teglia")
    elif note == "piatto":
        bits.append("piatto")
    elif note in ("0.2", "0.4", "0.5"):
        bits.append(note.replace(".", ",") + " L")
    elif note in ("corto", "medio", "lungo", "macchiato"):
        bits.append(note)
    elif note and not skip_note:
        bits.append(note)
    if it.get("unit") == "fetta":
        bits.append(f"{it.get('qty') or 1} fette")
    label = (it.get("condimento_label") or "").strip()
    name = (it.get("name") or "").lower()
    if label and label.lower() not in name:
        bits.append(label)
    sugo = it.get("extra_sugo")
    if sugo and sugo != "normale":
        bits.append(f"sugo {sugo}")
    if it.get("extra_cottura") == "padella":
        bits.append("padella")
    if it.get("size") == "S":
        bits.append("piccolo")
    return " · ".join(bits)


def _group_cells(items: list[dict]) -> list[dict]:
    grouped: dict[tuple, dict] = {}
    for it in items:
        key = (
            it.get("name"),
            it.get("brand"),
            it.get("extra_note"),
            it.get("condimento"),
            it.get("size"),
            it.get("unit"),
        )
        if key not in grouped:
            grouped[key] = {
                "id": it["id"],
                "name": it.get("name") or "",
                "brand": it.get("brand"),
                "hint": _dish_hint(it),
                "kcal": int(it.get("kcal") or 0),
                "qty": int(it.get("qty") or 1),
                "unit": it.get("unit"),
            }
        else:
            grouped[key]["kcal"] += int(it.get("kcal") or 0)
            grouped[key]["qty"] += int(it.get("qty") or 1)
    return list(grouped.values())


def _meal_matrix(slot: str, dishes: list[dict]) -> list[dict] | None:
    cols = SLOT_MATRIX.get(slot)
    if not cols or not dishes:
        return None
    aliases = SLOT_MATRIX_ALIAS.get(slot, {})
    buckets: dict[str, list] = defaultdict(list)
    drinks: list[dict] = []
    other: list[dict] = []
    known = {fam for fam, _ in cols}
    for it in dishes:
        fam = aliases.get(it.get("family") or "", it.get("family") or "altro")
        if fam in known:
            buckets[fam].append(it)
        elif fam == "bevande":
            drinks.append(it)
        else:
            other.append(it)
    matrix = [
        {"family": fam, "label": title, "wide": False, "cells": _group_cells(buckets.get(fam, []))}
        for fam, title in cols
    ]
    if drinks:
        matrix.append({"family": "altro", "label": "Bevande", "wide": True, "cells": _group_cells(drinks)})
    if other:
        matrix.append({"family": "altro", "label": "Altro", "wide": True, "cells": _group_cells(other)})
    cells_all = [c for col in matrix for c in col["cells"]]
    if len(cells_all) >= 2:
        top = max(c["kcal"] for c in cells_all)
        tied = [c for c in cells_all if c["kcal"] == top]
        if top > 0 and len(tied) < len(cells_all):
            for c in tied:
                c["hot"] = True
    return matrix


def day_log(user_id: int, meal_date: str) -> dict:
    init_cibo_db()
    conn = get_cibo_conn()
    try:
        meals = {k: {"key": k, "label": SLOT_META[k][0], "icon": SLOT_META[k][1], "dishes": [], "kcal": 0} for k in SLOT_ORDER}
        rows = conn.execute(
            """
            SELECT mi.*, f.name, f.family, f.extras AS food_extras, f.brand, f.unit, m.slot
            FROM meal_items mi
            JOIN meals m ON m.id = mi.meal_id
            JOIN foods f ON f.id = mi.food_id
            WHERE m.user_id = ? AND m.meal_date = ?
            ORDER BY mi.id
            """,
            (user_id, meal_date),
        ).fetchall()
        total = 0
        for r in rows:
            item = dict(r)
            kind = plate_kind(item.get("name"), item.get("condimento"))
            raw_cond = item.get("condimento")
            item["condimento_label"] = PIZZA_LABELS.get(raw_cond or "") or CONDIMENTO_LABELS.get(raw_cond or "") or CONDIMENTO_LABELS.get(kind or "", "")
            meals[r["slot"]]["dishes"].append(item)
            meals[r["slot"]]["kcal"] += r["kcal"]
            total += r["kcal"]
        for meal in meals.values():
            meal["matrix"] = _meal_matrix(meal["key"], meal["dishes"])
        foods = list_foods(conn)
        frequent = frequent_foods(conn, user_id)
        by_family: dict[str, list] = defaultdict(list)
        by_slot: dict[str, list] = defaultdict(list)
        branded = []
        for f in foods:
            by_family[f["family"]].append(f)
            if f.get("typical_slot"):
                by_slot[f["typical_slot"]].append(f)
            if f.get("brand"):
                branded.append(f)
        drink_rows = conn.execute(
            """SELECT * FROM drinks WHERE user_id = ? AND drink_date = ? ORDER BY id""",
            (user_id, meal_date),
        ).fetchall()
        drinks = []
        drink_ml = 0
        grouped_drinks: dict[str, dict] = {}
        for d in drink_rows:
            item = dict(d)
            item["label"] = DRINK_KINDS.get(d["kind"], (d["kind"], d["ml"]))[0]
            drinks.append(item)
            drink_ml += d["ml"]
            g = grouped_drinks.get(d["kind"])
            if not g:
                grouped_drinks[d["kind"]] = {
                    "id": d["id"],
                    "kind": d["kind"],
                    "label": item["label"],
                    "qty": int(d["qty"] or 1),
                    "ml": int(d["ml"] or 0),
                }
            else:
                g["qty"] += int(d["qty"] or 1)
                g["ml"] += int(d["ml"] or 0)
                g["id"] = d["id"]
        act = conn.execute(
            """SELECT active_kcal, resting_kcal FROM activity_days
               WHERE user_id = ? AND activity_date = ?""",
            (user_id, meal_date),
        ).fetchone()
        active_kcal = int(act["active_kcal"]) if act else 0
        resting_kcal = int(act["resting_kcal"]) if act else 0
        burn_kcal = active_kcal + resting_kcal
        budget = burn_kcal if burn_kcal > 0 else 2000
        balance = burn_kcal - total if burn_kcal else None
        return {
            "date": meal_date,
            "meals": [meals[k] for k in SLOT_ORDER],
            "total_kcal": total,
            "active_kcal": active_kcal,
            "resting_kcal": resting_kcal,
            "burn_kcal": burn_kcal,
            "has_garmin": burn_kcal > 0,
            "budget_kcal": budget,
            "balance": balance,
            "foods": foods,
            "frequent": frequent,
            "by_family": dict(by_family),
            "by_slot": dict(by_slot),
            "branded": branded,
            "family_labels": FAMILY_LABELS,
            "drinks": drinks,
            "drink_groups": list(grouped_drinks.values()),
            "drink_ml": drink_ml,
            "drink_target": DRINK_TARGET_ML,
            "drink_kinds": [
                {"key": k, "label": lab, "ml": ml} for k, (lab, ml) in DRINK_KINDS.items()
            ],
        }
    finally:
        conn.close()


def _range_bounds(view: str, pivot: date) -> tuple[date, date, str]:
    if view == "week":
        start = pivot - timedelta(days=pivot.weekday())
        end = start + timedelta(days=6)
        label = f"Settimana {start.strftime('%d/%m')}–{end.strftime('%d/%m')}"
    elif view == "year":
        start = date(pivot.year, 1, 1)
        end = date(pivot.year, 12, 31)
        label = str(pivot.year)
    else:
        start = pivot.replace(day=1)
        if pivot.month == 12:
            end = date(pivot.year, 12, 31)
        else:
            end = date(pivot.year, pivot.month + 1, 1) - timedelta(days=1)
        months_it = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
        label = f"{months_it[pivot.month - 1].title()} {pivot.year}"
        view = "month"
    return start, end, label


def period_summary(user_id: int, view: str, pivot: date) -> dict:
    init_cibo_db()
    start, end, label = _range_bounds(view, pivot)
    conn = get_cibo_conn()
    try:
        rows = conn.execute(
            """
            SELECT m.meal_date, m.slot, mi.kcal, f.family, f.name, mi.condimento
            FROM meal_items mi
            JOIN meals m ON m.id = mi.meal_id
            JOIN foods f ON f.id = mi.food_id
            WHERE m.user_id = ? AND m.meal_date BETWEEN ? AND ?
            """,
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        days: dict[str, int] = defaultdict(int)
        families: dict[str, int] = defaultdict(int)
        names: dict[str, int] = defaultdict(int)
        plates: dict[str, int] = defaultdict(int)
        slots: dict[str, int] = defaultdict(int)
        total = 0
        for r in rows:
            days[r["meal_date"]] += r["kcal"]
            families[r["family"]] += r["kcal"]
            names[r["name"]] += 1
            slots[r["slot"]] += r["kcal"]
            kind = plate_kind(r["name"], r["condimento"] if "condimento" in r.keys() else None)
            if kind:
                plates[kind] += 1
            total += r["kcal"]
        burns: dict[str, int] = {}
        act_rows = conn.execute(
            """SELECT activity_date, active_kcal, resting_kcal FROM activity_days
               WHERE user_id = ? AND activity_date BETWEEN ? AND ?""",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
        for a in act_rows:
            burns[a["activity_date"]] = int(a["active_kcal"] or 0) + int(a["resting_kcal"] or 0)
        water_by_day: dict[str, int] = defaultdict(int)
        water_kinds: dict[str, int] = defaultdict(int)
        for w in conn.execute(
            """SELECT drink_date, kind, ml FROM drinks
               WHERE user_id = ? AND drink_date BETWEEN ? AND ?""",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall():
            water_by_day[w["drink_date"]] += int(w["ml"] or 0)
            water_kinds[w["kind"]] += int(w["ml"] or 0)
        n_days = max(1, (end - start).days + 1)
        logged_days = len(days)
        avg = int(round(total / logged_days)) if logged_days else 0
        total_burn = sum(burns.values())
        garmin_days = len([v for v in burns.values() if v > 0])
        max_bar = max(list(days.values()) + list(burns.values()) + [1])
        weekdays = "lun mar mer gio ven sab dom".split()
        calendar = []
        cursor = start
        while cursor <= end:
            iso = cursor.isoformat()
            eat = days.get(iso, 0)
            burn = burns.get(iso, 0)
            water = water_by_day.get(iso, 0)
            calendar.append(
                {
                    "date": iso,
                    "date_it": format_day_it(iso),
                    "dow": weekdays[cursor.weekday()],
                    "kcal": eat,
                    "burn": burn,
                    "pct": int(round(100 * eat / max_bar)) if max_bar else 0,
                    "burn_pct": int(round(100 * burn / max_bar)) if max_bar else 0,
                    "balance": (burn - eat) if burn else None,
                    "water_ml": water,
                    "water_pct": min(100, int(round(100 * water / DRINK_TARGET_ML))),
                }
            )
            cursor += timedelta(days=1)
        fam_rows = [
            {
                "key": k,
                "label": FAMILY_LABELS.get(k, k.title()),
                "kcal": v,
                "pct": int(round(100 * v / total)) if total else 0,
            }
            for k, v in sorted(families.items(), key=lambda x: -x[1])
        ]
        plate_rows = [
            {
                "key": k,
                "label": CONDIMENTO_LABELS.get(k, k.title()),
                "count": v,
            }
            for k, v in sorted(plates.items(), key=lambda x: -x[1])
        ]
        max_plate = max([p["count"] for p in plate_rows] + [1])
        for p in plate_rows:
            p["pct"] = int(round(100 * p["count"] / max_plate))
        slot_total = sum(slots.values()) or 1
        slot_rows = [
            {
                "key": k,
                "label": SLOT_META[k][0],
                "icon": SLOT_META[k][1],
                "kcal": slots.get(k, 0),
                "pct": int(round(100 * slots.get(k, 0) / slot_total)),
            }
            for k in SLOT_ORDER
        ]
        day_rows = [
            {"date": d, "date_it": format_day_it(d), "kcal": days[d]}
            for d in sorted(days.keys())
        ]
        suggestions = build_suggestions(families, names, logged_days, view, plates)
        return {
            "view": view,
            "label": label,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "total_kcal": total,
            "avg_kcal": avg,
            "logged_days": logged_days,
            "span_days": n_days,
            "families": fam_rows,
            "plates": plate_rows,
            "slots": slot_rows,
            "days": day_rows,
            "calendar": calendar,
            "burn_kcal": total_burn,
            "garmin_days": garmin_days,
            "balance": (total_burn - total) if total_burn else None,
            "water_ml": sum(water_by_day.values()),
            "water_target": DRINK_TARGET_ML * n_days,
            "water_days": len([v for v in water_by_day.values() if v > 0]),
            "water_hit": len([v for v in water_by_day.values() if v >= DRINK_TARGET_ML]),
            "water_kinds": [
                {"key": k, "label": lab, "ml": water_kinds.get(k, 0)}
                for k, (lab, _ml) in DRINK_KINDS.items()
                if water_kinds.get(k, 0) > 0
            ],
            "suggestions": suggestions,
        }
    finally:
        conn.close()


def build_suggestions(families: dict, names: dict, logged_days: int, view: str, plates: dict | None = None) -> list[str]:
    tips: list[str] = []
    plates = plates or {}
    if logged_days == 0:
        return ["Nessun pasto in questo periodo. Parti da Oggi e tocca i chip."]
    carb = families.get("carboidrati", 0)
    veg = families.get("verdure", 0) + plates.get("verdure", 0)
    prot = families.get("proteine", 0)
    fish = names.get("Pesce", 0) + plates.get("pesce", 0)
    pasta = names.get("Pasta", 0) + names.get("Riso", 0) + names.get("Pizza", 0)
    total = sum(families.values()) or 1
    if veg < 1 and families.get("verdure", 0) / total < 0.08:
        tips.append("Poche verdure: insalata, verdure cotte, o pasta/minestra condite con verdure.")
    if fish == 0 and view in ("week", "month"):
        tips.append("Nessun pesce in questo periodo (né piatto né condimento). Un pasto a settimana basta come spunto.")
    if plates.get("uova", 0) == 0 and names.get("Uova", 0) == 0 and view == "week":
        tips.append("Niente uova questa settimana.")
    if plates.get("carne", 0) >= 5 and plates.get("pesce", 0) == 0 and view == "week":
        tips.append("Tanta carne, zero pesce. Alterna il condimento di pasta o minestra.")
    if pasta >= max(4, logged_days // 2) and view == "week":
        tips.append("Tanta pasta/riso/pizza questa settimana. Alterna con proteine e verdure.")
    if carb / total > 0.45:
        tips.append("I carboidrati pesano oltre il 45% delle kcal. Riduci porzione L o il sugo abbondante.")
    if prot / total < 0.12 and plates.get("carne", 0) + plates.get("pesce", 0) + plates.get("uova", 0) < 2:
        tips.append("Poche proteine (carne, pesce, uova, affettati o condimento).")
    if not tips:
        tips.append("Mix ragionevole. Continua così, senza ossessione sui grammi.")
    return tips[:4]
