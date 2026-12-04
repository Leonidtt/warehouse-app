"""Transfer a workbook from an administrator's private bot chat to the schedule."""

import re
import time
from urllib.parse import quote

import httpx
from fastapi import Header, HTTPException, Query, Response

from delivery_schedule import MAX_WORKBOOK_BYTES, can_view_delivery_schedule


START_PARAMETER = "warehouse_schedule"
UPLOAD_WINDOW = 20 * 60
WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def init_telegram_schedule(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS telegram_schedule_upload (
            user_id INTEGER PRIMARY KEY,
            started_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            document_id INTEGER NOT NULL DEFAULT -1,
            file_id TEXT NOT NULL DEFAULT '',
            filename TEXT NOT NULL DEFAULT ''
        )
    """)


def begin_telegram_schedule(conn, user_id, *, replace=False):
    now = int(time.time())
    conn.execute("DELETE FROM telegram_schedule_upload WHERE expires_at<=?", (now,))
    if replace:
        conn.execute("DELETE FROM telegram_schedule_upload WHERE user_id=?", (user_id,))
    conn.execute("""
        INSERT OR IGNORE INTO telegram_schedule_upload(user_id, started_at, expires_at)
        VALUES (?, ?, ?)
    """, (user_id, now, now + UPLOAD_WINDOW))


def receive_telegram_workbook(conn, user_id, update_id, message_date, document):
    """Return whether a current upload accepted the document, or raise a format error."""
    now = int(time.time())
    pending = conn.execute("""
        SELECT started_at, document_id FROM telegram_schedule_upload
        WHERE user_id=? AND expires_at>?
    """, (user_id, now)).fetchone()
    if (pending is None or message_date < pending["started_at"]
            or update_id <= pending["document_id"]):
        return False
    filename = document.get("file_name")
    file_id = document.get("file_id")
    size = document.get("file_size")
    if not isinstance(filename, str) or not filename.lower().endswith(".xlsx"):
        raise HTTPException(400, "Прикрепите файл Excel с расширением .xlsx.")
    if size is not None and (type(size) is not int or not 0 < size <= MAX_WORKBOOK_BYTES):
        raise HTTPException(400, "Выберите файл Excel размером до 8 МБ.")
    if not isinstance(file_id, str) or not 0 < len(file_id) <= 1024:
        raise HTTPException(400, "Не удалось получить файл. Прикрепите его ещё раз.")
    # Keep one live file reference per person. The workbook itself stays in Telegram.
    filename = re.split(r"[/\\]", filename)[-1][-160:]
    filename = "".join(c for c in filename if c.isprintable())
    conn.execute("""
        UPDATE telegram_schedule_upload
        SET document_id=?, file_id=?, filename=?, expires_at=?
        WHERE user_id=?
    """, (update_id, file_id, filename, now + UPLOAD_WINDOW, user_id))
    return True


async def read_telegram_workbook(client, token, file_path):
    if (not isinstance(file_path, str) or not re.fullmatch(r"[a-zA-Z0-9_./-]+", file_path)
            or any(part in ("", ".", "..") for part in file_path.split("/"))):
        raise ValueError("Invalid Telegram file path")
    data = bytearray()
    async with client.stream("GET", f"https://api.telegram.org/file/bot{token}/{file_path}") as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(chunk_size=65536):
            if len(data) + len(chunk) > MAX_WORKBOOK_BYTES:
                raise HTTPException(400, "Выберите файл Excel размером до 8 МБ.")
            data.extend(chunk)
    return bytes(data)


def register_telegram_schedule(app, token, transaction, get_user, telegram, bot_identity, telegram_errors):
    fetch_errors = (*telegram_errors, KeyError)

    def schedule_user(init_data):
        user = get_user(init_data)
        if not can_view_delivery_schedule(user):
            raise HTTPException(403, "Недоступно для этой роли")
        return user["tg_id"]

    @app.post("/api/delivery-schedule/telegram-upload")
    async def open_telegram_upload(x_init_data: str = Header(None)):
        user_id = schedule_user(x_init_data)
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                identity = await bot_identity(client)
            username = identity["username"]
            if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
                raise ValueError("Invalid Telegram bot username")
        except fetch_errors:
            raise HTTPException(502, "Не удалось открыть бот «Склад». Повторите попытку.") from None
        with transaction() as conn:
            begin_telegram_schedule(conn, user_id, replace=True)
        return {"url": f"https://t.me/{username}?start={START_PARAMETER}"}

    @app.get("/api/delivery-schedule/telegram-upload")
    async def download_telegram_upload(document: int = Query(gt=0), x_init_data: str = Header(None)):
        user_id = schedule_user(x_init_data)
        with transaction() as conn:
            record = conn.execute("""
                SELECT file_id, filename FROM telegram_schedule_upload
                WHERE user_id=? AND document_id=? AND expires_at>?
            """, (user_id, document, int(time.time()))).fetchone()
        if record is None:
            raise HTTPException(404, "Файл недоступен. Загрузите Excel через бот ещё раз.")
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                result = await telegram(client, "getFile", file_id=record["file_id"])
                raw = await read_telegram_workbook(client, token, result["file_path"])
        except fetch_errors:
            raise HTTPException(502, "Не удалось получить Excel из Telegram. Повторите попытку.") from None
        return Response(raw, media_type=WORKBOOK_TYPE, headers={
            "X-Workbook-Filename": quote(record["filename"], safe=""),
        })
