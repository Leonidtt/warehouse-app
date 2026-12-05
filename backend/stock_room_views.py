"""Inventory views that leave physical stock and checkout locations intact."""

import re


def normalize_location(value):
    return re.sub(r'[^\w]+', '', str(value or '').casefold().replace('ё', 'е'))


def is_excluded_vessel(name):
    return normalize_location(name).replace('_', '') in ('возвратдолга', 'теплоходвозвратдолга')


DESTINATION_LABELS = {"site": "Площадка", "vessel": "Теплоход"}


def destination_name(kind, name):
    return DESTINATION_LABELS[kind] + " · " + " ".join(str(name or "").split())


def remember_destinations(conn, kind, names):
    existing = {row[0].casefold() for row in conn.execute("SELECT name FROM locations WHERE type=?", (kind,))}
    for name in names:
        if not str(name or "").strip() or (kind == "vessel" and is_excluded_vessel(name)):
            continue
        title = destination_name(kind, name)
        if title.casefold() not in existing:
            conn.execute("INSERT OR IGNORE INTO locations(name,type) VALUES(?,?)", (title, kind))
            existing.add(title.casefold())


def equipment_family(item):
    category = (item["category"] or "").casefold()
    name = re.sub(r"^тест\s*·\s*", "", (item["name"] or "").casefold())
    if re.search(r"ноутбук|лэптоп|макбук|macbook|laptop", category) or re.match(r"(?:ноутбук|лэптоп|макбук|(?:apple\s+)?macbook|(?:lenovo\s+)?thinkpad|(?:dell\s+)?latitude|laptop)\b", name):
        return "laptop"
    if re.search(r"принтер|фотопечать|термосублимац", category) or re.match(r"(?:принтер|фотопринтер|dnp|hiti|mitsubishi)\b", name):
        return "printer"
    return None


def movement_scope(item):
    if item["kind"] == "equipment":
        return "equipment" if equipment_family(item) else None
    material = r"^(?:фото\s*бумаг\w*|бумаг\w*|фото\s*рамк\w*|рамк\w*|винил\w*)\b"
    category = (item["category"] or "").strip().casefold()
    name = re.sub(r"^тест\s*·\s*", "", (item["name"] or "").strip().casefold())
    return "warehouse" if re.match(material, category) or re.match(material, name) else "any"


def ensure_equipment_location(conn):
    for row in conn.execute('SELECT id,name FROM locations ORDER BY id'):
        if normalize_location(row['name']) == 'техника':
            return row['id']
    return conn.execute("INSERT INTO locations(name,type) VALUES('Техника','storage')").lastrowid


def list_stock_rooms(conn):
    rows = [dict(row) for row in conn.execute("""
        SELECT l.id, l.name, l.type,
            COALESCE(SUM(CASE WHEN i.kind='equipment' THEN s.quantity ELSE 0 END),0) AS equipment_count,
            COALESCE(SUM(CASE WHEN i.kind='consumable' THEN s.quantity ELSE 0 END),0) AS consumable_count
        FROM locations l LEFT JOIN stock s ON s.location_id=l.id AND s.quantity>0
        LEFT JOIN items i ON i.code=s.item_code AND i.is_archived=0
        GROUP BY l.id,l.name,l.type ORDER BY l.id
    """)]
    equipment_count = sum(row["equipment_count"] for row in rows if row["type"] not in DESTINATION_LABELS)
    result = []
    for row in rows:
        if row["type"] == "vessel" and is_excluded_vessel(row["name"]):
            continue
        name = normalize_location(row["name"])
        if name == "техника":
            row.update(equipment_count=equipment_count, consumable_count=0, count=equipment_count)
        elif row["type"] in DESTINATION_LABELS:
            row["count"] = row["equipment_count"] + row["consumable_count"]
        else:
            row.update(equipment_count=0, count=row["consumable_count"])
        if name not in ("этаж2", "2этаж") or row["count"] > 0:
            result.append(row)
    return result


def stock_room_detail(conn, location_id, *, include_prices):
    location = conn.execute("SELECT name,type FROM locations WHERE id=?", (location_id,)).fetchone()
    if location is None or (location["type"] == "vessel" and is_excluded_vessel(location["name"])):
        return None
    name = location["name"]
    columns = """i.code, i.name, i.kind, i.category, i.serial_number,
                 i.needs_repair, i.budget_tag, i.buyout_status, i.quantity_many"""
    if include_prices:
        columns += ", i.price"
    if normalize_location(name) == "техника":
        # Open checkouts can still reference their original room after consolidation.
        available = conn.execute(f"""
            SELECT {columns}, SUM(s.quantity) AS quantity
            FROM stock s JOIN items i ON i.code=s.item_code JOIN locations l ON l.id=s.location_id
            WHERE l.type NOT IN ('site','vessel') AND s.quantity>0 AND i.kind='equipment' AND i.is_archived=0
            GROUP BY i.code ORDER BY i.name, i.code
        """)
        issued = conn.execute(f"""
            SELECT {columns}, 0 AS quantity,
                COALESCE(NULLIF(TRIM(c.taken_for),''),NULLIF(TRIM(u.full_name),''),'—') AS holder
            FROM checkouts c JOIN items i ON i.code=c.item_code
            LEFT JOIN users u ON u.tg_id=c.user_id
            WHERE c.returned_at IS NULL AND i.kind='equipment' AND i.is_archived=0
            ORDER BY i.name, i.code, c.id
        """)
        items = [dict(row, is_on_hand=False) for row in available]
        items.extend(dict(row, is_on_hand=True) for row in issued)
        return {"location_name": name, "kind": "equipment", "items": items, "out_of_stock": []}

    external = location["type"] in DESTINATION_LABELS
    stock = [dict(row, is_on_hand=False) for row in conn.execute(f"""
        SELECT {columns}, s.quantity
        FROM stock s JOIN items i ON i.code=s.item_code
        WHERE s.location_id=? AND s.quantity>=0 AND (i.kind='consumable' OR ?) AND i.is_archived=0
        ORDER BY i.name, i.code
    """, (location_id, external))]
    return {
        "location_name": name,
        "kind": "mixed" if external else "consumable",
        "items": [row for row in stock if row["quantity"] > 0 or row["quantity_many"]],
        "out_of_stock": [row for row in stock if row["quantity"] == 0 and not row["quantity_many"]],
    }
