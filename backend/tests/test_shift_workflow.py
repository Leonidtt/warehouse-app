"""Exercise the Beta shift workflow with a disposable warehouse and synthetic Excel."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import date, datetime, time as wall_time, timedelta
from importlib import reload
from io import BytesIO
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from return_reminders import MOSCOW

NAMES = ('Смирнов Илья', 'Орлова Ирина', 'Егоров Максим',
         'Новикова Анна', 'Зайцева Мария', 'Зайцева Лидия')
ADMIN_SESSION = 'synthetic-admin-session'
EMPLOYEE_SESSION = 'synthetic-employee-session'
TODAY = datetime.now(MOSCOW).date()
FIRST_SITE = 'Площадка А'
SECOND_SITE = 'Площадка Б'


def synthetic_workbook(day=TODAY):
    workbook = Workbook()
    sheet = workbook.active
    start = day - timedelta(days=day.weekday())
    for offset in range(7):
        sheet.cell(2, 4 + offset, start + timedelta(days=offset))
    column = 4 + day.weekday()
    sheet['A4'] = 'Москва'
    colors = [PatternFill('solid', fgColor=rgb) for rgb in ('FF5B9BD5', 'FF70AD47')]
    for idx, site in enumerate((FIRST_SITE, SECOND_SITE)):
        sheet.cell(5 + idx, 1, site).fill = colors[idx]
        sheet.cell(5 + idx, column, '14:00')
    sheet['A30'] = 'КЦ'
    for row, name, group in [(31, 'Смирнов', 0), (32, 'Орлова', 0), (33, 'Егоров', 1),
                              (34, 'Новикова', 1), (35, 'Зайцева', 0), (36, 'БезПрофиля', 0)]:
        sheet.cell(row, 1, name)
        sheet.cell(row, 3, 'ф')
        shift = sheet.cell(row, column, '14:00')
        (sheet.cell(row, 1) if name == 'Новикова' else shift).fill = colors[group]
    # A permanent color on a name must not put a person on a date with an empty shift.
    sheet['A37'] = 'ВнеСмены'
    sheet['A37'].fill = colors[0]
    sheet['C37'] = 'ф'
    sheet['A38'] = 'НоутбукТест'
    sheet['C38'] = 'н'
    sheet.cell(38, column, '14:00').fill = colors[0]
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


@contextmanager
def disposable_beta():
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / 'warehouse_beta.db'
        env = {
            'WAREHOUSE_BETA_DB_PATH': str(db), 'BOT_TOKEN': 'offline-beta-test',
            'BETA_ADMIN_ID': '1', 'RAILWAY_SERVICE_ID': '', 'RAILWAY_PUBLIC_DOMAIN': '',
            'DELIVERY_SCHEDULE_BOOTSTRAP_Z64': '', 'DELIVERY_SCHEDULE_VERIFIED_Z64': '',
        }
        with patch.dict(os.environ, env):
            import main_beta
            if main_beta.DB_PATH != str(db):
                reload(main_beta)
            with closing(main_beta.get_conn()) as conn, conn:
                conn.execute('DELETE FROM camera_packing')
                conn.execute('DELETE FROM checkouts')
                conn.executemany('INSERT OR REPLACE INTO users(tg_id,full_name,role,is_registered) VALUES(?,?,?,1)',
                                 [(1, 'Тестовый администратор', 'admin')] +
                                 [(idx, name, 'employee') for idx, name in enumerate(NAMES, 2)])
                conn.executemany('INSERT INTO web_sessions VALUES(?,?,?)',
                                 [(main_beta.web_digest(token), uid, int(time.time()) + 3600)
                                  for token, uid in [(ADMIN_SESSION, 1), (EMPLOYEE_SESSION, 3)]])
                room = conn.execute("SELECT id FROM locations WHERE name='Техника'").fetchone()[0]
                conn.executemany("""
                    INSERT INTO items(code,name,kind,category,kit_body,needs_repair,min_stock)
                    VALUES(?,?,?,?,?,?,?)
                """, [('CAM-HELD', 'Камера смены', 'equipment', 'Камеры', 'Canon', 0, 0),
                      ('CAM-FREE', 'Камера для сборки', 'equipment', 'Камеры', 'Sony', 0, 0),
                      ('CAM-REPAIR', 'Камера в ремонте', 'equipment', 'Камеры', 'Canon', 1, 0),
                      ('CAM-BOOKED', 'Камера в брони', 'equipment', 'Камеры', 'Canon', 0, 0),
                      ('FLASH-TEST', 'Вспышка', 'equipment', 'Вспышки', '', 0, 0),
                      ('PAPER-TEST', 'Тестовая бумага', 'consumable', '', '', 0, 5),
                      ('UNCOUNTED-TEST', 'Непосчитанный расходник', 'consumable', '', '', 0, 2)])
                conn.executemany('INSERT INTO stock VALUES(?,?,?)',
                                 [(code, room, 1) for code in
                                  ('CAM-FREE', 'CAM-REPAIR', 'CAM-BOOKED', 'FLASH-TEST')] +
                                 [('PAPER-TEST', room, 0)])
                conn.execute("INSERT INTO bookings(item_code,user_id,date_from,date_to) VALUES('CAM-BOOKED',4,?,?)",
                             (TODAY.isoformat(), TODAY.isoformat()))
                taken = datetime.combine(TODAY - timedelta(days=1), wall_time(18), MOSCOW).isoformat()
                checkout = conn.execute("""
                    INSERT INTO checkouts(item_code,user_id,giver_id,location_id,taken_at)
                    VALUES('CAM-HELD',2,1,?,?)
                """, (room, taken)).lastrowid
                conn.execute("INSERT INTO checkout_return_reminders(checkout_id,token,retry_at,plan) VALUES(?,?,0,'overnight')",
                             (checkout, 'synthetic-return'))
                conn.execute("UPDATE material_stock SET boxes=2,loose=1,minimum=6,counted_at=? WHERE position='paper46'",
                             (TODAY.isoformat(),))
            yield main_beta, db


class ShiftWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.module, self.db = self.enterContext(disposable_beta())
        self.client = TestClient(self.module.app)
        self.addCleanup(self.client.close)
        self.headers = {'Origin': 'http://testserver', 'Cookie': f'{self.module.WEB_COOKIE}={ADMIN_SESSION}'}
        self.employee = {**self.headers, 'Cookie': f'{self.module.WEB_COOKIE}={EMPLOYEE_SESSION}'}
        self.xlsx = synthetic_workbook()

    def request(self, endpoint, headers=None, **params):
        return self.client.post('/api/delivery-schedule/'+endpoint,
                                data={'day': TODAY.isoformat(), **params},
                                files={'file': ('schedule.xlsx', self.xlsx)},
                                headers=headers or self.headers)

    def pack(self, site=FIRST_SITE, name='Орлова', code='CAM-FREE', **params):
        return self.request('camera-packing', venue=site, name=name, code=code, **params)

    def test_only_admin_can_delete_an_item_comment(self):
        path = '/api/comments/CAM-FREE'
        with self.module.transaction() as conn:
            conn.execute("UPDATE users SET role='admin' WHERE tg_id=4")
            conn.execute("INSERT INTO web_sessions VALUES (?,4,?)",
                         (self.module.web_digest('comment-admin'), int(time.time()) + 600))
        admin = {**self.headers, 'Cookie': f'{self.module.WEB_COOKIE}=comment-admin'}
        self.client.post('/api/comments', headers=self.employee,
                         json={'code':'CAM-FREE', 'text':'Сотрудник оставил комментарий'}).raise_for_status()
        comment = self.client.get(path, headers=self.employee).json()[0]
        comment_id = comment['id']
        self.assertEqual(self.client.delete(f'{path}/{comment_id}', headers=self.employee).status_code, 403)
        self.assertEqual(self.client.delete(f'/api/comments/CAM-HELD/{comment_id}', headers=admin).status_code, 404)
        self.assertEqual(self.client.get(path, headers=self.employee).json(), [comment])
        self.client.delete(f'{path}/{comment_id}', headers=admin).raise_for_status()
        self.assertEqual(self.client.get(path, headers=self.employee).json(), [])
        with self.module.contextmanager_session() as conn:
            log = conn.execute("SELECT user_id,subject FROM audit_log WHERE action='Удалили комментарий'").fetchone()
            self.assertEqual(tuple(log), (4, f'CAM-FREE · {comment_id}'))

    def test_reconciliation_and_admin_policy(self):
        response = self.request('camera-preview')
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        venues = {venue['name']: venue for venue in report['venues']}
        self.assertEqual(report['held'], 1)
        self.assertEqual(report['deliver'], 3)
        self.assertEqual(venues[FIRST_SITE]['held'][0]['camera_codes'], ['CAM-HELD'])
        self.assertIn('Новикова', {person['name'] for person in venues[SECOND_SITE]['deliver']})
        self.assertEqual({person['name'] for person in report['unmatched']}, {'Зайцева', 'БезПрофиля', 'ВнеСмены'})
        self.assertEqual(report['expected_returns'][0]['date'], TODAY.isoformat())
        self.assertEqual(self.pack(headers=self.employee).status_code, 403)
        self.assertEqual(self.request('camera-preview', self.employee).status_code, 403)
        self.assertEqual(self.client.get('/api/delivery-schedule/shift-attention',
                                        params={'day': TODAY.isoformat()}, headers=self.employee).status_code, 403)
        correction = self.request('camera-correction', name='БезПрофиля', action='delivery')
        self.assertEqual(correction.status_code, 200, correction.text)
        self.assertEqual(correction.json()['deliver'], 4)

    def test_permanent_camera_exclusions_and_google_schedule_are_read_only(self):
        path = '/api/delivery-schedule/camera-exclusions'
        self.assertEqual(self.client.post(path, headers=self.employee, json={'name':'Орлова'}).status_code, 403)
        response = self.client.post(path, headers=self.headers, json={'name':'Орлова'})
        self.assertEqual(response.json(), {'names':['Орлова']})
        with patch('delivery_schedule.read_google_workbook', return_value=self.xlsx), patch.dict(
                os.environ, {'BETA_SCHEDULE_SPREADSHEET_ID':'fake-test-spreadsheet-ID'}):
            self.assertTrue(self.client.get('/api/me', headers=self.headers).json()['has_google_schedule'])
            request = {'day':TODAY.isoformat(), 'source':'google'}
            self.assertEqual(self.client.post('/api/delivery-schedule/camera-preview', data=request,
                                              headers=self.employee).status_code, 403)
            report = self.client.post('/api/delivery-schedule/camera-preview', data=request,
                                      headers=self.headers).raise_for_status().json()
            self.assertTrue(any(row['name']=='Орлова' and row['permanent'] for row in report['excluded']))
            self.assertFalse(any(person['name']=='Орлова' for venue in report['venues']
                                 for status in ('deliver','held') for person in venue[status]))
            week = self.client.post('/api/delivery-schedule/week-preview', data=request,
                                    headers=self.headers).raise_for_status().json()
            self.assertTrue(any(row['person']=='Орлова' for row in week['rows']))
        self.assertEqual(self.client.request('DELETE', path, headers=self.headers,
                                             json={'name':'Орлова'}).json(), {'names':[]})

    def test_personal_history_in_beta_requires_admin(self):
        path = '/api/users/2/history'
        self.assertEqual(self.client.get(path, headers=self.employee).status_code, 403)
        data = self.client.get(path, headers=self.headers).raise_for_status().json()
        self.assertTrue(any(row['item_code']=='CAM-HELD' and row['operation']=='Получил' for row in data['rows']))

    def test_booking_override_requires_three_attempts_and_keeps_booking(self):
        path = '/api/checkout'
        payload = {'code':'CAM-BOOKED', 'taken_for':'Проверка Гостя'}
        with self.module.contextmanager_session() as conn:
            users_before = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        for attempt in (1, 2):
            warning = self.client.post(path, headers=self.headers, json=payload)
            self.assertEqual(warning.status_code, 409, warning.text)
            self.assertIn(f'{attempt}/3', warning.json()['detail'])
            with self.module.contextmanager_session() as conn:
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM users').fetchone()[0], users_before)
                self.assertFalse(conn.execute("SELECT 1 FROM checkouts WHERE item_code='CAM-BOOKED'").fetchone())
        foreign = self.client.post(path, headers=self.employee, json=payload)
        self.assertIn('1/3', foreign.json()['detail'])
        self.client.post(path, headers=self.headers, json=payload).raise_for_status()
        with self.module.contextmanager_session() as conn:
            self.assertTrue(conn.execute("SELECT 1 FROM bookings WHERE item_code='CAM-BOOKED'").fetchone())
            self.assertEqual(conn.execute("SELECT user_id FROM audit_log WHERE action='Выдача поверх брони'").fetchone()[0], 1)
            self.assertFalse(conn.execute("SELECT 1 FROM booking_checkout_attempts WHERE item_code='CAM-BOOKED'").fetchone())

    def test_partial_batch_keeps_failed_items_and_owner_can_cancel(self):
        batch = self.client.post('/api/checkout_batch', headers=self.headers,
                                 json={'codes':['CAM-FREE','CAM-BOOKED']}).raise_for_status().json()
        self.assertEqual(batch['success_count'], 1)
        self.assertEqual(batch['failed_codes'], ['CAM-BOOKED'])
        self.assertIn('1/3', batch['errors'][0])
        with self.module.transaction() as conn:
            booking_id = conn.execute("SELECT id FROM bookings WHERE item_code='CAM-BOOKED'").fetchone()[0]
            conn.execute('INSERT INTO web_sessions VALUES (?,4,?)',
                         (self.module.web_digest('booking-owner'), int(time.time()) + 600))
        cancel = f'/api/bookings/id/{booking_id}'
        self.assertEqual(self.client.delete(cancel, headers=self.employee).status_code, 403)
        owner = {**self.headers, 'Cookie': f'{self.module.WEB_COOKIE}=booking-owner'}
        self.client.delete(cancel, headers=owner).raise_for_status()
        with self.module.contextmanager_session() as conn:
            self.assertFalse(conn.execute("SELECT 1 FROM booking_checkout_attempts WHERE item_code='CAM-BOOKED'").fetchone())
            self.assertEqual(conn.execute("SELECT user_id FROM audit_log WHERE action='Бронь снята'").fetchone()[0], 4)

    def test_owner_publishes_the_reviewed_camera_snapshot(self):
        publication = '/api/delivery-schedule/camera-publication'
        day = date(2026, 12, 5)
        self.xlsx = synthetic_workbook(day)
        with self.module.transaction() as conn:
            conn.execute("UPDATE users SET role='admin' WHERE tg_id=4")
            conn.execute("UPDATE items SET needs_repair=1 WHERE code IN ('TEST-CAM-01','TEST-CAM-02')")
            conn.execute("INSERT INTO web_sessions VALUES (?,4,?)",
                         (self.module.web_digest('other-admin'), int(time.time()) + 600))
        admin = {**self.headers, 'Cookie': f'{self.module.WEB_COOKIE}=other-admin'}
        self.assertEqual(self.client.get(publication).status_code, 401)
        self.assertIsNone(self.client.get(publication, headers=self.employee).json()['report'])
        self.assertEqual(self.request('camera-preview', admin, day=day.isoformat()).status_code, 403)
        reviewed = self.request('camera-preview', day=day.isoformat()).json()
        self.assertIsNone(self.client.get(publication, headers=self.employee).json()['report'])
        self.assertEqual(self.client.post(publication, headers=admin, json={'review':reviewed['review']}).status_code, 403)
        forged = reviewed['review'].replace(day.isoformat(), '2026-12-06')
        self.assertEqual(self.client.post(publication, headers=self.headers, json={'review':forged}).status_code, 400)

        updated = self.request('camera-correction', day=day.isoformat(), name='Орлова', action='held').json()
        self.assertEqual((updated['deliver'],updated['held']), (2,2))
        published = self.client.post(publication, headers=self.headers, json={'review':reviewed['review']})
        self.assertEqual(published.status_code, 200, published.text)
        original = self.client.get(publication, headers=self.employee).json()['report']
        self.assertEqual(original['date'], day.isoformat())
        self.assertEqual((original['deliver'],original['held'],original['shortage']), (3,1,1))
        self.assertNotIn('НоутбукТест', str(original))
        held = [person for venue in original['venues'] for person in venue['held']]
        self.assertEqual(held, [{'name':'Смирнов'}])

        reconciled = self.request('camera-preview', day=day.isoformat()).json()
        self.assertEqual((reconciled['deliver'],reconciled['held']), (2,2))
        self.assertEqual(self.client.get(publication, headers=self.employee).json()['report'], original)
        self.client.post(publication, headers=self.headers, json={'review':reconciled['review']}).raise_for_status()
        fresh = self.client.get(publication, headers=self.employee).json()['report']
        self.assertEqual((fresh['date'],fresh['deliver'],fresh['held'],fresh['shortage']), (day.isoformat(),2,2,0))
        with self.module.transaction() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM camera_publications').fetchone()[0], 1)
            conn.execute('INSERT INTO beta_snapshot_state VALUES (1)')
        self.assertTrue(self.client.get('/api/me', headers=self.employee).json()['published_cameras_only'])
        self.assertEqual(self.client.get('/api/items', headers=self.employee).status_code, 403)
        self.assertEqual(self.client.get(publication, headers=self.employee).json()['report'], fresh)

    def test_packing_is_repeatable_and_does_not_change_warehouse(self):
        with closing(self.module.get_conn()) as conn:
            original = list(map(tuple, conn.execute('SELECT * FROM checkouts')))
            stock = list(map(tuple, conn.execute('SELECT * FROM stock')))
        for code in ('CAM-HELD', 'CAM-REPAIR', 'FLASH-TEST', 'CAM-BOOKED'):
            self.assertEqual(self.pack(code=code).status_code, 409)
        self.assertEqual(self.pack(name='БезПрофиля').status_code, 409)
        for _ in range(2):
            saved = self.pack()
            self.assertEqual(saved.status_code, 200, saved.text)
            row = next(p for v in saved.json()['venues'] for p in v['deliver'] if p['name'] == 'Орлова')
            self.assertEqual(row['packed_camera']['code'], 'CAM-FREE')
        conflict = self.pack(site=SECOND_SITE, name='Егоров')
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(self.pack(remove='true').status_code, 200)
        self.assertEqual(self.pack(site=SECOND_SITE, name='Егоров').status_code, 200)
        with closing(self.module.get_conn()) as conn:
            self.assertEqual(list(map(tuple, conn.execute('SELECT * FROM checkouts'))), original)
            self.assertEqual(list(map(tuple, conn.execute('SELECT * FROM stock'))), stock)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM camera_packing').fetchone()[0], 1)

    def test_same_camera_cannot_be_prepared_twice_concurrently(self):
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = [workers.submit(self.pack), workers.submit(self.pack, SECOND_SITE, 'Егоров')]
            statuses = sorted(response.result().status_code for response in responses)
        self.assertEqual(statuses, [200, 409])

    def test_external_placement_moves_stock_and_controls_checkout(self):
        with self.module.transaction() as conn:
            self.module.remember_destinations(conn,'site',[FIRST_SITE,FIRST_SITE.lower()])
            self.module.remember_destinations(conn,'vessel',['Судно А'])
            tech = self.module.equipment_location_id(conn)
            site = conn.execute("SELECT id FROM locations WHERE type='site'").fetchone()[0]
            ship = conn.execute("SELECT id FROM locations WHERE type='vessel'").fetchone()[0]
            room = conn.execute("SELECT location_id FROM stock WHERE item_code='TEST-BAG-01'").fetchone()[0]
            conn.execute("INSERT INTO items(code,name,category) VALUES('PRINT-TEST','Принтер DNP','Принтеры')")
            conn.execute("INSERT INTO stock VALUES('PRINT-TEST',?,1)",(tech,))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM locations WHERE type='site'").fetchone()[0],1)

        def move(code, origin, destination, amount=1, headers=None):
            return self.client.post('/api/move', headers=headers or self.headers,
                                    json={'code':code,'from_location':origin,'to_location':destination,'quantity':amount})

        self.assertEqual(move('TEST-LAP-01',tech,site,headers=self.employee).status_code,403)
        self.assertEqual(move('CAM-FREE',tech,site).status_code,409)
        self.assertEqual(move('TEST-PAPER-01',room,site).status_code,409)
        self.assertEqual(move('TEST-BAG-01',room,site,5).status_code,200)
        self.assertEqual(move('TEST-BAG-01',room,site,50).status_code,400)
        self.assertEqual(move('TEST-LAP-01',tech,site).status_code,200)
        self.assertEqual(move('PRINT-TEST',tech,ship).status_code,200)
        venue=self.client.get(f'/api/room_detail/{site}',headers=self.headers).json()
        self.assertEqual({row['code']:row['quantity'] for row in venue['items']},{'TEST-BAG-01':5,'TEST-LAP-01':1})
        with self.module.transaction() as conn:
            self.module.consolidate_equipment_stock(conn)
        for code in ('TEST-LAP-01','PRINT-TEST'):
            self.assertFalse(self.client.get(f'/api/items/{code}',headers=self.headers).json()['can_checkout'])
            self.assertEqual(self.client.post('/api/checkout',headers=self.headers,json={'code':code}).status_code,409)
        self.assertEqual(move('TEST-LAP-01',site,tech).status_code,200)
        self.assertEqual(self.client.post('/api/checkout',headers=self.headers,json={'code':'TEST-LAP-01'}).status_code,200)

    def test_equipment_inventory_records_the_scan_without_warehouse_changes(self):
        with closing(self.module.get_conn()) as conn:
            tech=self.module.equipment_location_id(conn)
            before=lambda: (list(map(tuple,conn.execute('SELECT * FROM stock'))),
                           list(map(tuple,conn.execute('SELECT * FROM lost_items'))))
            original=before()
            data={'location_id':tech,'equipment_only':True,
                  'found':['CAM-FREE','CAM-FREE','CAM-HELD','TEST-BAG-01','UNKNOWN']}
            result=self.client.post('/api/inventory_finish',headers=self.headers,json=data)
            self.assertEqual(result.status_code,200,result.text)
            report=result.json()
            self.assertEqual(report['matched_count'],1)
            self.assertEqual(report['scanned'],['CAM-FREE','CAM-HELD','TEST-BAG-01','UNKNOWN'])
            self.assertIn('CAM-BOOKED',report['missing'])
            self.assertEqual({row['code']:row['status'] for row in report['extra_details']},
                             {'CAM-HELD':'На руках','TEST-BAG-01':'Расходный материал','UNKNOWN':'Код не найден'})
            self.assertEqual(before(),original)
            history=self.client.get('/api/inventory_runs',headers=self.headers).json()
            self.assertEqual(history[0]['report'],report)

    def test_shift_quantities_and_pwa_version(self):
        response = self.client.get('/api/delivery-schedule/shift-attention',
                                   params={'day': TODAY.isoformat()}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        supplies = {row['name']: row for row in response.json()['supplies']}
        self.assertEqual(supplies['Тестовая бумага']['quantity'], 0)
        self.assertIsNone(supplies['Непосчитанный расходник']['quantity'])
        self.assertEqual(supplies['Фотобумага 4×6']['quantity'], 5)
        version = self.client.get('/app/version').json()['version']
        for path in ('/', '/pwa/'):
            page = self.client.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertIn(f'name="warehouse-app-version" content="{version}"', page.text)
            self.assertIn('id="app-update-notice"', page.text)
            self.assertIn('delivery_schedule.js?v=20261205-parity', page.text)

    def test_existing_database_is_backed_up_before_new_table(self):
        with closing(self.module.get_conn()) as conn, conn:
            count = conn.execute('SELECT COUNT(*) FROM checkouts').fetchone()[0]
            conn.execute('DROP TABLE camera_publications')
            conn.execute('DELETE FROM warehouse_release_meta WHERE version=?', (self.module.BETA_VERSION,))
        with patch.dict(os.environ, {'WAREHOUSE_BETA_DB_PATH': str(self.db), 'BETA_ADMIN_ID': '1',
                                     'BOT_TOKEN': 'offline-beta-test', 'RAILWAY_SERVICE_ID': ''}):
            reload(self.module)
        version = self.module.BETA_VERSION.replace('.', '_')
        backups = list(self.db.parent.glob(f'warehouse_pre_v{version}_*.db'))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
            self.assertEqual(backup.execute('SELECT COUNT(*) FROM checkouts').fetchone()[0], count)
            self.assertIsNone(backup.execute("SELECT 1 FROM sqlite_master WHERE name='camera_publications'").fetchone())
        with closing(self.module.get_conn()) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM camera_publications').fetchone()[0], 0)
