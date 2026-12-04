"""Production release guard, compact overview and print layout."""
import io
import os
import sqlite3
import tempfile
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Optional
from contextlib import closing
from functools import lru_cache

import qrcode
from PIL import Image, ImageDraw
from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
from warehouse_v18 import label_font, label_dimensions

MOSCOW = ZoneInfo("Europe/Moscow")


def prepare_migration(path, version="18.2"):
    db = Path(path).resolve()
    if not db.is_file() or not db.stat().st_size:
        raise RuntimeError('Рабочая база отсутствует: запуск отменён')
    with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=15)) as source:
        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'items', 'users', 'locations', 'stock', 'checkouts', 'bookings'}.issubset(tables):
            raise RuntimeError('Рабочая база не соответствует ожидаемой схеме')
        if 'warehouse_release_meta' in tables and source.execute("SELECT 1 FROM warehouse_release_meta WHERE version=?", (version,)).fetchone():
            return
        fd, pending = tempfile.mkstemp(prefix='.warehouse_pre_v182_', suffix='.db', dir=db.parent)
        os.close(fd)
        try:
            with closing(sqlite3.connect(pending)) as dest:
                source.backup(dest)
                if dest.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                    raise RuntimeError('Резервная копия не прошла проверку')
            with open(pending, 'rb') as stream:
                os.fsync(stream.fileno())
            target = db.parent / ('warehouse_pre_v' + version.replace('.','_') + '_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f') + '.db')
            os.replace(pending, target)
            print('Pre-release SQLite snapshot verified:', target.name, flush=True)
        finally:
            if os.path.exists(pending):
                os.unlink(pending)


LABEL_SIZE_MM = {"equipment": (50, 30), "consumable": (80, 50)}


def label_resolution(dpi):
    if dpi not in (203, 300):
        raise HTTPException(400, "Выберите 203 или 300 dpi")
    # Whole dots per centimetre keep the standard PDF page sizes exact.
    return round(dpi / 2.54) * 2.54


def label_size(kind, width_mm=None, height_mm=None):
    default_width, default_height = LABEL_SIZE_MM[kind]
    if (width_mm is None) != (height_mm is None):
        # Older callers overriding one edge used the portrait defaults.
        default_width, default_height = default_height, default_width
    size = (default_width if width_mm is None else width_mm,
            default_height if height_mm is None else height_mm)
    label_dimensions(*size)
    return size


def label_pixels(size_mm, dpi):
    resolution = label_resolution(dpi)
    return tuple(round(edge * resolution / 25.4) for edge in size_mm)


@lru_cache(maxsize=128)
def _font(size):
    return label_font(size)


def _wrap(draw, text, font, width):
    lines = []
    line = ""
    for word in text.split():
        joined = f"{line} {word}".strip()
        if draw.textlength(joined, font=font) <= width:
            line = joined
            continue
        if line:
            lines.append(line)
        if draw.textlength(word, font=font) <= width:
            line = word
            continue
        line = ""
        for char in word:
            if line and draw.textlength(line + char, font=font) > width:
                lines.append(line)
                line = ""
            line += char
    return "\n".join([*lines, line])


def _draw_text(draw, text, area, max_size, max_lines, *, align):
    left, top, width, height = area
    # Prefer a single line when it has room, then wrap longer product names or codes.
    for limit, min_size in ((1, max(8, max_size // 3)), (max_lines, 8)):
        largest = max_size
        fitted = None
        while min_size <= largest:
            size = (min_size + largest) // 2
            font = _font(size)
            value = text if limit == 1 else _wrap(draw, text, font, width)
            spacing = max(1, size // 8)
            bounds = draw.multiline_textbbox(
                (0, 0), value, font=font, spacing=spacing, align=align,
            )
            x0, y0, x1, y1 = bounds
            if value.count("\n") < limit and x1 - x0 <= width and y1 - y0 <= height:
                fitted = value, font, spacing, bounds
                min_size = size + 1
            else:
                largest = size - 1

        if fitted:
            value, font, spacing, (x0, y0, x1, y1) = fitted
            offset = (width - (x1 - x0)) / 2 if align == "center" else 0
            draw.multiline_text(
                (left + offset - x0, top + (height - (y1 - y0)) / 2 - y0),
                value, font=font, spacing=spacing, align=align, fill="black",
            )
            return
    raise HTTPException(400, "Текст не помещается на этикетке. Сократите название или код.")


def label_image(code, name, dpi=203, width_mm=None, height_mm=None, kind="consumable"):
    size = label_size(kind, width_mm, height_mm)
    width, height = label_pixels(size, dpi)
    if width >= height:
        return _landscape_label(code, name, kind, dpi, width, height)
    with _landscape_label(code, name, kind, dpi, height, width) as image:
        return image.transpose(Image.Transpose.ROTATE_90)


def _landscape_label(code, name, kind, dpi, width, height):
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    pad = round(label_resolution(dpi) / 25.4)
    heading = round(height * .25) if kind == "consumable" else 0
    if heading:
        _draw_text(draw, " ".join(str(name).split()), (pad, pad, width - 2 * pad, heading),
                   round(heading * 1.15), 2, align="left")

    top = pad + heading if heading else 0
    bottom_height = height - top
    qr_area = min(bottom_height, round(width * (.48 if heading else .60)))
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=1)
    qr.add_data(str(code))
    qr.make(fit=True)
    qr.box_size = qr_area // (qr.modules_count + 2 * qr.border)
    with qr.make_image(fill_color="black", back_color="white").convert("RGB") as symbol:
        # The four-module quiet zone already provides the QR's outer print margin.
        image.paste(symbol, (0, top + (bottom_height - symbol.height) // 2))
        code_left = symbol.width + pad // 2
    code_width = width - code_left - pad
    code_size = round(height * .40)
    if heading:
        _draw_text(draw, str(code), (code_left, top, code_width, bottom_height),
                   code_size, 4, align="center")
    else:
        with Image.new("RGB", (height - 2 * pad, code_width), "white") as strip:
            _draw_text(ImageDraw.Draw(strip), str(code), (0, 0, *strip.size),
                       code_size, 4, align="center")
            with strip.transpose(Image.Transpose.ROTATE_270) as vertical_code:
                image.paste(vertical_code, (code_left, pad))
    return image


def labels_pdf_bytes(rows, dpi, width_mm=None, height_mm=None, copies=1):
    resolution = label_resolution(dpi)
    if not rows:
        raise HTTPException(400, "Нет товаров для печати")
    if len(rows) * copies > 500:
        raise HTTPException(400, "Выберите до 500 этикеток с учётом копий")
    sizes = {kind: label_pixels(label_size(kind, width_mm, height_mm), dpi)
             for kind in {row["kind"] for row in rows}}
    if copies * sum(sizes[row["kind"]][0] * sizes[row["kind"]][1] for row in rows) > 100_000_000:
        raise HTTPException(400, "Уменьшите число этикеток или разрешение печати")

    images = []
    try:
        for row in rows:
            images.append(label_image(row["code"], row["name"], dpi, width_mm, height_mm, row["kind"]))
        pages = [image for image in images for _ in range(copies)]
        output = io.BytesIO()
        pages[0].save(output, format="PDF", resolution=resolution, save_all=True, append_images=pages[1:])
        output.seek(0)
        return output
    finally:
        for image in images:
            image.close()


def register_release(app, get_user, session):
    directory = Path(__file__).resolve().parent

    @app.get('/release-v182.css', include_in_schema=False)
    def release_css():
        return FileResponse(directory / 'release_v182.css', media_type='text/css', headers={'Cache-Control': 'no-cache'})

    @app.get('/release-v182.js', include_in_schema=False)
    def release_js():
        return FileResponse(directory / 'release_v182.js', media_type='text/javascript', headers={'Cache-Control': 'no-cache'})

    @app.get('/api/v18/overview')
    def overview(x_init_data: Optional[str] = Header(None)):
        user=get_user(x_init_data)
        with session() as conn:
            rows = conn.execute('''SELECT i.code,i.name,i.category,i.kind,i.needs_repair,i.min_stock,i.quantity_many,
                COALESCE(s.qty,0) AS stock,COALESCE(s.placed,0) AS placed,COALESCE(h.qty,0) AS held,COALESCE(m.unit,'шт.') AS unit,
                EXISTS(SELECT 1 FROM bookings b WHERE b.item_code=i.code AND date('now') BETWEEN b.date_from AND b.date_to) AS booked
                FROM items i LEFT JOIN (
                    SELECT st.item_code,SUM(st.quantity) qty,
                        SUM(CASE WHEN l.type IN ('site','vessel') THEN st.quantity ELSE 0 END) placed
                    FROM stock st JOIN locations l ON l.id=st.location_id GROUP BY st.item_code
                ) s ON s.item_code=i.code
                LEFT JOIN (SELECT item_code,COUNT(*) qty FROM checkouts WHERE returned_at IS NULL GROUP BY item_code) h ON h.item_code=i.code
                LEFT JOIN item_metadata m ON m.code=i.code WHERE i.is_archived=0''').fetchall()
            printer_locations = conn.execute("""
                SELECT l.id, l.name, l.type, COALESCE(SUM(CASE WHEN i.code IS NOT NULL
                    THEN s.quantity ELSE 0 END), 0) AS count
                FROM locations l
                LEFT JOIN stock s ON s.location_id=l.id AND s.quantity>0
                LEFT JOIN items i ON i.code=s.item_code AND i.is_archived=0
                    AND i.kind='equipment' AND i.category='Принтеры' AND i.needs_repair=0
                GROUP BY l.id, l.name, l.type
                ORDER BY l.id
            """).fetchall()
            today = datetime.now(MOSCOW).date()
            yesterday = today - timedelta(days=1)
            start, end = (
                datetime.combine(day, time.min, tzinfo=MOSCOW).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                for day in (yesterday, today)
            )
            daily = dict(conn.execute("""
                SELECT
                    (SELECT COUNT(*) FROM checkouts WHERE datetime(taken_at) >= :start AND datetime(taken_at) < :end) AS taken,
                    (SELECT COUNT(*) FROM checkouts WHERE datetime(returned_at) >= :start AND datetime(returned_at) < :end)
                        + (SELECT COALESCE(SUM(quantity), 0) FROM consumable_returns
                           WHERE datetime(created_at) >= :start AND datetime(created_at) < :end) AS returned,
                    (SELECT COALESCE(SUM(quantity), 0) FROM writeoffs
                     WHERE datetime(created_at) >= :start AND datetime(created_at) < :end) AS written_off
            """, {"start": start, "end": end}).fetchone())
        counts = dict(stock=0, working=0, repair=0, total=0)
        cats, booked, low = {}, [], []
        consumables = 0
        for r in rows:
            stock, held = int(r['stock']), int(r['held'])
            if r['kind'] == 'consumable':
                consumables += 1
                available = stock - r['placed']
                if not r['quantity_many'] and r['min_stock'] > 0 and available <= r['min_stock']:
                    low.append(dict(code=r['code'], name=r['name'], stock=available, minimum=r['min_stock'], unit=r['unit']))
                continue
            if r['kind'] != 'equipment':
                continue
            if r['booked']:
                booked.append(r['code'])
            cat = cats.setdefault(r['category'] or 'Без категории', dict(stock=0, working=0, repair=0, total=0))
            for target in (counts, cat):
                target['total'] += stock + held
                if r['needs_repair']:
                    target['repair'] += stock + held
                else:
                    target['stock'] += stock - r['placed']
                    target['working'] += held + r['placed']
        return dict(
            counts=counts,
            categories=[dict(name=name, **values) for name, values in sorted(cats.items())],
            booked=booked,
            low=sorted(low, key=lambda row: row['name'].casefold()),
            daily=dict(date=yesterday.isoformat(), **daily) if user['role']=='admin' else None,
            printer_locations=[dict(row) for row in printer_locations],
            consumables=consumables,
        )

    with session() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS warehouse_release_meta (version TEXT PRIMARY KEY)')
        conn.execute("INSERT OR IGNORE INTO warehouse_release_meta(version) VALUES ('18.2')")
        conn.commit()
