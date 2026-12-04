"""Preparations for a shift, separate from equipment checkouts."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from camera_overrides import person_key
from frame_stock import GROUPS, ORIENTATIONS, total as frame_total
from release_v184 import held_camera_count
from return_reminders import MOSCOW


def init_camera_packing(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS camera_packing (
            work_date TEXT NOT NULL, venue TEXT NOT NULL, person_key TEXT NOT NULL,
            person TEXT NOT NULL, item_id INTEGER NOT NULL, scanned_code TEXT NOT NULL,
            PRIMARY KEY(work_date, venue, person_key),
            UNIQUE(work_date, item_id)
        )
    """)


def camera_status(row):
    if row['kind'] != 'equipment' or row['is_archived'] or not held_camera_count(row):
        return 'Товар должен быть действующей камерой'
    if row['needs_repair']:
        return 'Камера в ремонте'
    if row['on_loan']:
        return 'Камера уже выдана'
    if not row['in_stock']:
        return 'Камера не числится на складе'
    return ''


def packing_rows(conn, day):
    return conn.execute("""
        SELECT p.*, i.code, i.name, i.kind, i.is_archived, i.kit_body,
               i.category, i.kit_flash, i.needs_repair,
               EXISTS(SELECT 1 FROM checkouts c WHERE c.item_code=i.code AND c.returned_at IS NULL) AS on_loan,
               EXISTS(SELECT 1 FROM stock s JOIN locations l ON l.id=s.location_id
                      WHERE s.item_code=i.code AND s.quantity>0 AND l.type NOT IN ('site','vessel')) AS in_stock
        FROM camera_packing p LEFT JOIN items i ON i.id=p.item_id AND i.code=p.scanned_code
        WHERE p.work_date=?
        ORDER BY p.venue, p.person
    """, (day,)).fetchall()


def add_packing_to_report(conn, report):
    preparations = {(r['venue'], r['person_key']): r for r in packing_rows(conn, report['date'])}
    for venue in report['venues']:
        for person in venue['deliver']:
            row = preparations.pop((venue['name'], person_key(person['name'])), None)
            if row:
                person['packed_camera'] = {
                    'code': row['scanned_code'], 'model': row['kit_body'] or row['name'] or '',
                    'issue': camera_status(row) if row['code'] else 'Код камеры изменился или она выбыла',
                }
        # Preparations for rows that now have a live checkout do not count as pending.
        for person in venue['held']:
            preparations.pop((venue['name'], person_key(person['name'])), None)
    report['other_preparations'] = [
        {'venue': row['venue'], 'name': row['person'], 'code': row['scanned_code']}
        for row in preparations.values()
    ]
    report['expected_returns'] = expected_camera_returns(conn, report['date'])
    return report


def update_preparation(conn, report, venue, name, code, *, remove):
    day = report['date']
    key = person_key(name)
    identity = (day, venue, key)
    if remove:
        return bool(conn.execute("""
            DELETE FROM camera_packing WHERE work_date=? AND venue=? AND person_key=? AND scanned_code=?
        """, (*identity, code)).rowcount)

    assignment = next((p for v in report['venues'] if v['name'] == venue for p in v['deliver']
                       if person_key(p['name']) == key), None)
    if assignment is None:
        raise HTTPException(409, 'Эта строка больше не относится к списку «Привезти». Обновите сверку.')
    row = conn.execute("""
        SELECT i.*,
               EXISTS(SELECT 1 FROM checkouts c WHERE c.item_code=i.code AND c.returned_at IS NULL) AS on_loan,
               EXISTS(SELECT 1 FROM stock s JOIN locations l ON l.id=s.location_id
                      WHERE s.item_code=i.code AND s.quantity>0 AND l.type NOT IN ('site','vessel')) AS in_stock
        FROM items i WHERE i.code=?
    """, (code,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Код товара не найден на складе')
    issue = camera_status(row)
    if issue:
        raise HTTPException(409, issue)

    for booking in conn.execute("""
        SELECT u.full_name FROM bookings b LEFT JOIN users u ON u.tg_id=b.user_id
        WHERE b.item_code=? AND b.date_from<=? AND b.date_to>=?
    """, (code, day, day)):
        booked_for = person_key(booking['full_name'])
        if not booked_for or (booked_for != key and booked_for.split(' ', 1)[0] != key):
            raise HTTPException(409, 'Камера забронирована другим сотрудником на эту дату')

    existing = conn.execute("""
        SELECT item_id,scanned_code FROM camera_packing WHERE work_date=? AND venue=? AND person_key=?
    """, identity).fetchone()
    if existing:
        if existing['item_id'] == row['id'] and existing['scanned_code'] == code:
            return False
        raise HTTPException(409, 'В этой строке уже собрана камера. Сначала снимите её со сборки.')
    used = conn.execute("""
        SELECT p.venue,p.person FROM camera_packing p
        WHERE work_date=? AND item_id=?
    """, (day, row['id'])).fetchone()
    if used:
        raise HTTPException(409, f"Эта камера уже собрана: {used['venue']} · {used['person']}")
    conn.execute("""
        INSERT INTO camera_packing(work_date,venue,person_key,person,item_id,scanned_code)
        VALUES(?,?,?,?,?,?)
    """, (*identity, assignment['name'], row['id'], row['code']))
    return True


def expected_camera_returns(conn, day):
    result = []
    for row in conn.execute("""
        SELECT i.code,i.name,i.kit_body,i.kit_flash,i.category,c.taken_at,
               COALESCE(NULLIF(trim(c.taken_for),''),u.full_name,'') AS holder
        FROM checkout_return_reminders r
        JOIN checkouts c ON c.id=r.checkout_id
        JOIN items i ON i.code=c.item_code
        LEFT JOIN users u ON u.tg_id=c.user_id
        WHERE r.plan='overnight' AND c.returned_at IS NULL AND i.kind='equipment' AND i.is_archived=0
        ORDER BY c.taken_at,i.code
    """):
        if not held_camera_count(row):
            continue
        try:
            issued = datetime.fromisoformat(row['taken_at'])
        except (TypeError, ValueError):
            continue
        if issued.tzinfo is None:
            issued = issued.replace(tzinfo=timezone.utc)
        intended = issued.astimezone(MOSCOW).date() + timedelta(days=1)
        if intended.isoformat() <= day:
            result.append({'code': row['code'], 'model': row['kit_body'] or row['name'],
                           'name': row['holder'], 'date': intended.isoformat()})
    return result


def supply_attention(conn):
    result = []
    for row in conn.execute("""
        SELECT i.name,i.min_stock,COUNT(s.item_code) AS records,
            SUM(CASE WHEN l.type NOT IN ('site','vessel') THEN s.quantity ELSE 0 END) AS quantity
        FROM items i LEFT JOIN stock s ON s.item_code=i.code
        LEFT JOIN locations l ON l.id=s.location_id
        WHERE i.kind='consumable' AND i.is_archived=0 AND NOT i.quantity_many
        GROUP BY i.id ORDER BY i.name
    """):
        if not row['records']:
            result.append({'name': row['name'], 'quantity': None})
        elif row['min_stock'] > 0 and row['quantity'] <= row['min_stock']:
            result.append({'name': row['name'], 'quantity': row['quantity'], 'minimum': row['min_stock']})

    materials = {
        'vinyl': 'Винил', 'paper46': 'Фотобумага 4×6', 'paper68': 'Фотобумага 6×8',
    }
    for row in conn.execute('SELECT position,boxes,loose,minimum,counted_at FROM material_stock ORDER BY position'):
        units_per_box = 1 if row['position'] == 'vinyl' else 2
        qty = row['boxes'] * units_per_box + row['loose'] if row['counted_at'] else None
        if qty is None or (row['minimum'] is not None and qty < row['minimum']):
            result.append({'name': materials[row['position']], 'quantity': qty, 'minimum': row['minimum'],
                           'unit': 'кор.' if row['position'] == 'vinyl' else 'рул.'})
    for row in conn.execute('SELECT id,boxes,packs,loose,minimum,counted_at FROM frame_stock ORDER BY id'):
        qty = frame_total(row['boxes'], row['packs'], row['loose']) if row['counted_at'] else None
        if qty is None or (row['minimum'] is not None and qty < row['minimum']):
            index = row['id'] - 1
            name = f'Рамки · {GROUPS[index // 2]} · {ORIENTATIONS[index % 2].lower()}'
            result.append({'name': name, 'quantity': qty, 'minimum': row['minimum']})
    return result
