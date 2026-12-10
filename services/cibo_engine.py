"""Cibo — diario alimentare privato (SQLite separato da FiscMoney)."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

CIBO_DB_PATH = Path(__file__).resolve().parent.parent / "cibo.db"

SLOTS = [
    ("colazione", "Colazione", "🌅"),
    ("pranzo", "Pranzo", "☀️"),
    ("merenda", "Merenda", "🍪"),
    ("cena", "Cena", "🌙"),
]
SLOT_ORDER = [s[0] for s in SLOTS]
SLOT_META = {k: (label, icon) for k, label, icon in SLOTS}

SIZE_MULT = {"S": 0.70, "M": 1.00, "L": 1.40}

FAMILY_LABELS = {
    "carboidrati": "Carboidrati",
    "proteine": "Proteine",
    "verdure": "Verdure",
    "frutta": "Frutta",
    "latticini": "Latticini",
    "grassi": "Grassi",
    "dolci": "Dolci",
    "bevande": "Bevande",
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
    ("Plumcake classico", "dolci", 146, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Pangoccioli", "dolci", 178, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Gocciole", "dolci", 47, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Pan di Stelle", "dolci", 49, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Abbracci", "dolci", 40, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Macine", "dolci", 45, "colazione", "pezzi", "Mulino Bianco", "pezzo"),
    ("Mela", "frutta", 80, "colazione", None, None, "porzione"),
    ("Banana", "frutta", 95, "colazione", None, None, "porzione"),
    ("Pasta", "carboidrati", 380, "pranzo", "sugo,condimento", None, "porzione", "lavoro"),
    ("Pasta alle verdure", "carboidrati", 400, "pranzo", "sugo,condimento", None, "porzione", "weekend_pranzo"),
    ("Riso", "carboidrati", 350, "pranzo", "sugo,condimento", None, "porzione", "lavoro"),
    ("Insalata di pollo", "proteine", 380, "pranzo", "olio", None, "porzione", "lavoro"),
    ("Insalata di riso", "carboidrati", 420, "pranzo", "condimento,olio", None, "porzione", "lavoro"),
    ("Panino affettati", "carboidrati", 450, "pranzo", None, None, "porzione", "lavoro"),
    ("Ceci", "proteine", 290, "pranzo", "olio", None, "porzione", "lavoro"),
    ("Fagioli", "proteine", 300, "pranzo", "olio", None, "porzione", "lavoro"),
    ("Pizza", "carboidrati", 700, "pranzo", "condimento", None, "porzione", "lavoro"),
    ("Pizza e patatine", "carboidrati", 920, "cena", None, None, "porzione", "weekend"),
    ("Hamburger", "proteine", 680, "cena", None, None, "porzione", "weekend"),
    ("Wurstel e patatine", "proteine", 750, "cena", None, None, "porzione", "weekend"),
    ("Patatine", "carboidrati", 380, "cena", None, None, "porzione", "weekend"),
    ("Pane", "carboidrati", 160, "pranzo", "fetta", None, "fetta"),
    ("Pollo", "proteine", 220, "pranzo", "cottura", None, "porzione"),
    ("Manzo", "proteine", 280, "cena", "cottura", None, "porzione"),
    ("Pesce", "proteine", 200, "cena", "cottura", None, "porzione"),
    ("Uova", "proteine", 160, "colazione", "cottura", None, "porzione"),
    ("Affettati", "proteine", 180, "cena", None, None, "porzione"),
    ("Carne", "proteine", 320, "cena", "cottura", None, "porzione", "cena"),
    ("Pastina", "carboidrati", 240, "cena", "sugo,condimento", None, "porzione", "cena"),
    ("Vellutata", "verdure", 190, "cena", None, None, "porzione", "cena"),
    ("Scamorza", "latticini", 280, "cena", None, None, "porzione", "cena"),
    ("Patate e peperoni", "verdure", 260, "cena", "olio", None, "porzione", "cena"),
    ("Insalata", "verdure", 40, "cena", "olio", None, "porzione", "contorno"),
    ("Patate", "verdure", 180, "cena", "olio", None, "porzione", "contorno"),
    ("Verdure cotte", "verdure", 70, "cena", "olio", None, "porzione", "contorno"),
    ("Minestra", "verdure", 150, "cena", "condimento", None, "porzione", "cena"),
    ("Formaggio", "latticini", 110, "cena", None, None, "porzione"),
    ("Olio extra", "grassi", 90, "pranzo", None, None, "porzione"),
    ("Gelato", "dolci", 220, "merenda", None, None, "porzione"),
    ("Biscotti", "dolci", 45, "colazione", "pezzi", None, "pezzo"),
    ("Cioccolato", "dolci", 55, "merenda", "pezzi", None, "pezzo"),
    ("Acqua", "bevande", 0, "pranzo", None, None, "tazza"),
    ("Vino", "bevande", 125, "cena", None, None, "tazza"),
    ("Birra", "bevande", 180, "cena", None, None, "tazza"),
    ("Spremuta", "frutta", 90, "colazione", None, None, "tazza"),
]

COFFEE_KCAL = {"corto": 3, "medio": 5, "lungo": 8, "macchiato": 18}

CONDIMENTO_LABELS = {
    "carne": "Carne",
    "pesce": "Pesce",
    "uova": "Uova",
    "verdure": "Verdure",
    "legumi": "Legumi",
    "formaggio": "Formaggio",
    "pomodoro": "Sugo semplice",
}

# Se il piatto è già proteina/verdura, il mix si capisce dal nome.
FOOD_PLATE_KIND = {
    "Pollo": "carne",
    "Manzo": "carne",
    "Carne": "carne",
    "Affettati": "carne",
    "Panino affettati": "carne",
    "Insalata di pollo": "carne",
    "Hamburger": "carne",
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
    "Scamorza": "formaggio",
    "Yogurt": "formaggio",
}


def get_cibo_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(CIBO_DB_PATH)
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
            CREATE TABLE IF NOT EXISTS food_stats (
                user_id INTEGER NOT NULL,
                food_id INTEGER NOT NULL,
                use_count INTEGER NOT NULL DEFAULT 0,
                last_used TEXT,
                PRIMARY KEY (user_id, food_id)
            );
            """
        )
        _ensure_column(conn, "foods", "brand", "brand TEXT")
        _ensure_column(conn, "foods", "unit", "unit TEXT DEFAULT 'porzione'")
        _ensure_column(conn, "meal_items", "qty", "qty INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "meal_items", "extra_note", "extra_note TEXT")
        _ensure_column(conn, "meal_items", "condimento", "condimento TEXT")
        _ensure_column(conn, "foods", "context", "context TEXT")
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
        return condimento
    return FOOD_PLATE_KIND.get(name or "")


def extra_kcal(food_extras: str | None, sugo: str | None, formaggio: bool, cottura: str | None, olio: bool) -> int:
    extra = 0
    kinds = (food_extras or "").split(",")
    if "sugo" in kinds:
        if sugo == "scarso":
            extra -= 60
        elif sugo == "abbondante":
            extra += 80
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
) -> int:
    kinds = _kinds(food_extras)
    qty = max(1, int(qty or 1))
    if "coffee" in kinds:
        return COFFEE_KCAL.get(extra_note or "medio", 5) * qty
    if "pezzi" in kinds or unit == "pezzo":
        return max(0, int(base_m) * qty)
    size = size if size in SIZE_MULT else "M"
    if "fetta" in kinds or unit == "fetta":
        return max(0, int(round(base_m * SIZE_MULT[size])) * qty)
    raw = int(round(base_m * SIZE_MULT[size])) + extra_kcal(
        food_extras, sugo, bool(formaggio), cottura, bool(olio)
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
                condimento if condimento in CONDIMENTO_LABELS else None,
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
            item["condimento_label"] = CONDIMENTO_LABELS.get(kind or "", "")
            meals[r["slot"]]["dishes"].append(item)
            meals[r["slot"]]["kcal"] += r["kcal"]
            total += r["kcal"]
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
        return {
            "date": meal_date,
            "meals": [meals[k] for k in SLOT_ORDER],
            "total_kcal": total,
            "foods": foods,
            "frequent": frequent,
            "by_family": dict(by_family),
            "by_slot": dict(by_slot),
            "branded": branded,
            "family_labels": FAMILY_LABELS,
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
        total = 0
        for r in rows:
            days[r["meal_date"]] += r["kcal"]
            families[r["family"]] += r["kcal"]
            names[r["name"]] += 1
            kind = plate_kind(r["name"], r["condimento"] if "condimento" in r.keys() else None)
            if kind:
                plates[kind] += 1
            total += r["kcal"]
        n_days = max(1, (end - start).days + 1)
        logged_days = len(days)
        avg = int(round(total / logged_days)) if logged_days else 0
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
            "days": day_rows,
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
