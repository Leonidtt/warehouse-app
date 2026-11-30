import os
import json
import base64
import sqlite3
import time
import logging
import hashlib
import secrets
from decimal import Decimal, InvalidOperation
from collections import Counter
from datetime import datetime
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
        CREATE TABLE IF NOT EXISTS invites (token_hash TEXT PRIMARY KEY, surname TEXT NOT NULL, expires INTEGER NOT NULL, claimed_by INTEGER, status TEXT NOT NULL DEFAULT 'open');
        CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY);
        """)
        # Revoke the specifically authorized temporary test binding once, not on every restart.
        with self.db:
            if not self.db.execute("SELECT 1 FROM migrations WHERE name=?", ("revoke_wolkov_test_20261130",)).fetchone():
                if self.db.execute("SELECT 1 FROM bindings WHERE tg_id=? AND surname=?", (488672431, norm("Волков"))).fetchone():
                    self.unbind(488672431)
                    log.info("Temporary test binding revoked")
                self.db.execute("INSERT INTO migrations VALUES (?)", ("revoke_wolkov_test_20261130",))
        self.http = requests.Session()
        self.people, self.payments = {}, {}
        self.last = 0
        self.last_notify = 0
        self.username = None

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
            extra["reply_markup"] = {"keyboard":[["Мои данные","История платежей"],["Обновить данные"]],"resize_keyboard":True}
        self.tg("sendMessage", chat_id=uid, text=message, **extra)

    def admin_send(self, message, buttons=None):
        markup = {"inline_keyboard": buttons} if buttons else {"keyboard":[["Сотрудники","Привязки"],["Заявки на доступ"]],"resize_keyboard":True}
        self.tg("sendMessage", chat_id=self.admin, text=message, reply_markup=markup)

    def unbind(self, uid):
        row = self.db.execute("SELECT surname FROM bindings WHERE tg_id=?", (uid,)).fetchone()
        for table in ("bindings","seen","initialized"):
            self.db.execute("DELETE FROM " + table + " WHERE tg_id=?", (uid,))
        self.db.execute("UPDATE invites SET status='revoked' WHERE claimed_by=? AND status='pending'", (uid,))
        if row:
            self.db.execute("UPDATE invites SET status='revoked' WHERE surname=? AND status IN ('open','pending')", (row[0],))
        return bool(row)

    @staticmethod
    def key_ref(key):
        return hashlib.sha256(key.encode()).hexdigest()[:24]

    def admin_people(self):
        self.refresh()
        bound = dict(self.db.execute("SELECT surname,tg_id FROM bindings"))
        buttons = [[{"text": p["name"] + (" · подключён" if k in bound else ""), "callback_data": "person:" + self.key_ref(k)}] for k,p in sorted(self.people.items())]
        self.admin_send("Сотрудники. Выберите фамилию для просмотра данных и управления доступом.", buttons or None)

    def person_menu(self, ref):
        self.refresh()
        key = next((k for k in self.people if self.key_ref(k) == ref), None)
        if key is None:
            self.admin_send("Запись недоступна. Откройте список заново.")
            return
        bound = self.db.execute("SELECT tg_id FROM bindings WHERE surname=?", (key,)).fetchone()
        pending = self.db.execute("SELECT 1 FROM invites WHERE surname=? AND status='pending' AND expires>?", (key,int(time.time()))).fetchone()
        active = self.db.execute("SELECT 1 FROM invites WHERE surname=? AND status='open' AND expires>?", (key,int(time.time()))).fetchone()
        status = "Подключён" if bound else "Ожидает подтверждения" if pending else "Ссылка выдана" if active else "Не подключён"
        buttons = [[{"text":"Отключить доступ","callback_data":"revoke:"+ref}]] if bound else [[{"text":"Создать новую ссылку","callback_data":"invite:"+ref}],[{"text":"Аннулировать ссылки и заявки","callback_data":"revoke:"+ref}]]
        buttons.insert(0,[{"text":"История платежей","callback_data":"history:"+ref},{"text":"Обновить данные","callback_data":"person:"+ref}])
        buttons.append([{"text":"К списку","callback_data":"people"}])
        p = self.people[key]
        details = card(p) + "\n\nОстаток на начало учёта: " + rub(p["opening"]) + "\nВыкуп с процентов: " + rub(p["percent"]) + "\nОтдельные платежи: " + rub(p["separate"]) + "\n\nДоступ: " + status
        if bound:
            details += "\nTelegram ID: " + str(bound[0])
        self.admin_send(details,buttons)

    def admin_history(self, ref, page=0):
        self.refresh()
        key = next((k for k in self.people if self.key_ref(k) == ref), None)
        if key is None:
            self.admin_send("Запись недоступна. Откройте список заново.")
            return
        def date_key(p):
            for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
                try:
                    return datetime.strptime(p["date"], fmt)
                except ValueError:
                    pass
            return datetime.min
        entries = sorted(self.payments.get(key, []), key=date_key, reverse=True)
        p = self.people[key]
        size = 8
        pages = max(1, (len(entries) + size - 1) // size)
        page = max(0, min(page, pages - 1))
        lines = [p["name"] + " — история платежей", "Выкуп с процентов: " + rub(p["percent"]), "Отдельные платежи: " + rub(p["separate"]), "Всего в журнале: " + rub(p["percent"] + p["separate"]), "Остаток: " + rub(p["rest"]), ""]
        if not entries:
            lines.append("В журнале нет записей.")
        else:
            lines.append("Записей: " + str(len(entries)) + " · Страница " + str(page+1) + "/" + str(pages))
            for entry in entries[page*size:(page+1)*size]:
                lines.extend(["",payment_text(entry)[:380]])
        nav = []
        if page > 0:
            nav.append({"text":"Назад","callback_data":"history:"+ref+":"+str(page-1)})
        if page+1 < pages:
            nav.append({"text":"Далее","callback_data":"history:"+ref+":"+str(page+1)})
        buttons = [nav] if nav else []
        buttons.extend([[{"text":"К карточке","callback_data":"person:"+ref}],[{"text":"К списку сотрудников","callback_data":"people"}]])
        self.admin_send("\n".join(lines),buttons)

    def issue_invite(self, ref):
        self.refresh()
        key = next((k for k in self.people if self.key_ref(k) == ref), None)
        if key is None or self.db.execute("SELECT 1 FROM bindings WHERE surname=?", (key,)).fetchone():
            self.admin_send("Нельзя выдать ссылку: запись недоступна или уже подключена.")
            return
        token = secrets.token_urlsafe(24)
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.db:
            self.db.execute("UPDATE invites SET status='revoked' WHERE surname=? AND status IN ('open','pending')",(key,))
            self.db.execute("INSERT INTO invites(token_hash,surname,expires) VALUES (?,?,?)",(digest,key,int(time.time())+86400))
        self.admin_send(self.people[key]["name"]+"\nПерсональная ссылка (24 часа, одноразовая):\nhttps://t.me/"+self.username+"?start="+token+"\nПосле перехода подтвердите личность сотрудника.",[[{"text":"К списку","callback_data":"people"}]])

    def request_access(self, uid, token, user):
        digest = hashlib.sha256(token.encode()).hexdigest()
        if self.db.execute("SELECT 1 FROM bindings WHERE tg_id=?",(uid,)).fetchone():
            self.send(uid,"Ваш аккаунт уже подключён. Для смены записи обратитесь к администратору.")
            return
        with self.db:
            result = self.db.execute("UPDATE invites SET status='pending',claimed_by=? WHERE token_hash=? AND status='open' AND expires>? AND NOT EXISTS (SELECT 1 FROM bindings WHERE surname=invites.surname)",(uid,digest,int(time.time())))
            if result.rowcount != 1:
                self.send(uid,"Ссылка недействительна или уже использована. Запросите новую у администратора.")
                return
            row = self.db.execute("SELECT rowid,surname FROM invites WHERE token_hash=?",(digest,)).fetchone()
        name = " ".join(str(user.get(k) or "") for k in ("first_name","last_name")).strip()
        handle = "@"+user["username"] if user.get("username") else "без username"
        self.send(uid,"Заявка отправлена администратору. Данные откроются после подтверждения.")
        self.admin_send("Заявка на доступ: "+row[1]+"\nTelegram: "+name+" ("+handle+")\nID: "+str(uid)+"\nПодтвердите личность сотрудника.",[[{"text":"Подтвердить","callback_data":"approve:"+str(row[0])},{"text":"Отклонить","callback_data":"reject:"+str(row[0])}]])

    def pending_menu(self):
        rows = self.db.execute("SELECT rowid,surname,claimed_by FROM invites WHERE status='pending' AND expires>? ORDER BY rowid",(int(time.time()),)).fetchall()
        if not rows:
            self.admin_send("Нет заявок на доступ.")
            return
        for rid,key,uid in rows:
            self.admin_send("Заявка: "+key+"\nTelegram ID: "+str(uid),[[{"text":"Подтвердить","callback_data":"approve:"+str(rid)},{"text":"Отклонить","callback_data":"reject:"+str(rid)}]])

    def decide(self, rid, approve):
        row = self.db.execute("SELECT surname,claimed_by FROM invites WHERE rowid=? AND status='pending' AND expires>?",(rid,int(time.time()))).fetchone()
        if not row:
            self.admin_send("Заявка уже обработана или просрочена.")
            return
        key,uid = row
        if not approve:
            with self.db:
                self.db.execute("UPDATE invites SET status='revoked' WHERE rowid=?",(rid,))
            self.admin_send("Заявка отклонена.")
            try:
                self.send(uid,"Заявка отклонена. Обратитесь к администратору.")
            except RuntimeError:
                pass
            return
        self.refresh()
        if key not in self.people or self.db.execute("SELECT 1 FROM bindings WHERE tg_id=? OR surname=?",(uid,key)).fetchone():
            self.admin_send("Подтверждение невозможно: данные недоступны или уже есть привязка.")
            return
        with self.db:
            if self.db.execute("UPDATE invites SET status='approved' WHERE rowid=? AND status='pending' AND expires>?",(rid,int(time.time()))).rowcount != 1:
                return
            self.db.execute("INSERT INTO bindings(tg_id,surname) VALUES (?,?)",(uid,key))
            self.baseline(uid,key)
            self.db.execute("UPDATE invites SET status='revoked' WHERE status IN ('open','pending') AND (surname=? OR claimed_by=?)",(key,uid))
        self.admin_send("Доступ подтверждён: "+self.people[key]["name"])
        try:
            self.send(uid,"Доступ подтверждён.\n\n"+card(self.people[key]),True)
        except RuntimeError:
            self.admin_send("Доступ сохранён, но сообщение не доставлено. Сотрудник может нажать /start.")

    def callback(self, query):
        m=query.get("message",{})
        if query.get("from",{}).get("id") != self.admin or m.get("chat",{}).get("id") != self.admin or m.get("chat",{}).get("type") != "private":
            return
        self.tg("answerCallbackQuery",callback_query_id=query["id"])
        action,_,ref=str(query.get("data","")).partition(":")
        if action=="people":
            self.admin_people()
        elif action=="person":
            self.person_menu(ref)
        elif action=="history":
            keyref,_,raw_page=ref.partition(":")
            if not raw_page or (raw_page.isdigit() and len(raw_page)<=8):
                self.admin_history(keyref,int(raw_page or "0"))
        elif action=="invite":
            self.issue_invite(ref)
        elif action in ("approve","reject") and ref.isdigit():
            self.decide(int(ref),action=="approve")
        elif action=="revoke":
            self.refresh()
            key=next((k for k in self.people if self.key_ref(k)==ref),None)
            if key is None:
                self.admin_send("Запись недоступна.")
                return
            with self.db:
                row=self.db.execute("SELECT tg_id FROM bindings WHERE surname=?",(key,)).fetchone()
                if row:
                    self.unbind(row[0])
                self.db.execute("UPDATE invites SET status='revoked' WHERE surname=? AND status IN ('open','pending')",(key,))
            self.admin_send("Доступ и неиспользованные ссылки отключены: "+self.people[key]["name"])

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
        if "callback_query" in update:
            self.callback(update["callback_query"])
            return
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
                self.admin_send("GearPay — администратор.\nВыберите действие.")
            elif text == "Сотрудники":
                self.admin_people()
            elif text == "Заявки на доступ":
                self.pending_menu()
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
                    self.unbind(target)
                self.send(uid,"Доступ отключён.")
            elif command == "/bindings" or text == "Привязки":
                rows = self.db.execute("SELECT tg_id,surname FROM bindings").fetchall()
                self.send(uid,"\n".join(f"{i}: {s}" for i,s in rows) or "Привязок нет.")
            else:
                self.send(uid,"/help — команды администратора.")
            return
        if command == "/start" and len(text.split()) == 2:
            token = text.split()[1]
            if len(token) <= 64:
                self.request_access(uid,token,user)
            return
        row = self.db.execute("SELECT surname FROM bindings WHERE tg_id=?", (uid,)).fetchone()
        if row is None:
            pending=self.db.execute("SELECT 1 FROM invites WHERE claimed_by=? AND status='pending' AND expires>?",(uid,int(time.time()))).fetchone()
            self.tg("sendMessage",chat_id=uid,text="Заявка ожидает подтверждения." if pending else "Для доступа запросите персональную ссылку у администратора.",reply_markup={"remove_keyboard":True})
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
        self.username = identity["username"]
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
                updates = self.tg("getUpdates", offset=offset, timeout=25, allowed_updates=["message","callback_query"])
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
