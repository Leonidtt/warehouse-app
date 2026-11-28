import sqlite3
import unittest

from stock_room_views import list_stock_rooms, stock_room_detail


class StockRoomViewsTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE locations(id INTEGER PRIMARY KEY, name TEXT, type TEXT);
            CREATE TABLE items(
                code TEXT PRIMARY KEY, name TEXT, kind TEXT, is_archived INTEGER,
                category TEXT, serial_number TEXT, needs_repair INTEGER,
                price INTEGER, budget_tag TEXT, buyout_status TEXT
            );
            CREATE TABLE stock(item_code TEXT, location_id INTEGER, quantity INTEGER);
            CREATE TABLE users(tg_id INTEGER PRIMARY KEY, full_name TEXT);
            CREATE TABLE checkouts(
                id INTEGER PRIMARY KEY, item_code TEXT, user_id INTEGER,
                taken_for TEXT, location_id INTEGER, returned_at TEXT
            );
            INSERT INTO locations VALUES
                (1, 'Склад 11', 'warehouse'), (2, 'Офис 7', 'office'),
                (3, 'Техника', 'office'), (4, 'Этаж 2', 'warehouse');
            INSERT INTO items(code, name, kind, is_archived) VALUES
                ('CAM', 'Камера', 'equipment', 0),
                ('KIT', 'Комплект', 'equipment', 0),
                ('OLD', 'Архивная камера', 'equipment', 1),
                ('PAPER', 'Бумага', 'consumable', 0),
                ('FRAME', 'Рамки', 'consumable', 0),
                ('OLDPAPER', 'Архивная бумага', 'consumable', 1);
            INSERT INTO stock VALUES
                ('CAM', 1, 1), ('CAM', 3, 2), ('CAM', 4, 1), ('KIT', 2, 0),
                ('OLD', 1, 6), ('PAPER', 1, 3), ('PAPER', 2, 0),
                ('FRAME', 2, 7), ('OLDPAPER', 2, 5);
            INSERT INTO users VALUES(15, 'Кладовщик');
            INSERT INTO checkouts VALUES
                (1, 'KIT', 15, 'Получатель', 2, NULL),
                (2, 'CAM', 15, '', 1, '2026-11-27'),
                (3, 'OLD', 15, '', 1, NULL),
                (4, 'KIT', 15, ' ', 1, NULL);
        """)

    def test_tech_includes_live_equipment_from_legacy_rooms(self):
        rooms = {room["name"]: room for room in list_stock_rooms(self.db)}
        self.assertEqual({name: room["count"] for name, room in rooms.items()}, {
            "Склад 11": 3, "Офис 7": 7, "Техника": 4,
        })
        self.assertEqual(rooms["Склад 11"]["equipment_count"], 0)
        self.assertEqual(rooms["Офис 7"]["equipment_count"], 0)

        tech = stock_room_detail(self.db, 3)
        self.assertEqual(tech["kind"], "equipment")
        self.assertEqual([(row["code"], row["quantity"], row.get("holder")) for row in tech["items"]], [
            ("CAM", 4, None), ("KIT", 0, "Получатель"), ("KIT", 0, "Кладовщик"),
        ])
        self.assertEqual(tech["out_of_stock"], [])
        self.assertEqual(self.db.execute("SELECT location_id FROM checkouts WHERE id=1").fetchone()[0], 2)
        self.assertEqual(self.db.execute(
            "SELECT quantity FROM stock WHERE item_code='CAM' AND location_id=1"
        ).fetchone()[0], 1)

    def test_rooms_include_only_their_consumables_and_keep_zero_counts_separate(self):
        warehouse = stock_room_detail(self.db, 1)
        office = stock_room_detail(self.db, 2)
        self.assertEqual(warehouse["kind"], "consumable")
        self.assertEqual([(row["code"], row["quantity"]) for row in warehouse["items"]], [("PAPER", 3)])
        self.assertEqual(warehouse["out_of_stock"], [])
        self.assertEqual([(row["code"], row["quantity"]) for row in office["items"]], [("FRAME", 7)])
        self.assertEqual([(row["code"], row["quantity"]) for row in office["out_of_stock"]], [("PAPER", 0)])
        self.assertIsNone(stock_room_detail(self.db, 100))
