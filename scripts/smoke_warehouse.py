"""Exercise Main's HTTP routes using a disposable SQLite database."""

import ast
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill
from PIL import Image, ImageChops, ImageOps
import qrcode


BACKEND = Path(__file__).resolve().parents[1] / "backend"
CODE = "SMOKE-1"


def load_main(data_dir):
    # Preserve the production entry point and migration guard. Redirect /data in
    # this process and seed a fresh database before the guard takes its backup.
    source = BACKEND / "main.py"
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    database_paths = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value == "/data/warehouse.db":
                database_paths.append(node)
            if node.value == "/data" or node.value.startswith("/data/"):
                node.value = str(data_dir) + node.value.removeprefix("/data")
    if len(database_paths) != 1:
        raise RuntimeError("Review the smoke test: Main's database path changed.")

    for index, statement in enumerate(tree.body):
        if ast.unparse(statement) == "prepare_migration(DB_PATH, APP_VERSION)":
            tree.body.insert(index, ast.parse("init_db(DB_PATH)").body[0])
            break
    else:
        raise RuntimeError("Review the smoke test: Main's migration entry point changed.")

    namespace = {"__file__": str(source), "__name__": "warehouse_smoke"}
    configuration = {
        "BOT_TOKEN": "offline-smoke-test",
        "MAIN_ADMIN_ID": "1",
        "RAILWAY_SERVICE_ID": "",
        "RAILWAY_PUBLIC_DOMAIN": "",
    }
    with patch.object(sys, "path", [str(BACKEND), *sys.path]), patch.dict(os.environ, configuration):
        exec(compile(ast.fix_missing_locations(tree), str(source), "exec"), namespace)
    return namespace


class WarehouseSmokeTest(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Smoke test must be offline")))
        self.main = load_main(directory)
        self.database = directory / "warehouse.db"
        # TestClient without a lifespan skips the Telegram background workers.
        self.client = TestClient(self.main["app"])
        self.addCleanup(self.client.close)

    def test_main_and_pwa(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})
        version = self.client.get("/app/version").json()["version"]
        self.assertRegex(version, r"^[0-9a-f]{20}$")
        marker = f'<meta name="warehouse-app-version" content="{version}">'
        release_marker = f'<meta name="warehouse-release-version" content="{self.main["APP_VERSION"]}">'
        document = (BACKEND / "index.html").read_text(encoding="utf-8")
        warehouse_script = re.search(r'src="/warehouse-v18\.js\?v=[^"]+"', document)
        self.assertIsNotNone(warehouse_script)
        for path in ("/", "/pwa/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn(marker, response.text)
            self.assertIn(release_marker, response.text)
            self.assertIn('id="app-update-notice"', response.text)
            self.assertIn('/stock_check.js?v=', response.text)
            self.assertIn('/stock_check.css?v=', response.text)
            self.assertIn(warehouse_script.group(), response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertIn("/pwa/manifest.webmanifest", response.text)
        assets = ("/pwa/manifest.webmanifest", "/pwa/sw.js", "/warehouse-v18.js", "/warehouse-v18.css",
                  "/stock_check.js", "/stock_check.css", "/pwa/jsqr.js")
        for path in assets:
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_niimbot_labels(self):
        session = "label-export-session"
        items = [("KOR-1", "Коробочка для рамок", "consumable"),
                 ("KAM-12", "КЦ-12", "equipment"),
                 ("0007", "7", "equipment"), ("=1+1", "Код как текст", "equipment"),
                 ("тх8", "8", "equipment")]
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO users(tg_id, full_name, role, is_registered) VALUES (1, 'Admin', 'admin', 1)")
            conn.execute("INSERT INTO web_sessions VALUES (?, ?, ?)",
                         (self.main["web_digest"](session), 1, int(time.time()) + 300))
            conn.execute("INSERT INTO users(tg_id, full_name, role, is_registered) VALUES (2, 'Employee', 'employee', 1)")
            conn.execute("INSERT INTO web_sessions VALUES (?, ?, ?)",
                         (self.main["web_digest"]("label-employee-session"), 2, int(time.time()) + 300))
            conn.executemany("INSERT INTO items(code,name,kind) VALUES (?,?,?)", items)
        headers = {"Cookie": f"{self.main['WEB_COOKIE']}={session}", "Origin": "http://testserver"}
        employee = {**headers, "Cookie": f"{self.main['WEB_COOKIE']}=label-employee-session"}
        self.assertEqual(self.client.post("/api/export_labels?format=xlsx",
                         json={"codes":["KAM-12"]}).status_code, 401)
        self.assertEqual(self.client.post("/api/export_labels?format=xlsx",
                         json={"codes":["KAM-12"]}, headers=employee).status_code, 403)
        self.assertEqual(self.client.get("/api/label/KAM-12", headers=employee).status_code, 200)
        response = self.client.post("/api/export_labels?format=xlsx",
                                    json={"codes":[code for code, _, _ in items],"copies":2},headers=headers)
        self.assertEqual(response.status_code, 200, response.text if not response.is_success else "")
        with closing(load_workbook(BytesIO(response.content))) as workbook:
            sheet = workbook.active
            self.assertEqual(list(sheet.values), [("Код","Название","QR")] +
                             [(code, name if kind == "consumable" else None, code)
                              for code, name, kind in items for _ in range(2)])
            self.assertTrue(all(c.number_format == "@" and (c.value is None or c.data_type == "s")
                                for row in sheet.iter_rows(min_row=2) for c in row))
            self.assertEqual(len(sheet._images), 0)

        for dpi in (203,300):
            for code, _, kind in (items[0],items[1],items[4]):
                response = self.client.get("/api/label/"+code,params={"dpi":dpi},headers=headers)
                self.assertEqual(response.status_code,200)
                with Image.open(BytesIO(response.content)) as image:
                    equipment = kind == "equipment"
                    w, h = (50, 30) if equipment else (80, 50)
                    resolution = round(dpi / 2.54) * 2.54
                    self.assertEqual(image.size, (round(w / 25.4 * resolution), round(h / 25.4 * resolution)))
                    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=1)
                    qr.add_data(code)
                    qr.make(fit=True)
                    top = 0 if equipment else round(resolution / 25.4) + round(image.height * .25)
                    qr_height = image.height - top
                    side_limit = qr_height if equipment else min(qr_height, round(image.width * .48))
                    qr.box_size = side_limit // (qr.modules_count + 8)
                    expected = qr.make_image(fill_color='black', back_color='white').convert('RGB')
                    y = top + (qr_height - expected.height) // 2
                    actual = image.crop((0, y, expected.width, y + expected.height))
                    self.assertIsNone(ImageChops.difference(actual, expected).getbbox())
                    if equipment:
                        code_strip = image.crop((expected.width, 0, image.width, image.height))
                        left, top, right, bottom = ImageOps.invert(code_strip.convert('L')).getbbox()
                        self.assertGreater(bottom - top, right - left)
        custom=self.client.get("/api/label/KAM-12",params={"width_mm":40,"height_mm":60},headers=headers)
        self.assertEqual(custom.status_code,200)
        with Image.open(BytesIO(custom.content)) as image:
            self.assertEqual(image.size,(320,480))
        partial = self.client.get("/api/label/KAM-12", params={"width_mm": 30}, headers=headers)
        self.assertEqual(partial.status_code, 200)
        with Image.open(BytesIO(partial.content)) as image:
            self.assertEqual(image.size, (240, 400))
        provisional=self.client.get("/api/label/KAM-12",params={"name":"Другое название","kind":"equipment"},headers=headers)
        self.assertEqual(provisional.status_code,200)
        self.assertEqual(provisional.content, self.client.get("/api/label/KAM-12", headers=headers).content)

        def page_sizes(pdf):
            pages = re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", pdf)
            return [tuple(round(float(edge) * 25.4 / 72, 4) for edge in page) for page in pages]

        pdf=self.client.post("/api/export_labels",json={"codes":["KAM-12","KOR-1"],"copies":2},headers=headers)
        self.assertEqual(pdf.status_code,200)
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.assertEqual(pdf.headers["content-type"],"application/pdf")
        self.assertEqual(page_sizes(pdf.content), [(50, 30)] * 2 + [(80, 50)] * 2)
        batch = self.client.post("/api/v18/batch-labels", json={"codes":["KAM-12","KOR-1"],"dpi":300}, headers=headers)
        self.assertEqual(batch.status_code, 200)
        self.assertEqual(page_sizes(batch.content), [(50, 30), (80, 50)])

    def test_promoting_beta_preserves_inventory(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.executemany("INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)",
                             [(1, 'Admin', 'admin'), (2, 'Employee', 'employee')])
            for token, user in [('promote-admin', 1), ('promote-employee', 2)]:
                conn.execute("INSERT INTO web_sessions VALUES(?,?,?)",
                             (self.main['web_digest'](token), user, int(time.time()) + 1800))
            conn.execute("DELETE FROM locations WHERE name='Техника'")
            conn.executemany("INSERT INTO items(code,name,kind,photo,buyout_status,quantity_many) VALUES(?,?,?,?,?,?)", [
                ('LEGACY-CAM', 'Камера', 'equipment', 'existing-photo', 'Покупатель', 0),
                ('ISSUED-CAM', 'Камера запасная', 'equipment', '', '', 0),
                ('SUPPLY-1', 'Пакеты', 'consumable', '', '', 1),
            ])
            conn.executemany("INSERT INTO stock VALUES(?,?,?)", [('LEGACY-CAM', 2, 1), ('SUPPLY-1', 2, 0)])
            conn.execute("INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_for) VALUES('ISSUED-CAM',2,1,3,'')")
            conn.execute("INSERT INTO bookings(item_code,user_id,date_from,date_to) VALUES('LEGACY-CAM',2,'2026-12-01','2026-12-02')")
            conn.execute("INSERT INTO equipment_buyout_amounts VALUES('LEGACY-CAM',100000,70000)")
            conn.execute("INSERT INTO audit_log(user_id,action,subject) VALUES(1,'Тест','LEGACY-CAM')")
            conn.execute("DELETE FROM warehouse_release_meta WHERE version=?", (self.main['APP_VERSION'],))
            conn.execute("DROP TABLE equipment_buyout_payments")
            protected = ('items','stock','checkouts','bookings','equipment_buyout_amounts','audit_log','users','web_sessions')
            before = {table: conn.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall() for table in protected}

        previous_backups = set(self.database.parent.glob('warehouse_pre_v*.db'))
        promoted = load_main(self.database.parent)
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(before, {table: conn.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                                      for table in protected})
            from delivery_schedule import camera_availability
            conn.row_factory = sqlite3.Row
            self.assertEqual(camera_availability(conn, ['Employee'], preview=True), {'Employee': 1})
        backups = set(self.database.parent.glob('warehouse_pre_v*.db')) - previous_backups
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups.pop())) as backup:
            self.assertEqual(backup.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(before['stock'], backup.execute('SELECT * FROM stock ORDER BY rowid').fetchall())

        with closing(TestClient(promoted['app'])) as client:
            admin = {'Cookie': f"{promoted['WEB_COOKIE']}=promote-admin", 'Origin': 'http://testserver'}
            employee = {**admin, 'Cookie': f"{promoted['WEB_COOKIE']}=promote-employee"}
            rooms = client.get('/api/locations_view', headers=admin).json()
            equipment = next(item for item in rooms if item['name'] == 'Техника')
            detail = client.get(f"/api/room_detail/{equipment['id']}", headers=admin).json()
            self.assertEqual({row['code'] for row in detail['items']}, {'LEGACY-CAM', 'ISSUED-CAM'})
            supplies = client.get('/api/room_detail/2', headers=admin).json()['items']
            self.assertEqual([(row['code'], row['quantity_many']) for row in supplies], [('SUPPLY-1', 1)])
            self.assertTrue(client.get('/api/me', headers=admin).json()['can_view_delivery_schedule'])
            self.assertFalse(client.get('/api/me', headers=employee).json()['can_view_delivery_schedule'])
            self.assertEqual(client.get('/api/delivery-schedule/week?date=2026-11-28', headers=employee).status_code, 403)
            self.assertEqual(client.get('/api/delivery-schedule/week?date=2026-11-28', headers=admin).status_code, 200)
            self.assertEqual(client.get('/api/frames', headers=admin).status_code, 200)
            self.assertEqual(client.get('/api/materials', headers=admin).status_code, 200)
            self.assertEqual(client.get('/api/buyout-sheet', headers=employee).status_code, 403)
            buyout = client.get('/api/buyout-sheet', headers=admin).json()['snapshot']['rows']
            self.assertEqual(buyout[1][-2:], ['1000.00', '700.00'])
            pay = {'amount': '50.00', 'request_id': 'promotion-smoke-repeat'}
            endpoint = '/api/items/LEGACY-CAM/buyout/payments'
            self.assertEqual(client.post(endpoint, json=pay, headers=admin).json()['remaining'], 650)
            self.assertTrue(client.post(endpoint, json=pay, headers=admin).json()['already_saved'])
            detail = client.get('/api/items/LEGACY-CAM', headers=admin).json()
            self.assertEqual(detail['buyout']['remaining'], 650)
            self.assertEqual(len(detail['buyout_payments']), 1)
            self.assertTrue(detail['has_photo'])

    def test_equipment_schedule_counts_cameras_and_reads_selected_google_week(self):
        day = date(2026, 11, 30)
        workbook = Workbook()
        sheet = workbook.active
        for offset in range(7):
            sheet.cell(2, 4 + offset, day + timedelta(days=offset))
        fill = PatternFill('solid', fgColor='FF227788')
        sheet['A4'] = 'Москва'
        sheet['A5'] = 'Площадка'
        sheet['A5'].fill = fill
        sheet['D5'] = 'Смена'
        sheet['A30'] = 'ТХ'
        for row, (name, marker, assignment) in enumerate((
            ('Соколова', 'Ф/н', 'Смена'),
            ('Петрова', 'н', 'Смена'),
            ('Орлова', 'Ф', 'Смена'),
            ('Котова', '', 'Н'),
            ('Николаева', 'Нужна замена', 'Назначение'),
            ('Белова', 'Н', 'Выходной'),
            ('Иванова', 'ФН', 'Смена'),
        ), start=31):
            sheet.cell(row, 1, name)
            sheet.cell(row, 3, marker)
            sheet.cell(row, 4, assignment).fill = fill
        following = workbook.copy_worksheet(sheet)
        following.title = '07.12 - 13.12'
        for offset in range(7):
            following.cell(2, 4 + offset, day + timedelta(days=offset+7))
        following['A31'] = 'Новая смена'
        following['A33'] = 'Орлова Анна'
        sheet['A33'].fill = fill
        sheet['D33'].fill = PatternFill()
        raw = BytesIO()
        workbook.save(raw)

        with self.main['transaction']() as conn:
            conn.executemany('INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)', [
                (1, 'Администратор', 'admin'),
                (2, 'Соколова Анна', 'employee'),
                (3, 'Петрова Мария', 'employee'),
                (4, 'Котова Ирина', 'employee'),
                (5, 'Другой администратор', 'admin'),
            ])
            conn.executemany('INSERT INTO web_sessions(digest,user_id,expires) VALUES(?,?,?)', [
                (self.main['web_digest'](key), uid, int(time.time()) + 600)
                for key, uid in [('schedule-admin', 1), ('schedule-employee', 2), ('schedule-other-admin', 5)]
            ])
            conn.executemany('INSERT INTO items(code,name,category,buyout_status) VALUES(?,?,?,?)', [
                ('CAM', 'Canon', 'Фотоаппараты', ''),
                ('LAP', 'ThinkPad T14', 'Ноутбуки', ''),
                ('RETURNED-LAP', 'MacBook Air', 'Ноутбуки', ''),
                ('SHELF-LAP', 'Dell Latitude', 'Ноутбуки', 'Соколова Анна'),
                ('SHELF-CAM', 'Sony', 'Фотоаппараты', ''),
                ('REPAIR-CAM', 'Nikon', 'Фотоаппараты', ''),
                ('ARCHIVED-CAM', 'Canon', 'Фотоаппараты', ''),
            ])
            conn.execute("UPDATE items SET needs_repair=1 WHERE code='REPAIR-CAM'")
            conn.execute("UPDATE items SET is_archived=1 WHERE code='ARCHIVED-CAM'")
            conn.executemany("INSERT INTO stock(item_code,location_id,quantity) VALUES(?,1,1)", [
                (code,) for code in ('SHELF-LAP', 'SHELF-CAM', 'CAM', 'REPAIR-CAM', 'ARCHIVED-CAM')
            ])
            other_room = conn.execute("INSERT INTO locations(name) VALUES('Вторая полка') RETURNING id").fetchone()[0]
            conn.execute("INSERT INTO stock(item_code,location_id,quantity) VALUES('SHELF-CAM',?,1)", (other_room,))
            conn.execute("INSERT INTO checkouts(item_code,user_id,giver_id,location_id) VALUES('CAM',2,1,1)")
            conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_for)
                VALUES('LAP',1,1,1,'Петрова Мария')""")
            conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,returned_at)
                VALUES('RETURNED-LAP',4,1,1,CURRENT_TIMESTAMP)""")

        upload = {'file': ('schedule.xlsx', raw.getvalue())}
        admin = {'Cookie': f"{self.main['WEB_COOKIE']}=schedule-admin", 'Origin': 'http://testserver'}
        employee = {**admin, 'Cookie': f"{self.main['WEB_COOKIE']}=schedule-employee"}
        path = '/api/delivery-schedule/camera-preview'
        data = {'day': day.isoformat()}
        self.assertEqual(self.client.post(path, headers=employee, data=data, files=upload).status_code, 403)
        response = self.client.post(path, headers=admin, data=data, files=upload)
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        publication = '/api/delivery-schedule/camera-publication'
        other_admin = {**admin, 'Cookie': f"{self.main['WEB_COOKIE']}=schedule-other-admin"}
        self.assertEqual(self.client.post(path, headers=other_admin, data=data, files=upload).status_code, 403)
        self.assertEqual(self.client.get(publication).status_code, 401)
        self.assertIsNone(self.client.get(publication, headers=employee).json()['report'])
        self.assertEqual(self.client.post(publication, headers=other_admin, json={'review':report['review']}).status_code, 403)
        forged = report['review'].replace(data['day'], '2026-12-05')
        self.assertEqual(self.client.post(publication, headers=admin, json={'review':forged}).status_code, 400)
        published = self.client.post(publication, headers=admin, json={'review':report['review']})
        self.assertEqual(published.status_code, 200, published.text)
        original = published.json()['report']
        self.assertEqual((original['date'],original['deliver'],original['held'],original['shortage']),
                         (day.isoformat(),2,1,1))
        self.assertEqual(self.client.get(publication, headers=employee).json(), {'report':original})
        self.assertEqual(original['venues'][0]['held'], [{'name':'Соколова'}])
        cameras = report['venues'][0]
        self.assertEqual([person['name'] for person in cameras['held']], ['Соколова'])
        self.assertEqual(cameras['held'][0]['camera_codes'], ['CAM'])
        self.assertEqual([person['name'] for person in cameras['deliver']], ['Орлова', 'Иванова'])
        self.assertEqual(report['stock'], 1)
        self.assertNotIn('laptops', report)

        with patch('delivery_schedule.read_google_workbook', return_value=raw.getvalue()) as google:
            google_day = (day + timedelta(days=7)).isoformat()
            remote = self.client.post(path, headers=admin, data={'day': google_day, 'source': 'google'})
            self.assertEqual(remote.status_code, 200, remote.text)
            self.assertEqual(remote.json()['date'], google_day)
            venue = remote.json()['venues'][0]
            self.assertFalse(venue['held'])
            self.assertIn('Новая смена', [person['name'] for person in venue['deliver']])
            self.assertNotIn('laptops', remote.json())
            expected_week = {google_day: (day + timedelta(days=13)).isoformat()}
            week_url = '/api/delivery-schedule/week-preview'
            week = self.client.post(week_url, headers=admin, data={'day': google_day, 'source': 'google'})
            self.assertEqual(week.json()['weeks'], expected_week)
            self.assertEqual({row['sheet'] for row in week.json()['rows']}, {'07.12 - 13.12'})
            forbidden = self.client.post(path, headers=employee, data={'day': google_day, 'source': 'google'})
            self.assertEqual(forbidden.status_code, 403)
            self.assertEqual(google.call_count, 2)

        packing_path = '/api/delivery-schedule/camera-packing'
        packing = {**data, 'venue': 'Площадка', 'name': 'Орлова', 'code': 'SHELF-CAM'}
        self.assertEqual(self.client.post(packing_path, headers=employee, data=packing, files=upload).status_code, 403)
        packed = self.client.post(packing_path, headers=admin, data=packing, files=upload)
        self.assertEqual(packed.status_code, 200, packed.text)
        self.assertEqual(packed.json()['venues'][0]['deliver'][0]['packed_camera']['code'], 'SHELF-CAM')
        self.assertNotIn('laptops', packed.json())
        packed_again = self.client.post(path, headers=admin, data=data, files=upload).json()
        self.assertEqual(packed_again['held'], report['held'])
        self.assertEqual(packed_again['venues'][0]['deliver'][0]['packed_camera']['code'], 'SHELF-CAM')
        duplicate = self.client.post(packing_path, headers=admin, data={**packing, 'name': 'Иванова'}, files=upload)
        self.assertEqual(duplicate.status_code, 409)
        removed = self.client.post(packing_path, headers=admin, data={**packing, 'remove': True}, files=upload)
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertNotIn('packed_camera', removed.json()['venues'][0]['deliver'][0])
        self.assertEqual(self.client.get('/api/delivery-schedule/shift-attention', params=data, headers=admin).status_code, 200)

        rules = '/api/delivery-schedule/camera-always-held'
        self.assertEqual(self.client.get(rules, headers=employee).status_code, 403)
        for method in ('POST', 'DELETE'):
            denied = self.client.request(method, rules, headers=employee, json={'name': 'Орлова'})
            self.assertEqual(denied.status_code, 403)
        for name, names in [
            ('  Орлова  ', ['Орлова']),
            ('орлова', ['Орлова']),
            ('Иванова', ['Иванова', 'Орлова']),
        ]:
            saved = self.client.post(rules, headers=admin, json={'name': name})
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()['names'], names)
        self.assertEqual(self.client.get(rules, headers=admin).json()['names'], ['Иванова', 'Орлова'])

        updated = self.client.post(path, headers=admin, data=data, files=upload).json()
        self.assertEqual((updated['held'], updated['deliver'], updated['stock']), (3, 0, report['stock']))
        held = {person['name']: person for person in updated['venues'][0]['held']}
        self.assertEqual(held['Соколова']['camera_codes'], ['CAM'])
        self.assertNotIn('camera_codes', held['Орлова'])
        self.assertNotIn('suggested_camera', held['Иванова'])

        correction_path = '/api/delivery-schedule/camera-correction'
        one_day = self.client.post(correction_path, headers=admin, files=upload,
                                   data={**data, 'name': 'Орлова', 'action': 'delivery'})
        self.assertEqual(one_day.status_code, 200, one_day.text)
        self.assertEqual([p['name'] for p in one_day.json()['venues'][0]['deliver']], ['Орлова'])
        with patch('delivery_schedule.read_google_workbook', return_value=raw.getvalue()):
            query = {'day': google_day, 'source': 'google'}
            other_date = self.client.post(path, headers=admin, data=query).json()
            self.assertEqual({p['name'] for p in other_date['venues'][0]['held']}, {'Орлова Анна', 'Иванова'})
            absent = self.client.post(path, headers=admin, data={**query, 'day': (day + timedelta(days=8)).isoformat()}).json()
            self.assertEqual((absent['held'], absent['deliver']), (0, 0))
            cleared = self.client.request('DELETE', rules, headers=admin, json={'name': 'орлова'})
            self.assertEqual(cleared.status_code, 200, cleared.text)
            self.assertEqual(cleared.json()['names'], ['Иванова'])
            other_date = self.client.post(path, headers=admin, data=query).json()
            self.assertIn('Орлова Анна', [p['name'] for p in other_date['venues'][0]['deliver']])
        self.client.request('DELETE', rules, headers=admin, json={'name': 'Иванова'}).raise_for_status()

        correction = self.client.post('/api/delivery-schedule/camera-correction', headers=admin, files=upload,
                                      data={**data, 'name': 'Соколова', 'action': 'exclude'})
        self.assertEqual(correction.status_code, 200, correction.text)
        self.assertEqual(correction.json()['held'], 0)
        self.assertEqual(correction.json()['stock'], report['stock'])
        self.assertNotIn('laptops', correction.json())
        self.assertEqual(self.client.get(publication, headers=employee).json(), {'report':original})

        with self.main['transaction']() as conn:
            conn.execute('UPDATE camera_publications SET published_at=?', (int(time.time()) - 47 * 3600,))
        self.assertEqual(self.client.get(publication, headers=employee).json(), {'report':original})
        with self.main['transaction']() as conn:
            conn.execute('UPDATE camera_publications SET published_at=?', (int(time.time()) - 48 * 3600,))
        self.assertIsNone(self.client.get(publication, headers=employee).json()['report'])
        self.client.post(publication, headers=admin, json={'review':correction.json()['review']}).raise_for_status()
        refreshed = self.client.get(publication, headers=employee).json()['report']
        self.assertEqual((refreshed['date'],refreshed['held']), (day.isoformat(),0))
        with self.main['contextmanager_session']() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM camera_publications').fetchone()[0], 1)

        addition = '/api/delivery-schedule/camera-addition'
        extra = {**data, 'name': ' Дежурная ', 'venue': ' Новая площадка '}
        for headers in (employee, other_admin):
            self.assertEqual(self.client.post(addition, headers=headers, data=extra, files=upload).status_code, 403)
        duplicate = self.client.post(addition, headers=admin, data={**extra, 'name': 'орлова'}, files=upload)
        self.assertEqual(duplicate.status_code, 409)
        with self.main['transaction']() as conn:
            conn.execute("INSERT INTO items(code,name,category) VALUES('EXTRA-CAM','Sony','Фотоаппараты')")
            conn.execute("INSERT INTO checkouts(item_code,user_id,giver_id,location_id) VALUES('EXTRA-CAM',4,1,1)")
        added = self.client.post(addition, headers=admin, data=extra, files=upload)
        self.assertEqual(added.status_code, 200, added.text)
        place = next(row for row in added.json()['venues'] if row['name'] == 'Новая площадка')
        self.assertEqual(place['deliver'], [{'name': 'Дежурная', 'manual': True}])
        retry = self.client.post(addition, headers=admin, data=extra, files=upload).json()
        self.assertEqual(retry['deliver'], added.json()['deliver'])
        held_addition = self.client.post(addition, headers=admin, files=upload,
                                         data={**data, 'name': 'Котова', 'venue': 'площадка'})
        self.assertEqual(held_addition.status_code, 200, held_addition.text)
        original_place = next(row for row in held_addition.json()['venues'] if row['name'] == 'Площадка')
        self.assertIn({'name':'Котова','manual':True,'camera_codes':['EXTRA-CAM']}, original_place['held'])
        expected_additions = [
            {'name':'Дежурная','venue':'Новая площадка'},
            {'name':'Котова','venue':'Площадка'},
        ]
        self.assertEqual(self.client.post(path, headers=admin, data=data, files=upload).json()['additions'],
                         expected_additions)
        with patch('delivery_schedule.read_google_workbook', return_value=raw.getvalue()):
            google_report = self.client.post(path, headers=admin, data={**data, 'source':'google'})
            self.assertEqual(google_report.status_code, 200, google_report.text)
            self.assertEqual(google_report.json()['additions'], expected_additions)
        another_day = self.client.post(path, headers=admin, files=upload,
                                       data={'day':(day+timedelta(days=1)).isoformat()}).json()
        self.assertEqual(another_day['additions'], [])
        self.assertEqual(self.client.get(publication, headers=employee).json()['report'], refreshed)
        published_extra = self.client.post(publication, headers=admin, json={'review':held_addition.json()['review']})
        self.assertEqual(published_extra.status_code, 200, published_extra.text)
        self.assertIn('Новая площадка', [row['name'] for row in published_extra.json()['report']['venues']])
        cleared = self.client.post(addition, headers=admin, data={**extra, 'remove': True}, files=upload)
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertNotIn('Новая площадка', [row['name'] for row in cleared.json()['venues']])
        self.assertEqual(self.client.get(rules, headers=admin).json()['names'], [])

    def test_missing_equipment_notifies_only_owner_and_admin_can_delete_comment(self):
        with self.main['transaction']() as conn:
            conn.executemany('INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)', [
                (1, 'Владелец', 'admin'), (2, 'Проверочный сотрудник', 'employee'),
                (3, 'Другой администратор', 'admin'),
            ])
            conn.executemany('INSERT INTO web_sessions(digest,user_id,expires) VALUES(?,?,?)', [
                (self.main['web_digest'](str(uid)), uid, int(time.time()) + 600)
                for uid in (2, 3)
            ])
            conn.execute("INSERT INTO items(code,name,category) VALUES('CAM','Камера для проверки','Фотоаппараты')")

        def signed_in(uid):
            return {'Cookie': f"{self.main['WEB_COOKIE']}={uid}", 'Origin': 'http://testserver'}

        delivered = []
        def telegram(request):
            self.assertEqual(request.url.host, 'api.telegram.org')
            self.assertTrue(request.url.path.endswith('/sendMessage'))
            delivered.append(json.loads(request.content))
            return httpx.Response(200, json={'ok': True})

        client = httpx.AsyncClient
        with patch.object(httpx, 'AsyncClient',
                          side_effect=lambda **kwargs: client(transport=httpx.MockTransport(telegram), **kwargs)):
            flagged = self.client.post('/api/items/CAM/lost', headers=signed_in(2))
        self.assertTrue(flagged.json()['notification_sent'])
        self.assertEqual(delivered, [{
            'chat_id':1, 'text':'Не нашёл на месте\nКамера для проверки · CAM\nСотрудник: Проверочный сотрудник',
        }])
        with self.main['contextmanager_session']() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM lost_items WHERE item_code='CAM'").fetchone()[0], 1)

        self.client.post('/api/comments', headers=signed_in(2),
                         json={'code':'CAM', 'text':'Проверочный комментарий'}).raise_for_status()
        path = '/api/comments/CAM'
        rows = self.client.get(path, headers=signed_in(2)).json()
        url = f"{path}/{rows[0]['id']}"
        self.assertEqual(self.client.delete(url, headers=signed_in(2)).status_code, 403)
        self.assertEqual(self.client.get(path, headers=signed_in(2)).json(), rows)
        self.client.delete(url, headers=signed_in(3)).raise_for_status()
        self.assertEqual(self.client.get(path, headers=signed_in(2)).json(), [])

    def test_removed_initial_camera_exception_stays_removed_on_restart(self):
        from camera_overrides import list_camera_always_held, remove_camera_always_held

        with patch.dict(os.environ, {'CAMERA_ALWAYS_HELD_INITIAL': '  Кузнецова\n  Павлов  '}):
            restarted = load_main(self.database.parent)
            with restarted['transaction']() as conn:
                self.assertEqual(list_camera_always_held(conn), ['Кузнецова', 'Павлов'])
                self.assertTrue(remove_camera_always_held(conn, 'Кузнецова'))
            restarted = load_main(self.database.parent)
            with restarted['contextmanager_session']() as conn:
                self.assertEqual(list_camera_always_held(conn), ['Павлов'])

    def test_share_camera_report_as_jpeg(self):
        create = '/api/delivery-schedule/camera-share'
        with self.main['transaction']() as conn:
            conn.executemany('INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)', [
                (1, 'Администратор', 'admin'),
                (2, 'Сотрудник', 'employee'),
            ])
            conn.executemany('INSERT INTO web_sessions(digest,user_id,expires) VALUES(?,?,?)', [
                (self.main['web_digest'](key), uid, int(time.time()) + 600)
                for key, uid in [('share-admin', 1), ('share-employee', 2)]
            ])
        admin = {'Cookie': f"{self.main['WEB_COOKIE']}=share-admin", 'Origin': 'http://testserver'}
        employee = {**admin, 'Cookie': f"{self.main['WEB_COOKIE']}=share-employee"}
        image = BytesIO()
        Image.new('RGB', (32, 32), 'blue').save(image, 'JPEG')
        data = {'day': '2026-12-05'}
        upload = {'file': ('schedule.jpg', image.getvalue(), 'image/jpeg')}
        denied = self.client.post(create, headers=employee, data=data, files=upload)
        self.assertEqual(denied.status_code, 403)
        invalid = self.client.post(create, headers=admin, data=data,
                                   files={'file': ('schedule.jpg', b'<html>', 'image/jpeg')})
        self.assertEqual(invalid.status_code, 400)
        saved = self.client.post(create, headers=admin, data=data, files=upload)
        self.assertEqual(saved.status_code, 200, saved.text)
        path = saved.json()['path']
        published = self.client.get(path)
        self.assertEqual(published.status_code, 200, published.text[:40])
        self.assertEqual(published.headers['content-type'], 'image/jpeg')
        self.assertIn('no-store', published.headers['cache-control'])
        self.assertEqual(published.content, image.getvalue())
        with self.main['transaction']() as conn:
            conn.execute('UPDATE camera_report_shares SET expires_at=0')
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_telegram_schedule_workbook_requires_its_registered_admin(self):
        from delivery_schedule import MAX_WORKBOOK_BYTES
        from telegram_app_bot import WEBHOOK_PATH

        with self.main['transaction']() as conn:
            conn.executemany('INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)', [
                (1, 'Администратор', 'admin'),
                (2, 'Другой администратор', 'admin'),
                (3, 'Сотрудник', 'employee'),
            ])
            conn.executemany('INSERT INTO web_sessions(digest,user_id,expires) VALUES(?,?,?)', [
                (self.main['web_digest'](str(uid)), uid, int(time.time()) + 600)
                for uid in (1, 2, 3)
            ])

        def signed_in(uid):
            return {'Cookie': f"{self.main['WEB_COOKIE']}={uid}", 'Origin': 'http://testserver'}

        token = self.main['BOT_TOKEN']
        webhook = {
            'X-Telegram-Bot-Api-Secret-Token':
                hmac.new(token.encode(), b'warehouse-main-telegram-webhook-v1', hashlib.sha256).hexdigest(),
        }
        telegram_requests = []
        workbook = BytesIO()
        Workbook().save(workbook)
        contents = workbook.getvalue()

        def telegram(request):
            self.assertEqual(request.url.host, 'api.telegram.org')
            method = request.url.path.rsplit('/', 1)[-1]
            telegram_requests.append(method)
            if method == 'getMe':
                return httpx.Response(200, json={'ok': True, 'result': {'username': 'warehouse_test_bot'}})
            if method == 'getFile':
                self.assertEqual(json.loads(request.content), {'file_id': 'schedule-file'})
                return httpx.Response(200, json={'ok': True, 'result': {'file_path': 'documents/file_1.xlsx'}})
            if method == 'file_1.xlsx':
                return httpx.Response(200, content=contents)
            raise AssertionError(f'Unexpected Telegram method {method}')

        def message(update_id, uid, *, chat_type='private', **body):
            return {'update_id': update_id, 'message': {
                'chat': {'type': chat_type, 'id': uid},
                'from': {'id': uid}, 'date': int(time.time()), **body,
            }}

        endpoint = '/api/delivery-schedule/telegram-upload'
        async_client = httpx.AsyncClient
        with patch('telegram_schedule.httpx.AsyncClient',
                   side_effect=lambda **kw: async_client(transport=httpx.MockTransport(telegram), **kw)):
            self.assertEqual(self.client.post(endpoint, headers=signed_in(3)).status_code, 403)
            start = self.client.post(endpoint, headers=signed_in(1))
            self.assertEqual(start.json()['url'], 'https://t.me/warehouse_test_bot?start=warehouse_schedule')
            prompt = self.client.post(WEBHOOK_PATH, headers=webhook,
                                      json=message(100, 1, text='/start warehouse_schedule'))
            self.assertIn('Прикрепите файл Excel', prompt.json()['text'])
            document = {'file_id': 'schedule-file', 'file_name': 'График.xlsx', 'file_size': len(contents)}
            upload = message(103, 1, document=document)
            self.assertEqual(self.client.post(WEBHOOK_PATH, json=upload).status_code, 403)
            for other in (message(101, 3, document=document), message(102, 1, chat_type='group', document=document)):
                self.assertEqual(self.client.post(WEBHOOK_PATH, headers=webhook, json=other).json(), {})
            invalid = self.client.post(WEBHOOK_PATH, headers=webhook, json=message(
                104, 1, document={**document, 'file_size': MAX_WORKBOOK_BYTES + 1}))
            self.assertIn('до 8 МБ', invalid.json()['text'])
            reply = self.client.post(WEBHOOK_PATH, headers=webhook, json=upload).json()
            button = reply['reply_markup']['inline_keyboard'][0][0]
            self.assertEqual(button['text'], 'Открыть график')
            self.assertTrue(button['web_app']['url'].endswith('/?schedule_document=103'))
            self.assertEqual(self.client.post(WEBHOOK_PATH, headers=webhook, json=upload).json(), {})

            download = endpoint + '?document=103'
            self.assertEqual(self.client.get(download).status_code, 401)
            self.assertEqual(self.client.get(download, headers=signed_in(2)).status_code, 404)
            self.assertEqual(self.client.get(download, headers=signed_in(3)).status_code, 403)
            result = self.client.get(download, headers=signed_in(1))
            self.assertEqual(result.status_code, 200, result.text if result.status_code != 200 else '')
            self.assertEqual(result.content, contents)
            self.assertEqual(result.headers['X-Workbook-Filename'], '%D0%93%D1%80%D0%B0%D1%84%D0%B8%D0%BA.xlsx')
            self.assertEqual(telegram_requests, ['getMe', 'getFile', 'file_1.xlsx'])

            with self.main['transaction']() as conn:
                conn.execute('UPDATE telegram_schedule_upload SET expires_at=0 WHERE user_id=1')
            self.assertEqual(self.client.get(download, headers=signed_in(1)).status_code, 404)

    def test_personal_history_uses_user_id_and_checkout_participants(self):
        with self.main['transaction']() as conn:
            conn.executemany("INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)", [
                (1, 'Администратор', 'admin'),
                (2, 'Петрова Анна', 'employee'),
                (3, 'Петрова Анна', 'employee'),
            ])
            for user_id in (1, 2):
                conn.execute("INSERT INTO web_sessions(digest,user_id,expires) VALUES(?,?,?)",
                    (self.main['web_digest']('history-'+str(user_id)),user_id,int(time.time())+600))
            conn.executemany("INSERT INTO items(code,name) VALUES(?,?)", [
                ('CAM', 'Камера'), ('LAP', 'Ноутбук'), ('OTHER', 'Другая камера'), ('SOLD', 'Выкупленный товар')
            ])
            conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_at,returned_at,
                    returned_by,taken_for) VALUES('CAM',2,1,1,'2026-12-01 10:00:00','2026-12-03 14:00:00',1,'Петрова Анна')""")
            conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_at,taken_for)
                VALUES('LAP',1,2,1,'2026-12-02 10:00:00','Администратор')""")
            conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_at)
                VALUES('OTHER',3,1,1,'2026-12-04 10:00:00')""")
            closed = conn.execute("""INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_at,
                    returned_at,returned_by) VALUES('SOLD',2,2,1,'2026-12-01 08:00:00','2026-12-03 16:00:00',1)
                    RETURNING id""").fetchone()[0]
            conn.execute("""INSERT INTO checkout_close_reasons(checkout_id,reason,buyer_name)
                VALUES(?,'buyout','Петрова Анна')""", (closed,))
            conn.executemany("""INSERT INTO writeoffs(item_code,quantity,location_id,user_id,created_at)
                VALUES('PAPER',?,1,2,'2026-11-30 10:00:00')""", [(i,) for i in range(1, 42)])

        def signed_in(user_id):
            return {'Cookie': f"{self.main['WEB_COOKIE']}=history-{user_id}"}

        path = '/api/users/2/history'
        self.assertEqual(self.client.get(path, headers=signed_in(2)).status_code, 403)
        self.assertEqual(self.client.get('/api/users/123/history', headers=signed_in(1)).status_code, 404)
        initial = self.client.get(path, headers=signed_in(1))
        self.assertEqual(initial.status_code, 200, initial.text)
        page = initial.json()
        self.assertEqual([(row['operation'], row['item_code']) for row in page['rows'][:5]], [
            ('Выкуплено', 'SOLD'), ('Возврат с рук', 'CAM'), ('Выдал', 'LAP'),
            ('Получил', 'CAM'), ('Получил', 'SOLD'),
        ])
        self.assertEqual(page['rows'][1]['detail'], 'Принял: Администратор')
        self.assertEqual(page['rows'][2]['detail'], 'Кому: Администратор')
        self.assertNotIn('OTHER', [row['item_code'] for row in page['rows']])
        self.assertEqual(page['next_offset'], 40)
        older = self.client.get(path+'?offset=40', headers=signed_in(1)).json()
        self.assertEqual([row['quantity'] for row in older['rows']], [6, 5, 4, 3, 2, 1])
        self.assertIsNone(older['next_offset'])

    def test_registered_staff_can_read_warehouse(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.executemany("INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,?)", [
                (1, 'Admin', 'admin', 1), (2, 'Employee', 'employee', 1),
                (3, 'Boss', 'boss', 1), (4, 'Guest', 'guest', 1),
                (5, 'Pending', 'employee', 0),
            ])
            tokens = dict(admin=1, employee=2, boss=3, guest=4, pending=5)
            conn.executemany("INSERT INTO web_sessions VALUES(?,?,?)", [
                (self.main['web_digest'](token), user, int(time.time()) + 1800)
                for token, user in tokens.items()
            ])
            conn.executemany("INSERT INTO items(code,name,kind,price) VALUES(?,?,?,?)", [
                ('CAM-1', 'Камера', 'equipment', 17000),
                ('PACK-1', 'Пакеты', 'consumable', 200),
                ('EMPTY-1', 'Коробки', 'consumable', 250),
            ])
            conn.executemany("INSERT INTO stock VALUES(?,?,?)", [
                ('CAM-1', 2, 1), ('PACK-1', 2, 7), ('EMPTY-1', 2, 0),
            ])
            equipment = conn.execute("SELECT id FROM locations WHERE name='Техника'").fetchone()[0]

        def headers(token):
            return {'Cookie': f"{self.main['WEB_COOKIE']}={token}", 'Origin': 'http://testserver'}

        frames = {'position': 1, 'kind': 'inventory', 'revision': 0, 'loose': 37}
        materials = {'position': 'vinyl', 'kind': 'inventory', 'revision': 0, 'boxes': 4}
        admin = headers('admin')
        self.assertEqual(self.client.post('/api/frames', headers=admin, json=frames).status_code, 200)
        self.assertEqual(self.client.post('/api/materials', headers=admin, json=materials).status_code, 200)

        equipment_path = f'/api/room_detail/{equipment}'
        paths = ('/api/locations_view', equipment_path, '/api/room_detail/2',
                 '/api/frames', '/api/materials')
        self.assertEqual(self.client.get(equipment_path, headers=admin).json()['items'][0]['price'], 17000)
        self.assertTrue(self.client.get('/api/frames', headers=admin).json()['events'])
        self.assertTrue(self.client.get('/api/materials', headers=admin).json()['events'])

        for token in ('employee', 'boss'):
            with self.subTest(token=token):
                staff = headers(token)
                self.assertTrue(self.client.get('/api/me', headers=staff).json()['can_view_warehouse'])
                for path in paths:
                    self.assertEqual(self.client.get(path, headers=staff).status_code, 200, path)
                camera = self.client.get(equipment_path, headers=staff).json()['items'][0]
                self.assertEqual((camera['code'], camera['quantity']), ('CAM-1', 1))
                self.assertNotIn('price', camera)
                room = self.client.get('/api/room_detail/2', headers=staff).json()
                self.assertEqual([(row['code'], row['quantity']) for row in room['items']], [('PACK-1', 7)])
                self.assertEqual(room['out_of_stock'][0]['code'], 'EMPTY-1')
                self.assertTrue(all('price' not in row for row in room['items'] + room['out_of_stock']))
                self.assertNotIn('price', self.client.get('/api/items/PACK-1', headers=staff).json())
                frame_stock = self.client.get('/api/frames', headers=staff).json()
                self.assertEqual(set(frame_stock), {'rows'})
                self.assertEqual(frame_stock['rows'][0]['total'], 37)
                material_stock = self.client.get('/api/materials', headers=staff).json()
                self.assertEqual(set(material_stock), {'rows'})
                self.assertEqual(next(row for row in material_stock['rows'] if row['position'] == 'vinyl')['boxes'], 4)
                for path, payload in (('/api/frames', frames), ('/api/materials', materials)):
                    self.assertEqual(self.client.post(path, headers=staff, json=payload).status_code, 403, path)

        for token in ('guest', 'pending'):
            with self.subTest(token=token):
                denied = headers(token)
                self.assertFalse(self.client.get('/api/me', headers=denied).json()['can_view_warehouse'])
                for path in paths:
                    self.assertEqual(self.client.get(path, headers=denied).status_code, 403, path)
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 401, path)

    def test_placements_and_equipment_inventory(self):
        with self.main['transaction']() as conn:
            conn.executemany("INSERT INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)", [
                (1, 'Admin', 'admin'), (2, 'Employee', 'employee'),
            ])
            for name, uid in [('placements-admin', 1), ('placements-staff', 2)]:
                conn.execute("INSERT INTO web_sessions VALUES(?,?,?)",
                             (self.main['web_digest'](name), uid, int(time.time()) + 600))
            equipment = conn.execute("SELECT id FROM locations WHERE name='Техника'").fetchone()[0]
            excluded = conn.execute("INSERT INTO locations(name,type) VALUES('Теплоход · Возврат долга','vessel')").lastrowid
            conn.executemany("INSERT INTO items(code,name,kind,category) VALUES(?,?,?,?)", [
                ('MOVE-CAM', 'Камера', 'equipment', 'Фотоаппараты'),
                ('MOVE-LAP', 'Ноутбук', 'equipment', 'Ноутбуки'),
                ('MOVE-PRINT', 'Принтер', 'equipment', 'Принтеры'),
                ('MOVE-PACK', 'Пакеты', 'consumable', ''),
                ('MOVE-PAPER', 'Фотобумага 4×6', 'consumable', ''),
            ])
            conn.executemany("INSERT INTO stock(item_code,location_id,quantity) VALUES(?,2,?)", [
                ('MOVE-CAM', 1), ('MOVE-LAP', 1), ('MOVE-PRINT', 1), ('MOVE-PACK', 7), ('MOVE-PAPER', 3),
            ])

        def signed_in(name):
            return {'Cookie': f"{self.main['WEB_COOKIE']}=placements-{name}", 'Origin': 'http://testserver'}

        admin, employee = signed_in('admin'), signed_in('staff')
        sheet = Mock()
        sheet.title = 'тх мск'
        sheet.get_all_values.return_value = [
            ['Теплоход', 'Дата', 'Возврат долга, руб.', 'Что просят'],
            ['ВОЗВРАТ  ДОЛГА', '2026-12-03', 'Не хватает 3000', 'Нужны пакеты'],
            ['Тестовый рейс', '2026-12-03', 'Не хватает 3000', 'Нужны пакеты'],
        ]
        sheets = Mock()
        sheets.open_by_key.return_value.worksheet.return_value = sheet
        with patch.dict(self.main, {'SPREADSHEET_ID': 'offline-test'}), patch.dict(os.environ, {'GOOGLE_CREDENTIALS_JSON': 'e30='}), \
                patch('google.oauth2.service_account.Credentials.from_service_account_info'), patch('gspread.authorize', return_value=sheets):
            sync = '/api/sync_google'
            params = {'sheet_name': 'тх мск'}
            shown = self.client.get(sync, params=params, headers=employee).json()['data']
            self.assertEqual(shown, [{'Название': 'Тестовый рейс', 'Дата': '2026-12-03', 'Что просят': 'Нужны пакеты'}])
            self.assertFalse(any(room['type'] == 'vessel' for room in self.client.get('/api/locations_view', headers=employee).json()))
            self.assertEqual(self.client.get(sync, params=params, headers=admin).json()['status'], 'ok')
            self.assertEqual(self.client.get(sync, params=params, headers=admin).json()['status'], 'ok')

        rooms = self.client.get('/api/locations_view', headers=employee).json()
        [vessel] = [room['id'] for room in rooms if room['type'] == 'vessel']
        self.assertNotIn(excluded, [room['id'] for room in self.client.get('/api/locations', headers=admin).json()])
        self.assertEqual(self.client.get(f'/api/room_detail/{excluded}', headers=admin).status_code, 404)

        def move(headers, code, source, destination, amount=1):
            return self.client.post('/api/move', headers=headers, json={
                'code': code, 'from_location': source, 'to_location': destination, 'quantity': amount,
            })

        self.assertEqual(move(employee, 'MOVE-PACK', 2, 3, 2).status_code, 200)
        self.assertEqual(move(employee, 'MOVE-PACK', 2, vessel).status_code, 403)
        self.assertEqual(move(admin, 'MOVE-PACK', 2, vessel, 3).status_code, 200)
        self.assertEqual(move(admin, 'MOVE-PAPER', 2, vessel).status_code, 409)
        self.assertEqual(move(admin, 'MOVE-CAM', 2, vessel).status_code, 409)
        self.assertEqual(move(employee, 'MOVE-LAP', 2, vessel).status_code, 403)
        self.assertEqual(move(admin, 'MOVE-LAP', 2, vessel).status_code, 200)
        self.assertEqual(move(admin, 'MOVE-PRINT', 2, vessel).status_code, 200)
        self.assertEqual(move(employee, 'MOVE-PACK', vessel, 2).status_code, 403)
        placed = self.client.get(f'/api/room_detail/{vessel}', headers=employee).json()
        self.assertEqual(placed['kind'], 'mixed')
        self.assertEqual({row['code']: row['quantity'] for row in placed['items']},
                         {'MOVE-LAP': 1, 'MOVE-PRINT': 1, 'MOVE-PACK': 3})
        self.assertNotIn('price', placed['items'][0])

        def checkout(code):
            return self.client.post('/api/checkout', headers=employee, json={'code': code})

        self.assertEqual(checkout('MOVE-LAP').status_code, 409)
        self.assertEqual(move(admin, 'MOVE-PRINT', vessel, equipment).status_code, 200)
        self.assertEqual(checkout('MOVE-PRINT').status_code, 409)
        self.assertEqual(move(admin, 'MOVE-LAP', vessel, equipment).status_code, 200)
        self.assertEqual(checkout('MOVE-LAP').status_code, 200)

        inventory = {'location_id': equipment, 'equipment_only': True,
                     'found': ['MOVE-CAM', 'MOVE-CAM', 'MOVE-LAP', 'UNKNOWN']}
        self.assertEqual(self.client.post('/api/inventory_finish', headers=employee, json=inventory).status_code, 403)
        response = self.client.post('/api/inventory_finish', headers=admin, json=inventory)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result['expected_count'], 2)
        self.assertEqual(result['matched_count'], 1)
        self.assertEqual(result['missing'], ['MOVE-PRINT'])
        self.assertEqual(result['scanned'], ['MOVE-CAM', 'MOVE-LAP', 'UNKNOWN'])
        self.assertEqual({row['code']: row['status'] for row in result['extra_details']},
                         {'MOVE-LAP': 'На руках', 'UNKNOWN': 'Код не найден'})
        with self.main['transaction']() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM lost_items").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT quantity FROM stock WHERE item_code='MOVE-PRINT'").fetchone()[0], 1)

    def test_snapshot_includes_only_buyout_amount_fields(self):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute("INSERT INTO items(code,name,buyout_status) VALUES ('CAM-1','Камера','Получатель')")
            conn.execute("INSERT INTO equipment_buyout_amounts VALUES ('CAM-1',120000,40000)")
            conn.execute("INSERT INTO web_sessions VALUES ('private-session',1,4102444800)")
        token = "offline-snapshot-test-token-only-" + "x" * 16
        endpoint = "/api/internal/warehouse-snapshot"
        with patch.dict(os.environ, {"WAREHOUSE_SNAPSHOT_TOKEN": token}):
            self.assertEqual(self.client.get(endpoint).status_code, 403)
            response = self.client.get(endpoint, headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        snapshot = self.database.with_name("snapshot.db")
        snapshot.write_bytes(response.content)
        with closing(sqlite3.connect(snapshot)) as conn:
            fields = [row[1] for row in conn.execute("PRAGMA table_info(equipment_buyout_amounts)")]
            self.assertEqual(fields, ["item_code", "total_cents", "remaining_cents"])
            self.assertEqual(conn.execute("SELECT * FROM equipment_buyout_amounts").fetchall(),
                             [("CAM-1", 120000, 40000)])
            self.assertFalse(conn.execute("SELECT 1 FROM sqlite_master WHERE name='web_sessions'").fetchone())

    def test_concurrent_checkout_and_retry_of_return(self):
        session = "smoke-session"
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.executemany("INSERT INTO users(tg_id, full_name, is_registered) VALUES (?, ?, 1)",
                             [(2, "Smoke employee"), (3, "Smoke recipient")])
            conn.execute("INSERT INTO web_sessions VALUES (?, ?, ?)",
                         (self.main["web_digest"](session), 2, int(time.time()) + 300))
            conn.execute("INSERT INTO items(code, name) VALUES (?, ?)", (CODE, "Smoke equipment"))
            location = conn.execute("SELECT id FROM locations WHERE type='storage' LIMIT 1").fetchone()[0]
            conn.execute("INSERT INTO stock VALUES (?, ?, 1)", (CODE, location))

        payload = {"code": CODE, "recipient_id": 3}
        self.assertEqual(self.client.post("/api/checkout", json=payload).status_code, 401)
        headers = {"Cookie": f"{self.main['WEB_COOKIE']}={session}", "Origin": "http://testserver"}

        def checkout():
            with closing(TestClient(self.main["app"])) as client:
                return client.post("/api/checkout", json=payload, headers=headers).status_code

        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(checkout) for _ in range(2)]
            self.assertEqual(sorted(attempt.result() for attempt in attempts), [200, 409])

        def stock_and_checkouts():
            with closing(sqlite3.connect(self.database)) as conn:
                stock = conn.execute("SELECT location_id, quantity FROM stock WHERE item_code=?", (CODE,)).fetchall()
                rows = conn.execute("SELECT user_id, giver_id, returned_at IS NOT NULL FROM checkouts WHERE item_code=?",
                                    (CODE,)).fetchall()
                return stock, rows

        self.assertEqual(stock_and_checkouts(), ([], [(3, 2, 0)]))
        self.assertEqual(self.client.post("/api/return", params={"code": CODE}, headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/api/return", params={"code": CODE}, headers=headers).status_code, 400)
        self.assertEqual(stock_and_checkouts(), ([(location, 1)], [(3, 2, 1)]))


if __name__ == "__main__":
    unittest.main()
