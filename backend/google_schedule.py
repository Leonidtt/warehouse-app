"""Read the configured Moscow workbook with the existing Google service account."""

import base64
import json
import os
import re
import time
from functools import lru_cache

from fastapi import HTTPException


WORKBOOK_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
MAX_WORKBOOK_BYTES = 8_000_000
DRIVE_FILES = 'https://www.googleapis.com/drive/v3/files'


def schedule_spreadsheet_id():
    identifier = os.environ.get('BETA_SCHEDULE_SPREADSHEET_ID', '').strip()
    return identifier if re.fullmatch(r'[A-Za-z0-9_-]{20,128}', identifier) else ''


def read_google_workbook():
    identifier = schedule_spreadsheet_id()
    if not identifier:
        raise HTTPException(503, 'График МСК ещё не подключён.')
    return _download_google_workbook(identifier, int(time.monotonic() // 10))


def _read_excel(session, url, params):
    with session.get(url, params=params, timeout=15, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            if len(data) + len(chunk) > MAX_WORKBOOK_BYTES:
                raise HTTPException(400, 'График МСК превышает 8 МБ.')
            data.extend(chunk)
    if not data.startswith(b'PK'):
        raise HTTPException(503, 'Google вернул ответ без файла Excel. Проверьте доступ для аккаунта бота.')
    return bytes(data)


def _drive_workbook(session, identifier):
    url = f'{DRIVE_FILES}/{identifier}'
    metadata = session.get(url, params={'fields': 'mimeType', 'supportsAllDrives': 'true'}, timeout=10)
    metadata.raise_for_status()
    mime_type = metadata.json().get('mimeType')
    if mime_type == 'application/vnd.google-apps.spreadsheet':
        return _read_excel(session, url+'/export', {'mimeType': WORKBOOK_MIME})
    if mime_type == WORKBOOK_MIME:
        return _read_excel(session, url, {'alt': 'media', 'supportsAllDrives': 'true'})
    raise HTTPException(503, 'Ссылка должна вести на таблицу Google или файл Excel .xlsx.')


def _permission_failure(response):
    return response is not None and response.status_code in (403, 404)


def _log_drive_error(response):
    try:
        error = response.json().get('error', {})
        values = [item.get('reason') for item in error.get('details', []) + error.get('errors', [])]
        reason = next((value for value in values if isinstance(value, str)
                       and re.fullmatch(r'[A-Za-z0-9_]{1,60}', value)), 'unknown')
    except (ValueError, TypeError, AttributeError):
        reason = 'unknown'
    print(f'Beta Google Drive schedule: HTTP {response.status_code}, reason={reason}', flush=True)


@lru_cache(maxsize=2)
def _download_google_workbook(identifier, _cache_interval):
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    from requests import RequestException

    encoded = os.environ.get('GOOGLE_CREDENTIALS_JSON', '').strip()
    if not encoded:
        raise HTTPException(503, 'На сервере не настроен доступ к Графику МСК.')
    try:
        info = json.loads(encoded if encoded.startswith('{') else base64.b64decode(encoded))
        credentials = Credentials.from_service_account_info(
            info, scopes=['https://www.googleapis.com/auth/drive.readonly'])
        with AuthorizedSession(credentials) as session:
            try:
                return _drive_workbook(session, identifier)
            except RequestException as error:
                if not _permission_failure(error.response):
                    raise
                _log_drive_error(error.response)
                return _read_excel(session, f'https://docs.google.com/spreadsheets/d/{identifier}/export',
                                   {'format': 'xlsx'})
    except RequestException as error:
        if _permission_failure(error.response):
            raise HTTPException(503, 'Google не открыл График МСК. Проверьте доступ для аккаунта бота.') from None
        raise HTTPException(502, 'Google не ответил. Повторите сверку.') from None
    except (GoogleAuthError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(503, 'Не удалось прочитать График МСК через Google.') from None
