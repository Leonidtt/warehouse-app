"""Read-only GearPay source for the production warehouse; independent from item ledger."""
import asyncio
import base64
import json
import logging
import os
from contextlib import suppress
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from threading import Lock
from typing import Optional

from fastapi import Header, HTTPException, Response


def read_buyout_sheet(spreadsheet_id):
    import gspread
    from google.oauth2.service_account import Credentials

    encoded = os.environ.get("GOOGLE_CREDENTIALS_JSON", "").strip()
    credentials = Credentials.from_service_account_info(
        json.loads(encoded) if encoded.startswith("{") else json.loads(base64.b64decode(encoded)),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
    )
    client = gspread.authorize(credentials)
    client.set_timeout(15)
    try:
        book = client.open_by_key(spreadsheet_id)
        ranges = book.values_batch_get(["'сводка'!A1:I", "'приложение'!A1:N"],
                                      params={"valueRenderOption": "FORMATTED_VALUE"}).get("valueRanges", [])
        if len(ranges) != 2:
            raise ValueError("Missing summary or ledger")
        return build_buyout_snapshot(ranges[0].get("values", []), ranges[1].get("values", []))
    except (PermissionError, gspread.exceptions.SpreadsheetNotFound) as error:
        raise HTTPException(
            503, "Google не открыл таблицу. Проверьте доступ на чтение для аккаунта бота."
        ) from error
    except gspread.exceptions.WorksheetNotFound as error:
        raise HTTPException(503, "Лист по ссылке не найден в таблице") from error


def _norm(value):
    return " ".join(str(value or "").split()).casefold().replace("ё", "е")


def _pad(row, width):
    return (list(row) + [""] * width)[:width]


def _money(value, optional=False):
    if value is None or not str(value).strip():
        if optional:
            return None
        raise ValueError("Missing amount")
    try:
        cleaned = "".join(str(value).replace("₽", "").split()).replace(",", ".")
        number = Decimal(cleaned)
        if not number.is_finite() or number != number.quantize(Decimal("0.01")):
            raise ValueError("Invalid money precision")
        return number
    except InvalidOperation:
        raise ValueError("Invalid money") from None


def _display(value):
    return "" if value is None else format(value, "f")


def build_buyout_snapshot(summary, ledger):
    """Use the same current balance and journal as GearPay. Never mutate the warehouse ledger."""
    if not summary or len(ledger) < 2:
        raise ValueError("Missing headers")
    header = _pad(summary[0], 9)
    if [_norm(v) for v in header[:4]] != ["фамилия", "модель", "бюджет", "стоимость по карточке, ₽"] or [_norm(v) for v in header[6:9]] != ["выкуп %", "выкуп отдельно", "остаток"]:
        raise ValueError("Unexpected summary schema")
    if not _norm(header[4]).startswith("сумма выкупа на ") or not _norm(header[5]).startswith("остаток "):
        raise ValueError("Unexpected opening balance schema")
    h = _pad(ledger[1], 14)
    if [_norm(h[i]) for i in (0,1,2,3,4,8,10,11,12,13)] != ["отметка времени","фамилия фотографа","дата","сумма","кто получил","отметка времени","фамилия выкупающего","дата","сумма","кому отдал деньги"]:
        raise ValueError("Unexpected ledger schema")
    payments = defaultdict(list)
    unique_payments = set()
    for raw in ledger[2:]:
        a = _pad(raw, 14)
        for kind, stamp, surname, date, val, recipient, concert in [
            ("Процент", a[0], a[1], a[2], a[3], a[4], a[5]),
            ("Отдельный платёж", a[8], a[10], a[11], a[12], a[13], ""),
        ]:
            key = _norm(surname)
            if not key:
                if any(str(x or "").strip() for x in (stamp,date,val,recipient,concert)):
                    raise ValueError("Payment without employee")
                continue
            if not stamp or not date:
                raise ValueError("Incomplete payment")
            payment_id = (key, kind, str(stamp))
            if payment_id in unique_payments:
                raise ValueError("Duplicate payment")
            unique_payments.add(payment_id)
            payments[key].append({"type":kind,"date":str(date),"amount":_display(_money(val)),
                                  "recipient":str(recipient or ""),"concert":str(concert or "")})
    rows = [["Фамилия","Модель","Бюджет","Стоимость","Оплачено","Остаток",
             str(header[4]),str(header[5]),"Выкуп %","Выкуп отдельно"]]
    history = {}
    seen = set()
    for raw in summary[1:]:
        a = _pad(raw, 9)
        key = _norm(a[0])
        if not key:
            continue
        if key in seen:
            raise ValueError("Duplicate employee")
        seen.add(key)
        cost, prior, opening, percent, separate, rest = (
            _money(a[3],True),_money(a[4],True),_money(a[5]),_money(a[6]),_money(a[7]),_money(a[8]))
        entries = payments.get(key, [])
        if opening - percent - separate != rest or (
            cost is not None and prior is not None and cost - prior != opening
        ):
            raise ValueError("Summary amount mismatch")
        if any(sum((Decimal(x["amount"]) for x in entries if x["type"] == kind), Decimal(0)) != expected
               for kind,expected in (("Процент",percent),("Отдельный платёж",separate))):
            raise ValueError("Ledger amount mismatch")
        rows.append([str(a[0]),str(a[1] or ""),str(a[2] or ""),_display(cost),
                     _display(cost-rest if cost is not None else None),_display(rest),
                     _display(prior if cost is not None else None),_display(opening),
                     _display(percent),_display(separate)])
        def date_key(item):
            for fmt in ("%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d"):
                try:
                    return datetime.strptime(item["date"], fmt)
                except ValueError:
                    pass
            return datetime.min
        history[str(a[0])] = sorted(entries, key=date_key, reverse=True)
    if set(payments) - seen:
        raise ValueError("Unknown employee in ledger")
    return {"title":"Выкуп оборудования","rows":rows,"payments":history,"schema_version":2}


def register_buyout_sheet(app, transaction, session, check_admin, spreadsheet_id):
    logger = logging.getLogger("uvicorn.error")
    lock = Lock()
    with transaction() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS gearpay_buyout_snapshot (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                spreadsheet_id TEXT NOT NULL,
                snapshot_json TEXT NOT NULL
            )
        """)

    def import_copy():
        if not spreadsheet_id:
            raise HTTPException(503, "Источник таблицы выкупа не настроен")
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "Копия уже обновляется")
        try:
            try:
                snapshot = read_buyout_sheet(spreadsheet_id)
            except HTTPException:
                raise
            except Exception as error:
                logger.warning("GearPay buyout sheet: Google read failed (%s)", type(error).__name__)
                raise HTTPException(503, "Не удалось прочитать таблицу Google") from error
            snapshot["synced_at"] = datetime.now(timezone.utc).isoformat()
            with transaction() as conn:
                conn.execute("""
                    INSERT INTO gearpay_buyout_snapshot VALUES (1, ?, ?)
                    ON CONFLICT(singleton) DO UPDATE SET
                        spreadsheet_id=excluded.spreadsheet_id, snapshot_json=excluded.snapshot_json
                """, (spreadsheet_id, json.dumps(snapshot, ensure_ascii=False)))
            logger.info("GearPay buyout sheet: copied %s rows", len(snapshot["rows"]))
            return snapshot
        finally:
            lock.release()

    @app.get("/api/buyout-sheet/google")
    def get_buyout_sheet(response: Response, x_init_data: Optional[str] = Header(None)):
        check_admin(x_init_data)
        response.headers["Cache-Control"] = "no-store"
        with session() as conn:
            row = conn.execute(
                "SELECT snapshot_json FROM gearpay_buyout_snapshot WHERE spreadsheet_id=?",
                (spreadsheet_id,),
            ).fetchone()
        snapshot = json.loads(row[0]) if row else None
        fresh = False
        if snapshot and snapshot.get("schema_version") == 2:
            try:
                fresh = (datetime.now(timezone.utc) - datetime.fromisoformat(snapshot["synced_at"])).total_seconds() < 60
            except (KeyError, ValueError, TypeError):
                pass
        if not fresh:
            try:
                snapshot = import_copy()
            except HTTPException as error:
                if not snapshot or snapshot.get("schema_version") != 2:
                    raise
                snapshot["stale"] = True
                snapshot["refresh_error"] = error.detail
        return {"snapshot": snapshot}

    @app.post("/api/buyout-sheet/google/refresh")
    def refresh_buyout_sheet(response: Response, x_init_data: Optional[str] = Header(None)):
        check_admin(x_init_data)
        response.headers["Cache-Control"] = "no-store"
        return {"snapshot": import_copy()}

    async def initialize_copy():
        try:
            await asyncio.to_thread(import_copy)
        except HTTPException as error:
            logger.warning("GearPay buyout sheet: startup copy unavailable (%s)", error.detail)
        except Exception as error:
            logger.warning("GearPay buyout sheet: startup copy failed (%s)", type(error).__name__)

    task = None

    @app.on_event("startup")
    async def start_buyout_sheet():
        nonlocal task
        if spreadsheet_id:
            task = asyncio.create_task(initialize_copy())

    @app.on_event("shutdown")
    async def stop_buyout_sheet():
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
