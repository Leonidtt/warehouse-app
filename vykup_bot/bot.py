import os
import json
import base64
import sqlite3
import time
import logging
from decimal import Decimal, InvalidOperation
from collections import Counter
import requests
import gspread
from google.oauth2.service_account import Credentials

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("vykup")

def norm(value):
    return " ".join(str(value or "").split()).casefold().replace("ё", "е")

def amount(value, optional=False):
    if value is None or str(value).strip() == "":
        if optional:
            return None
        raise ValueError("Missing amount")
    try:
        n = Decimal(str(value).replace(" ", "").replace("\u00a0", "").replace("\u202f", "").replace("₽", "").replace(",", "."))
    except InvalidOperation:
        raise ValueError("Invalid amount") from None
    if not n.is_finite() or n != n.quantize(Decimal("0.01")):
        raise ValueError("Invalid amount")
    return n

def rub(n):
    if n is None:
        return "не указана"
    fmt = f"{n:,.2f}".replace(",", " ").replace(".", ",")
    return (fmt[:-3] if fmt.endswith(",00") else fmt) + " ₽"

def pad(row, n):
    return (list(row) + [None] * n)[:n]

def parse_data(summary, ledger):
    if len(summary) < 1 or len(ledger) < 2:
        raise ValueError("Missing sheets or headers")
    h = pad(summary[0], 9)
    if [norm(x) for x in h[:4]] != ["фамилия", "модель", "бюджет", "стоимость по карточке, ₽"] or [norm(x) for x in h[6:9]] != ["выкуп %", "выкуп отдельно", "остаток"]:
        raise ValueError("Unexpected summary schema")
    lh = pad(ledger[1], 14)
    if [norm(lh[i]) for i in (0,1,2,3,4,8,10,11,12,13)] != ["отметка времени","фамилия фотографа","дата","сумма","кто получил","отметка времени","фамилия выкупающего","дата","сумма","кому отдал деньги"]:
        raise ValueError("Unexpected payment schema")
    people, payments = {}, {}
    duplicates = set()
    for raw in summary[1:]:
        surname, model, budget, cost, prior, balance, percent, separate, rest = pad(raw, 9)
        k = norm(surname)
        if not k:
            continue
        if k in people:
            duplicates.add(k)
            continue
        try:
            people[k] = dict(name=str(surname), model=str(model or "не указана"), budget=str(budget or "не указан"), cost=amount(cost, True), prior=amount(prior, True), opening=amount(balance), percent=amount(percent), separate=amount(separate), rest=amount(rest))
        except ValueError:
            duplicates.add(k)
    for k in duplicates:
        people.pop(k, None)
    for raw in ledger[2:]:
        a = pad(raw, 14)
        for kind, stamp, surname, date, val, recipient, concert in [
            ("Процент", a[0], a[1], a[2], a[3], a[4], a[5]),
            ("Отдельный платёж", a[8], a[10], a[11], a[12], a[13], None)
        ]:
            k = norm(surname)
            if not k or k not in people:
                continue
            try:
                if not stamp or not date:
                    raise ValueError("Missing date")
                p = dict(kind=kind, stamp=str(stamp), date=str(date), amount=amount(val), recipient=str(recipient or "не указан"), concert=str(concert or ""))
                payments.setdefault(k, []).append(p)
            except ValueError:
                duplicates.add(k)
    for k in list(people):
        p = people[k]
        entries = payments.get(k, [])
        keys = Counter((x["kind"], x["stamp"]) for x in entries)
        good = k not in duplicates and all(v == 1 for v in keys.values())
        good = good and sum((x["amount"] for x in entries if x["kind"] == "Процент"), Decimal(0)) == p["percent"]
        good = good and sum((x["amount"] for x in entries if x["kind"] == "Отдельный платёж"), Decimal(0)) == p["separate"]
        good = good and p["opening"] - p["percent"] - p["separate"] == p["rest"]
        if p["cost"] is not None and p["prior"] is not None:
            good = good and p["cost"] - p["prior"] == p["opening"]
        if not good:
            people.pop(k)
            payments.pop(k, None)
    return people, payments

def card(p):
    lines = [p["name"], p["model"], "Бюджет: " + p["budget"], "", "Стоимость: " + rub(p["cost"])]
    if p["cost"] is not None:
        lines.append("Всего оплачено: " + rub(p["cost"] - p["rest"]))
    lines += ["Платежи в таблице: " + rub(p["percent"] + p["separate"]), "Остаток: " + rub(p["rest"])]
    if p["rest"] == 0:
        lines.append("Выкуп завершён.")
    elif p["rest"] < 0:
        lines.append("Переплата — уточните у администратора.")
    return "\n".join(lines)

def payment_text(p):
    return f'{p["date"]} · {p["kind"]}\n{rub(p["amount"])} · Получил: {p["recipient"]}' + (f'\nКонцерт: {p["concert"]}' if p["concert"] else "")

def pay_id(p):
    return json.dumps([p["kind"], p["stamp"]], ensure_ascii=False)

def fingerprint(p):
    return json.dumps(p, ensure_ascii=False, sort_keys=True, default=str)

class Bot:
    def __init__(self):
        log.info("Startup: configuration")
        self.token = os.environ["VYKUP_BOT_TOKEN"].strip()
        self.admin = int(os.environ["MAIN_ADMIN_ID"])
        self.sheet = os.environ["VYKUP_SPREADSHEET_ID"].strip()
        log.info("Startup: Google credentials")
        raw_env = os.environ["GOOGLE_CREDENTIALS_JSON"].strip()
        if raw_env.startswith("{"):
            raw = json.loads(raw_env)
        else:
            raw = json.loads(base64.b64decode(raw_env, validate=True).decode("utf-8"))
        self.gc = gspread.authorize(Credentials.from_service_account_info(raw, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]))
        log.info("Startup: open spreadsheet")
        self.book = self.gc.open_by_key(self.sheet)
        log.info("Startup: persistent database")
        path = os.environ.get("VYKUP_DB_PATH", "/data/vykup.db")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS bindings (tg_id INTEGER PRIMARY KEY, surname TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS seen (tg_id INTEGER NOT NULL, payment_id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(tg_id,payment_id));
        CREATE TABLE IF NOT EXISTS initialized (tg_id INTEGER PRIMARY KEY);
        """)
        self.http = requests.Session()
        self.people, self.payments = {}, {}
        self.last = 0
        self.last_notify = 0

    def tg(self, method, **kwargs):
        try:
            r = self.http.post("https://api.telegram.org/bot" + self.token + "/" + method, json=kwargs, timeout=40)
            body = r.json()
            if r.status_code != 200 or not body.get("ok"):
                raise RuntimeError("Telegram API rejected request")
            return body["result"]
        except (requests.RequestException, ValueError):
            raise RuntimeError("Telegram transport failed") from None

    def send(self, uid, message, keyboard=False):
        extra = {}
        if keyboard:
            extra["reply_markup"] = {"keyboard":[["Мой остаток","История платежей"],["Моя техника","Обновить данные"]],"resize_keyboard":True}
        self.tg("sendMessage", chat_id=uid, text=message, **extra)

    def refresh(self):
        ranges = self.book.values_batch_get(["'сводка'!A1:I","'приложение'!A1:N"], params={"valueRenderOption":"FORMATTED_VALUE"}).get("valueRanges", [])
        if len(ranges) != 2:
            raise RuntimeError("Missing source ranges")
        self.people, self.payments = parse_data(ranges[0].get("values", []), ranges[1].get("values", []))
        self.last = time.monotonic()

    def bind(self, uid, key):
        if uid == self.admin or uid <= 0 or key not in self.people:
            raise ValueError("Invalid binding")
        with self.db:
            self.db.execute("INSERT INTO bindings(tg_id,surname) VALUES (?,?)", (uid,key))
            self.baseline(uid, key)

    def baseline(self, uid, key):
        for p in self.payments.get(key, []):
            self.db.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?)", (uid, pay_id(p), fingerprint(p)))
        self.db.execute("INSERT OR REPLACE INTO initialized VALUES (?)", (uid,))

    def notify(self):
        for uid,key in self.db.execute("SELECT tg_id,surname FROM bindings").fetchall():
            if key not in self.people:
                continue
            entries = self.payments.get(key, [])
            if not self.db.execute("SELECT 1 FROM initialized WHERE tg_id=?", (uid,)).fetchone():
                with self.db:
                    self.baseline(uid,key)
                continue
            for p in entries:
                pid, fp = pay_id(p), fingerprint(p)
                old = self.db.execute("SELECT payload FROM seen WHERE tg_id=? AND payment_id=?", (uid,pid)).fetchone()
                if old and old[0] == fp:
                    continue
                try:
                    prefix = "Платёж изменён" if old else "Новый платёж"
                    self.send(uid, prefix + "\n\n" + payment_text(p) + "\n\n" + card(self.people[key]), True)
                except RuntimeError:
                    log.warning("Notification not delivered; will retry")
                    continue
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO seen VALUES (?,?,?)", (uid,pid,fp))

    def handle(self, update):
        m = update.get("message", {})
        chat = m.get("chat", {})
        user = m.get("from", {})
        uid = user.get("id")
        if not uid or chat.get("type") != "private" or uid != chat.get("id"):
            return
        text = str(m.get("text", "")).strip()
        command = text.split(maxsplit=1)[0].split("@")[0] if text else ""
        if uid == self.admin:
            if command in ("/start","/help"):
                self.send(uid, "Администратор.\n/people — список фамилий\n/bind ID Фамилия — после проверки личности сотрудника\n/unbind ID — отключить сотрудника\n/bindings — привязки")
            elif command in ("/people","/bind"):
                try:
                    self.refresh()
                except Exception:
                    self.send(uid, "Таблица временно недоступна.")
                    return
                if command == "/people":
                    self.send(uid, "\n".join(sorted(x["name"] for x in self.people.values())) or "Нет проверенных записей.")
                else:
                    try:
                        _, raw_id, surname = text.split(maxsplit=2)
                        self.bind(int(raw_id),norm(surname))
                    except (ValueError, sqlite3.IntegrityError):
                        self.send(uid, "Не удалось привязать. Проверьте ID, фамилию и существующие привязки.")
                        return
                    self.send(uid,"Привязка сохранена.")
            elif command == "/unbind":
                try:
                    target = int(text.split(maxsplit=1)[1])
                except (ValueError,IndexError):
                    self.send(uid,"Формат: /unbind ID")
                    return
                with self.db:
                    for table in ("bindings","seen","initialized"):
                        self.db.execute("DELETE FROM " + table + " WHERE tg_id=?", (target,))
                self.send(uid,"Доступ отключён.")
            elif command == "/bindings":
                rows = self.db.execute("SELECT tg_id,surname FROM bindings").fetchall()
                self.send(uid,"\n".join(f"{i}: {s}" for i,s in rows) or "Привязок нет.")
            else:
                self.send(uid,"/help — команды администратора.")
            return
        row = self.db.execute("SELECT surname FROM bindings WHERE tg_id=?", (uid,)).fetchone()
        if row is None:
            self.send(uid,f"Для получения доступа отправьте администратору этот Telegram ID: {uid}. Администратор проверит вашу личность.")
            return
        try:
            self.refresh()
        except Exception:
            self.send(uid,"Не удалось обновить данные. Попробуйте позже.",True)
            return
        key = row[0]
        if key not in self.people:
            self.send(uid,"Данные требуют проверки администратором.",True)
            return
        if text == "История платежей" or command == "/history":
            entries = self.payments.get(key, [])
            self.send(uid,"Платежи из журнала (исторический остаток учитывается отдельно):",True)
            if not entries:
                self.send(uid,"В журнале нет записей.")
            else:
                chunk = ""
                for p in reversed(entries):
                    item = payment_text(p) + "\n\n"
                    if len(chunk) + len(item) > 3500:
                        self.send(uid,chunk)
                        chunk = ""
                    chunk += item
                if chunk:
                    self.send(uid,chunk)
        else:
            self.send(uid,card(self.people[key]),True)

    def run(self):
        log.info("Startup: Telegram getMe")
        identity = self.tg("getMe")
        log.info("Bot connected")
        offset = 0
        while True:
            try:
                if time.monotonic() - self.last_notify >= 60 or self.last_notify == 0:
                    try:
                        self.refresh()
                        self.notify()
                        self.last_notify = time.monotonic()
                    except Exception:
                        log.warning("Sheet refresh or notification failed")
                updates = self.tg("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
                for update in updates:
                    try:
                        self.handle(update)
                    except Exception:
                        log.warning("Update could not be processed")
                    offset = update["update_id"] + 1
            except Exception:
                log.warning("Polling interrupted")
                time.sleep(5)

if __name__ == "__main__":
    try:
        Bot().run()
    except Exception as exc:
        log.error("Startup failed: %s", type(exc).__name__)
        raise SystemExit(1) from None
