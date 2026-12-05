"""Import weekly Moscow rota and group equipment deliveries by venue."""
import asyncio
from collections import defaultdict
from colorsys import hls_to_rgb, rgb_to_hls
import hmac
import io
import json
import os
import posixpath
import re
import secrets
import time
import zipfile
import zlib
from datetime import date, datetime, timedelta
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo
from fastapi import File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import Response
from openpyxl.styles.colors import COLOR_INDEX
from PIL import Image
from pydantic import BaseModel, Field
from release_v184 import active_checkout_rows, held_camera_count
from google_schedule import MAX_WORKBOOK_BYTES, read_google_workbook, schedule_spreadsheet_id
from camera_packing import add_packing_to_report, expected_camera_returns, init_camera_packing, supply_attention, update_preparation
from camera_overrides import (
    add_camera_always_held, apply_camera_overrides, init_camera_overrides, list_camera_always_held,
    person_key, remove_camera_always_held, save_camera_override,
)

N='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RN='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
PN='{http://schemas.openxmlformats.org/package/2006/relationships}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
THEME_COLORS=('lt1','dk1','lt2','dk2','accent1','accent2','accent3','accent4','accent5','accent6','hlink','folHlink')
DEPARTMENTS={'АДМИН КЦ','АДМИН ТХ','ПЕЧАТНИК КЦ','ТХ','КЦ','РЕЗЕРВ','СТАЖЕРЫ','СТАЖЁРЫ','СТАЖЕРЫ П','СТАЖЁРЫ П'}
PHOTO=re.compile(r'(?<![А-ЯЁ])Ф(?![А-ЯЁ])',re.I)
ROSTER_EQUIPMENT=re.compile(r'(?<!\w)(?:ФН|НФ|Ф|Н)(?!\w)',re.I)
SHIFT_EQUIPMENT=re.compile(r'[ФН](?:[\s,/;+&-]*[ФН])*',re.I)
ABSENCE=re.compile(r'\b(?:БОЛЕЕТ|БОЛЬНИЧ\w*|ОТПУСК\w*|ВЫХ|ВЫХОДН\w*|ОТГУЛ\w*)\b',re.I)
VENUE_ROSTER_VERSION=5
CAMERA_SHARE_TTL = 7 * 24 * 60 * 60
CAMERA_SHARE_MAX_BYTES = 6 * 1024 * 1024
CAMERA_PUBLICATION_TTL = 48 * 60 * 60


class VenueDeliveryNotes(BaseModel):
    venue: str = Field(min_length=1, max_length=160)
    equipment: str = Field(default='', max_length=3000)
    supplies: str = Field(default='', max_length=3000)


class CameraAlwaysHeld(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class CameraPublication(BaseModel):
    review: str = Field(min_length=66)


def plain(value):
    return ' '.join(str(value or '').split()).strip()

def fill_color(color,theme,palette):
    if color is None:
        return ''
    rgb=color.get('rgb','')
    if color.get('theme') is not None:
        index=int(color.get('theme'))
        rgb=theme.get(THEME_COLORS[index],'') if 0<=index<len(THEME_COLORS) else ''
    elif color.get('indexed') is not None:
        index=int(color.get('indexed'))
        rgb=palette[index] if 0<=index<len(palette) else ''
    if not re.fullmatch(r'(?:[0-9a-fA-F]{2})?[0-9a-fA-F]{6}',rgb):
        return ''
    rgb=rgb[-6:].upper()
    tint=float(color.get('tint','0'))
    if -1<=tint<=1 and tint:
        h,l,s=rgb_to_hls(*(int(rgb[i:i+2],16)/255 for i in (0,2,4)))
        l=l*(1+tint) if tint<0 else l+(1-l)*tint
        rgb=''.join(f'{round(value*255):02X}' for value in hls_to_rgb(h,l,s))
    return '#'+rgb

def cell_fill_colors(archive,names):
    if 'xl/styles.xml' not in names:
        return []
    theme={}
    if 'xl/theme/theme1.xml' in names:
        root=ET.fromstring(archive.read('xl/theme/theme1.xml'))
        scheme=root.find('.//'+A+'clrScheme')
        if scheme is not None:
            for entry in scheme:
                if len(entry):
                    theme[entry.tag.removeprefix(A)]=entry[0].get('lastClr') or entry[0].get('val','')
    styles=ET.fromstring(archive.read('xl/styles.xml'))
    indexed=styles.findall(N+'colors/'+N+'indexedColors/'+N+'rgbColor')
    palette=[color.get('rgb','') for color in indexed] if indexed else COLOR_INDEX
    fills=[]
    for fill in styles.findall(N+'fills/'+N+'fill'):
        pattern=fill.find(N+'patternFill')
        color=pattern.find(N+'fgColor') if pattern is not None and pattern.get('patternType')=='solid' else None
        fills.append(fill_color(color,theme,palette))
    result=[]
    for style in styles.findall(N+'cellXfs/'+N+'xf'):
        index=int(style.get('fillId','0'))
        result.append(fills[index] if 0<=index<len(fills) else '')
    return result

def sheets_from_xlsx(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info=z.infolist()
        if len(info)>1500 or sum(x.file_size for x in info)>50_000_000:
            raise ValueError('Таблица слишком большая')
        names=set(z.namelist())
        if 'xl/workbook.xml' not in names or 'xl/_rels/workbook.xml.rels' not in names:
            raise ValueError('Файл не является таблицей Excel')
        style_colors=cell_fill_colors(z,names)
        strings=[]
        if 'xl/sharedStrings.xml' in names:
            root=ET.fromstring(z.read('xl/sharedStrings.xml'))
            strings=[''.join(t.text or '' for t in entry.iter(N+'t')) for entry in root.findall(N+'si')]
        targets={}
        for rel in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')).findall(PN+'Relationship'):
            if '/worksheet' not in rel.get('Type','') or rel.get('TargetMode')=='External':
                continue
            target=rel.get('Target','').lstrip('/')
            if not target.startswith('xl/'):
                target=posixpath.normpath('xl/'+target)
            if target.startswith('xl/worksheets/') and target in names:
                targets[rel.get('Id')]=target
        book=ET.fromstring(z.read('xl/workbook.xml'))
        settings=book.find(N+'workbookPr')
        uses_1904=settings is not None and settings.get('date1904') in ('1','true')
        epoch=datetime(1904,1,1) if uses_1904 else datetime(1899,12,30)
        for sheet in book.findall('.//'+N+'sheet'):
            rid=sheet.get(RN+'id')
            if rid not in targets:
                continue
            root=ET.fromstring(z.read(targets[rid]))
            cells,fills={},{}
            for c in root.iter(N+'c'):
                address=c.get('r')
                if address and style_colors:
                    style=int(c.get('s','0'))
                    if 0<=style<len(style_colors) and style_colors[style]:
                        fills[address]=style_colors[style]
                value=c.find(N+'v')
                inline=c.find(N+'is')
                text=(value.text or '') if value is not None else ''
                if c.get('t')=='s' and text:
                    idx=int(text)
                    if idx>=len(strings) or idx<0:
                        continue
                    text=strings[idx]
                elif inline is not None:
                    text=''.join(t.text or '' for t in inline.iter(N+'t'))
                if address and text:
                    cells[address]=plain(text)
            yield sheet.get('name',''),cells,fills,epoch

def excel_date(value,epoch):
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        pass
    for pattern in ('%d.%m.%Y','%d.%m.%y'):
        try:
            return datetime.strptime(value,pattern).date()
        except ValueError:
            continue
    return (epoch+timedelta(days=float(value))).date()

def guess_venue(assignment,names):
    note=plain(assignment).casefold().replace('ё','е')
    for name in sorted(names,key=len,reverse=True):
        label=name.casefold().replace('ё','е')
        if note==label or (len(label)>=4 and re.search(r'(?<!\w)'+re.escape(label)+r'(?!\w)',note)):
            return name
    return ''

def venues_by_color(venues,fills,columns,name_col='A',*,preview=False):
    result={}
    for column in columns:
        choices=defaultdict(set)
        for row,name in venues.items():
            for legend in ((name_col,) if preview else (name_col,column)):
                color=fills.get(legend+str(row))
                if color:
                    choices[color].add(name)
        result[column]={color:next(iter(names)) for color,names in choices.items() if len(names)==1}
    return result

def classify(text,needs_camera,venue):
    if ABSENCE.search(text):
        return 'excluded'
    if not venue and text in ('!','?','-','—'):
        return 'review'
    return 'delivery' if needs_camera else 'no_camera'

def parse_xlsx_schedule(raw, *, preview=False, camera_day=None, week_day=None):
    if len(raw)>MAX_WORKBOOK_BYTES or not raw.startswith(b'PK'):
        raise ValueError('Нужен файл Excel .xlsx не больше 8 МБ')
    rows,coverage=[],set()
    weeks={}
    count=0
    requested_day=camera_day or week_day
    for sheet,cells,fills,epoch in sheets_from_xlsx(raw):
        count+=1
        # Find all seven week dates from the header. Three oldest tabs are shifted
        # (F:L or E:K), while newer tabs use D:J.
        days={}
        for col in 'DEFGHIJKLM':
            try:
                date_obj=excel_date(cells.get(col+'2',''),epoch)
                if date(2020,1,1)<=date_obj<=date(2040,12,31):
                    days[col]=date_obj.isoformat()
            except (OverflowError,ValueError,TypeError):
                continue
        if len(days)!=7:
            continue
        dates=[date.fromisoformat(days[col]) for col in sorted(days)]
        if any(dates[i]-dates[i-1]!=timedelta(days=1) for i in range(1,7)):
            continue
        if requested_day and requested_day not in days.values():
            continue
        # The first two tabs have surnames and venue names in B, later tabs in A.
        name_col='B' if plain(cells.get('B4','')).upper()=='МОСКВА' else 'A'
        first_department=next((row for row in range(30,85)
            if plain(cells.get(name_col+str(row),'')).upper() in DEPARTMENTS),None)
        if first_department is None:
            continue
        if preview and any(day in coverage for day in days.values()):
            raise ValueError('Одна дата указана на нескольких листах. Оставьте один лист на неделю.')
        coverage.update(days.values())
        weeks[min(days.values())]=max(days.values())
        venues={row:cells.get(name_col+str(row),'') for row in range(4,first_department)}
        venues={row:name for row,name in venues.items() if name and name.upper() not in ('МОСКВА','ПИТЕР','НИЖНИЙ НОВГОРОД','ТЕСТ')}
        if preview:
            if plain(cells.get(name_col+'4')).upper()!='МОСКВА':
                raise ValueError('В графике отсутствует раздел «Москва»')
            other_city=next((row for row in range(5,first_department)
                if plain(cells.get(name_col+str(row))).upper() in
                ('ПИТЕР','САНКТ-ПЕТЕРБУРГ','СПБ','НИЖНИЙ НОВГОРОД')),first_department)
            venues={row:name for row,name in venues.items() if row<other_city}
            colors={col:venues_by_color(
                {row:name for row,name in venues.items() if cells.get(col+str(row))},
                fills,[col],name_col,preview=True)[col] for col in days}
        else:
            colors=venues_by_color(venues,fills,days,name_col)
        # The current workbook's equipment column is immediately before Monday.
        # Preserve the original import rules for saved schedules.
        camera_col=chr(ord(min(days))-1) if preview else chr(ord(max(days))+1)
        department=''
        for row in range(first_department,350):
            person=cells.get(name_col+str(row),'')
            if person.upper() in DEPARTMENTS:
                department=person.upper()
                continue
            if department not in DEPARTMENTS or not person:
                continue
            roster_cell=cells.get(camera_col+str(row),'')
            roster_photo=PHOTO.search(roster_cell) is not None
            if camera_day:
                roster_marks=''.join(ROSTER_EQUIPMENT.findall(roster_cell.upper()))
            for col,day in days.items():
                if camera_day and day!=camera_day:
                    continue
                address=col+str(row)
                assignment=cells.get(address,'')
                fill=fills.get(address,'')
                colored_venue=colors[col].get(fill,'')
                if preview and assignment and not colored_venue:
                    fill=fills.get(name_col+str(row),'')
                    colored_venue=colors[col].get(fill,'')
                needs_camera=roster_photo or (preview and PHOTO.fullmatch(assignment) is not None)
                equipment={}
                if camera_day:
                    marks=roster_marks
                    if SHIFT_EQUIPMENT.fullmatch(assignment):
                        marks+=assignment.upper()
                    needs_camera=needs_camera or 'Ф' in marks
                    needs_laptop='Н' in marks
                    if not (needs_camera or needs_laptop):
                        continue
                    equipment={'needs_camera':needs_camera}
                if assignment or colored_venue or camera_day:
                    venue=colored_venue if preview else colored_venue or guess_venue(assignment,venues.values())
                    rows.append({
                        'work_date':day,'person':person,'department':department,
                        'assignment':assignment,'venue':venue,
                        'venue_color':fill if colored_venue else '',
                        'status':classify(assignment,needs_camera,venue),
                        'sheet':sheet,**equipment
                    })
    if requested_day and requested_day not in coverage:
        raise ValueError('Дата не найдена в графике. Проверьте файл и выбранную дату.')
    if count<1 or len(coverage)<7 or len(rows)>12000:
        raise ValueError('Не удалось прочитать недельный график')
    if not rows and not camera_day:
        raise ValueError('В файле нет назначений сотрудников')
    return {'rows':rows,'first_date':min(coverage),'last_date':max(coverage),
            'format_version':VENUE_ROSTER_VERSION,'weeks':weeks}

def save_schedule(conn,data,source):
    rows=data['rows']
    if not isinstance(rows,list) or not 0<len(rows)<=12000:
        raise ValueError('В файле нет назначений сотрудников')
    entries=[(r['work_date'],r['person'],r['department'],r['assignment'],
              r.get('venue',''),r.get('venue_color',''),r['status'],r.get('sheet','')) for r in rows]
    first_date,last_date=data['first_date'],data['last_date']
    conn.execute('DELETE FROM delivery_schedule')
    conn.executemany("""INSERT INTO delivery_schedule
        (work_date,person,department,assignment,venue,venue_color,status,sheet) VALUES (?,?,?,?,?,?,?,?)""",
        entries)
    conn.execute("""INSERT INTO delivery_schedule_meta(id,source,updated_at,first_date,last_date,format_version)
        VALUES(1,?,datetime('now'),?,?,?) ON CONFLICT(id) DO UPDATE SET
        source=excluded.source,updated_at=excluded.updated_at,
        first_date=excluded.first_date,last_date=excluded.last_date,
        format_version=excluded.format_version""",
        (source,first_date,last_date,data.get('format_version',1)))

def init_delivery_schedule(conn):
    init_camera_overrides(conn)
    init_camera_packing(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS camera_report_additions(
        work_date TEXT NOT NULL, person_key TEXT NOT NULL,
        name TEXT NOT NULL, venue TEXT NOT NULL,
        PRIMARY KEY(work_date,person_key))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS camera_publications (
        id INTEGER PRIMARY KEY, work_date TEXT NOT NULL UNIQUE,
        report_json TEXT NOT NULL, published_at INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS camera_report_shares(
        token TEXT PRIMARY KEY, work_date TEXT NOT NULL, expires_at INTEGER NOT NULL,
        jpeg BLOB NOT NULL)""")
    conn.execute("DELETE FROM camera_report_shares WHERE expires_at<=?", (int(time.time()),))
    conn.execute("""CREATE TABLE IF NOT EXISTS delivery_schedule(
        id INTEGER PRIMARY KEY AUTOINCREMENT,work_date TEXT NOT NULL,
        person TEXT NOT NULL,department TEXT NOT NULL,assignment TEXT NOT NULL,
        venue TEXT NOT NULL DEFAULT '',venue_color TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,sheet TEXT NOT NULL DEFAULT '')""")
    if 'venue_color' not in {column[1] for column in conn.execute('PRAGMA table_info(delivery_schedule)')}:
        conn.execute("ALTER TABLE delivery_schedule ADD COLUMN venue_color TEXT NOT NULL DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_delivery_schedule_date ON delivery_schedule(work_date,status)")
    conn.execute("""CREATE TABLE IF NOT EXISTS delivery_schedule_meta(
        id INTEGER PRIMARY KEY CHECK(id=1),source TEXT NOT NULL,
        updated_at TEXT NOT NULL,first_date TEXT NOT NULL,last_date TEXT NOT NULL,
        format_version INTEGER NOT NULL DEFAULT 1)""")
    if 'format_version' not in {column[1] for column in conn.execute('PRAGMA table_info(delivery_schedule_meta)')}:
        conn.execute('ALTER TABLE delivery_schedule_meta ADD COLUMN format_version INTEGER NOT NULL DEFAULT 1')
    conn.execute("""CREATE TABLE IF NOT EXISTS delivery_schedule_notes(
        work_date TEXT NOT NULL,venue TEXT NOT NULL,
        equipment TEXT NOT NULL,supplies TEXT NOT NULL,
        PRIMARY KEY(work_date,venue))""")


def camera_name_key(value):
    surname,separator,rest=plain(value).casefold().replace('ё','е').partition(' ')
    surname=re.sub(r'(ов|ев|ин)ой$',r'\1а',surname)
    surname=re.sub(r'(ск|цк)ой$',r'\1ая',surname)
    return surname+separator+rest


def camera_availability(conn,people,*,preview=False,count_item=held_camera_count,codes=None):
    if not people:
        return {}
    by_name,by_surname=defaultdict(set),defaultdict(set)
    def index_name(user_id,name):
        key=camera_name_key(name)
        if key:
            by_name[key].add(user_id)
            by_surname[key.split(' ',1)[0]].add(user_id)

    for row in conn.execute("SELECT tg_id,full_name FROM users"):
        index_name(row['tg_id'],row['full_name'])
    item_codes={
        row['code'] for row in conn.execute("""SELECT code,kit_body,kit_flash,category,name FROM items
            WHERE kind='equipment' AND is_archived=0""")
        if count_item(row)
    }
    held=defaultdict(int)
    held_codes=defaultdict(set)
    handed=set() if preview else {r['checkout_id'] for r in conn.execute('SELECT checkout_id FROM checkout_handoffs')}
    for row in active_checkout_rows(conn):
        if row['item_code'] not in item_codes:
            continue
        user_id=row['user_id']
        recipient=plain(row['taken_for'])
        if not preview and user_id!=row['giver_id'] and recipient and row['id'] not in handed:
            continue
        if preview and recipient and camera_name_key(recipient)!=camera_name_key(row['full_name']):
            # Count the displayed recipient of a legacy checkout, even if its user ID belongs to the giver.
            key=camera_name_key(recipient)
            matches=by_name[key] if ' ' in key else by_surname[key]
            user_id=next(iter(matches)) if len(matches)==1 else ('recipient',key)
        index_name(user_id,recipient or row['full_name'])
        held[user_id]+=1
        if codes is not None:
            held_codes[user_id].add(row['item_code'])

    result={}
    for person in people:
        key=camera_name_key(person)
        matches=by_name[key] if ' ' in key else by_surname[key]
        parts=key.split()
        if not matches and len(parts)==2:
            matches=by_name[camera_name_key(' '.join(reversed(parts)))]
            initial=parts[1].rstrip('.')
            if preview and len(initial)==1 and not matches:
                prefix=parts[0]+' '+initial
                matches={user_id for full,ids in by_name.items() if full.startswith(prefix) for user_id in ids}
        if preview and not matches:
            result[person]=0
        else:
            result[person]=held[next(iter(matches))] if len(matches)==1 else None
            if codes is not None and len(matches)==1:
                codes[person]=sorted(held_codes[next(iter(matches))])
    return result


def equipment_preview_data(conn, day, rows):
    by_person=defaultdict(list)
    for row in rows:
        by_person[camera_name_key(row['person'])].append(row)
    assignments=[]
    unmatched=[]
    for matches in by_person.values():
        active={row['venue']:row['person'] for row in matches if row['venue'] and row['status']!='excluded'}
        if len(active)==1:
            venue,name=next(iter(active.items()))
            assignments.append((venue,name,any(row.get('manual_addition') for row in matches)))
            continue
        row=matches[0]
        if active:
            reason='В графике несколько площадок'
        elif row['status']=='excluded':
            reason=row['assignment']
        else:
            reason='Московская площадка не указана'
            if row['assignment']:
                reason+=' ('+row['assignment']+')'
        unmatched.append({'name':row['person'],'reason':reason})

    codes={}
    availability=camera_availability(conn,{name for _,name,_ in assignments},preview=True,codes=codes)
    shelf=[row for row in conn.execute("""SELECT i.code,i.name,i.category,i.kit_body,i.kit_flash,i.buyout_status
        FROM items i WHERE i.kind='equipment' AND i.is_archived=0 AND i.needs_repair=0
          AND EXISTS (SELECT 1 FROM stock s JOIN locations l ON l.id=s.location_id
                      WHERE s.item_code=i.code AND s.quantity>0 AND l.type NOT IN ('site','vessel'))
          AND NOT EXISTS (SELECT 1 FROM checkouts c WHERE c.item_code=i.code AND c.returned_at IS NULL)
        """) if held_camera_count(row)]
    groups=defaultdict(lambda:{'deliver':[],'held':[]})
    for venue,name,manual in assignments:
        count=availability[name]
        if count is None:
            unmatched.append({'name':name,'venue':venue,'reason':venue+' · несколько сотрудников с этой фамилией'})
            continue
        person={'name':name}
        if manual:
            person['manual']=True
        if count:
            person['camera_codes']=codes[name]
            groups[venue]['held'].append(person)
        else:
            key=camera_name_key(name)
            suggestions=[row for row in shelf if (camera_name_key(row['buyout_status'])==key
                or (' ' not in key and camera_name_key(row['buyout_status']).startswith(key+' ')))]
            if len(suggestions)==1:
                item=suggestions[0]
                person['suggested_camera']={'code':item['code'],'model':item['kit_body'] or item['name']}
            groups[venue]['deliver'].append(person)
    venues=[dict(name=name,**group) for name,group in sorted(
        groups.items(),key=lambda pair:(-len(pair[1]['deliver']),pair[0].casefold()))]
    return {'date':day, 'venues':venues, 'unmatched':unmatched,
        'deliver':sum(len(venue['deliver']) for venue in venues),
        'held':sum(len(venue['held']) for venue in venues),
        'stock':len(shelf),
        'delivery_venues':sum(bool(venue['deliver']) for venue in venues)}


def camera_additions(conn, day):
    return [dict(row) for row in conn.execute(
        'SELECT name,venue FROM camera_report_additions WHERE work_date=? ORDER BY person_key', (day,))]


def has_camera_name(name, keys):
    key = camera_name_key(name)
    surname, _, given_names = key.partition(' ')
    return key in keys or surname in keys or (not given_names and any(
        other.startswith(surname+' ') for other in keys
    ))


def active_camera_names(rows):
    return {camera_name_key(row['person']) for row in rows
            if row['needs_camera'] and row['venue'] and row['status'] != 'excluded'}


def camera_rows_for_report(rows, additions):
    active_names = active_camera_names(rows)
    extra = [{'person': row['name'], 'venue': row['venue'], 'status': 'delivery',
              'assignment': '', 'needs_camera': True, 'manual_addition': True}
             for row in additions if not has_camera_name(row['name'], active_names)]
    extra_names = {camera_name_key(row['person']) for row in extra}
    cameras = [row for row in rows
               if row['needs_camera'] and not has_camera_name(row['person'], extra_names)]
    return cameras + extra


def camera_preview_data(conn,day,rows):
    additions=camera_additions(conn,day)
    cameras=camera_rows_for_report(rows,additions)
    report=apply_camera_overrides(conn,equipment_preview_data(conn,day,cameras))
    report['available_venues']=sorted({row['venue'] for row in rows+cameras if row['venue']},key=str.casefold)
    report['additions']=additions
    return add_packing_to_report(conn,report)


def delivery_data(conn,work_date):
    meta=conn.execute('SELECT * FROM delivery_schedule_meta WHERE id=1').fetchone()
    rows=[dict(row) for row in conn.execute("""SELECT person,department,assignment,venue,venue_color,status
        FROM delivery_schedule WHERE work_date=? ORDER BY
        CASE status WHEN 'delivery' THEN 0 WHEN 'review' THEN 1 ELSE 2 END,department,person""",(work_date,))]
    availability=camera_availability(conn,{row['person'] for row in rows if row['status']=='delivery'})
    for row in rows:
        if row['status']=='delivery':
            row['camera_count']=availability[row['person']]
    notes=[dict(row) for row in conn.execute("""SELECT venue,equipment,supplies
        FROM delivery_schedule_notes WHERE work_date=?""",(work_date,))]
    return {'date':work_date,'rows':rows,'notes':notes,'meta':dict(meta) if meta else None}


def staff_data(conn,work_date):
    start=work_date-timedelta(days=work_date.weekday())
    end=start+timedelta(days=6)
    meta=conn.execute('SELECT first_date,last_date,format_version FROM delivery_schedule_meta WHERE id=1').fetchone()
    rows=[dict(row) for row in conn.execute("""SELECT work_date,person,department,
        venue,venue_color,status,assignment FROM delivery_schedule
        WHERE work_date BETWEEN ? AND ?""",(start.isoformat(),end.isoformat()))]
    return {'start':start.isoformat(),'end':end.isoformat(),'rows':rows,
            'meta':dict(meta) if meta else None}


def can_view_delivery_schedule(user):
    return bool(user.get('is_registered') and user.get('role') == 'admin' and not user.get('preview_role'))


def can_review_cameras(user, owner_id):
    return bool(user.get('tg_id') == owner_id and user.get('is_owner') and can_view_delivery_schedule(user))


def register_delivery_schedule(app,get_user,transaction,audit,session,*,owner_id,signing_key):
    review_key = hmac.digest(signing_key.encode(), b'warehouse-main-camera-review-v1', 'sha256')

    def require_admin(init_data):
        user=get_user(init_data)
        if not can_view_delivery_schedule(user):
            raise HTTPException(403,'Недоступно для этой роли')
        return user

    def require_camera_owner(init_data):
        user = get_user(init_data)
        if not can_review_cameras(user, owner_id):
            raise HTTPException(403, 'Сверка и публикация доступны владельцу склада')
        return user

    def reviewed_report(conn, day, rows):
        report = camera_preview_data(conn, day, rows)
        snapshot = {key: report[key] for key in ('date','deliver','held','stock')}
        snapshot['shortage'] = max(0, report['deliver'] - report['stock'])
        snapshot['venues'] = [{
            'name': venue['name'],
            **{status: [{'name': person['name']} for person in venue[status]] for status in ('deliver','held')},
        } for venue in report['venues']]
        payload = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'))
        signature = hmac.digest(review_key, payload.encode(), 'sha256').hex()
        return dict(report, review=payload + '.' + signature)

    @app.get('/api/delivery-schedule/camera-publication')
    def published_camera_report(x_init_data:str=Header(None)):
        user = get_user(x_init_data)
        if not user.get('is_registered') or user.get('role') not in ('admin','boss','employee'):
            raise HTTPException(403, 'Сводка доступна зарегистрированным сотрудникам')
        with session() as conn:
            row = conn.execute('''SELECT report_json FROM camera_publications
                WHERE published_at>? ORDER BY id DESC LIMIT 1''',
                               (int(time.time()) - CAMERA_PUBLICATION_TTL,)).fetchone()
        return {'report': json.loads(row['report_json']) if row else None}

    @app.post('/api/delivery-schedule/camera-publication')
    def publish_camera_report(data:CameraPublication,x_init_data:str=Header(None)):
        user = require_camera_owner(x_init_data)
        payload, _, signature = data.review.rpartition('.')
        expected = hmac.digest(review_key, payload.encode(), 'sha256').hex()
        if not signature.isascii() or not hmac.compare_digest(signature, expected):
            raise HTTPException(400, 'Повторите сверку перед публикацией')
        snapshot = json.loads(payload)
        with transaction() as conn:
            conn.execute('''INSERT OR REPLACE INTO camera_publications(work_date,report_json,published_at)
                VALUES (?,?,?)''', (snapshot['date'], payload, int(time.time())))
            audit(conn, user, 'Опубликовали сводку по камерам', snapshot['date'])
        return {'report': snapshot}

    @app.get('/api/delivery-schedule')
    def delivery_on_date(work_date:str=Query(alias='date'),x_init_data:str=Header(None)):
        require_admin(x_init_data)
        with transaction() as conn:
            try:
                if date.fromisoformat(work_date).isoformat()!=work_date:
                    raise ValueError
            except ValueError:
                raise HTTPException(400,'Некорректная дата') from None
            return delivery_data(conn,work_date)

    @app.get('/api/delivery-schedule/week')
    def staff_week(work_date:date=Query(alias='date'),x_init_data:str=Header(None)):
        require_admin(x_init_data)
        with transaction() as conn:
            try:
                return staff_data(conn,work_date)
            except OverflowError:
                raise HTTPException(400,'Некорректная дата') from None

    @app.put('/api/delivery-schedule/venue-notes')
    def update_venue_notes(notes:VenueDeliveryNotes,work_date:date=Query(alias='date'),x_init_data:str=Header(None)):
        user=require_admin(x_init_data)
        venue=plain(notes.venue)
        day=work_date.isoformat()
        equipment=notes.equipment.strip()
        supplies=notes.supplies.strip()
        with transaction() as conn:
            if not venue or not conn.execute("""SELECT 1 FROM delivery_schedule
                    WHERE work_date=? AND venue=? AND status<>'excluded' LIMIT 1""",(day,venue)).fetchone():
                raise HTTPException(404,'Площадка не найдена в графике на эту дату')
            conn.execute("""INSERT INTO delivery_schedule_notes(work_date,venue,equipment,supplies)
                VALUES(?,?,?,?) ON CONFLICT(work_date,venue) DO UPDATE SET
                equipment=excluded.equipment,supplies=excluded.supplies""",(day,venue,equipment,supplies))
            audit(conn,user,'Уточнение плана площадки',day+' · '+venue)
        return {'status':'ok'}

    def read_upload(file, *, source='', **options):
        if file is None and source=='google':
            raw=read_google_workbook()
        else:
            if file is None or not file.filename or not file.filename.lower().endswith('.xlsx'):
                raise HTTPException(400,'Выберите файл .xlsx')
            raw=file.file.read(MAX_WORKBOOK_BYTES+1)
        try:
            return parse_xlsx_schedule(raw,**options)
        except ValueError as error:
            raise HTTPException(400,str(error)) from None
        except (zipfile.BadZipFile,ET.ParseError,KeyError,IndexError,OSError,RuntimeError,zlib.error):
            raise HTTPException(400,'Не удалось прочитать Excel') from None

    if schedule_spreadsheet_id():
        def verify_google_week():
            today=datetime.now(ZoneInfo('Europe/Moscow')).date().isoformat()
            try:
                read_upload(None,source='google',preview=True,week_day=today)
                print('Main Google schedule: current week readable',flush=True)
            except HTTPException as error:
                print('Main Google schedule: '+str(error.detail),flush=True)

        @app.on_event('startup')
        async def verify_google_source():
            asyncio.create_task(asyncio.to_thread(verify_google_week))

    @app.get('/api/delivery-schedule/shift-attention')
    def shift_attention(day:date=Query(...),x_init_data:str=Header(None)):
        require_admin(x_init_data)
        with session() as conn:
            conn.execute('BEGIN')
            return {'date': day.isoformat(), 'supplies': supply_attention(conn),
                    'expected_returns': expected_camera_returns(conn, day.isoformat())}

    @app.post('/api/delivery-schedule/camera-packing')
    def camera_packing(day:date=Form(...), venue:str=Form(...,max_length=160),
                       name:str=Form(...,max_length=160), code:str=Form(...,max_length=160),
                       remove:bool=Form(False), file:UploadFile|None=File(None), source:str=Form(''),
                       x_init_data:str=Header(None)):
        user = require_camera_owner(x_init_data)
        work_date = day.isoformat()
        upload = read_upload(file, source=source, preview=True, camera_day=work_date)
        with transaction() as conn:
            report = camera_preview_data(conn, work_date, upload['rows'])
            venue, name, code = plain(venue), plain(name), code.strip()
            if update_preparation(conn, report, venue, name, code, remove=remove):
                action = 'Сняли камеру со сборки' if remove else 'Собрали камеру по графику'
                audit(conn, user, action, f'{work_date} · {venue} · {name} · {code}')
            return reviewed_report(conn, work_date, upload['rows'])

    @app.post('/api/delivery-schedule/camera-preview')
    def camera_preview(day:date=Form(...),file:UploadFile|None=File(None),source:str=Form(''),
                       x_init_data:str=Header(None)):
        require_camera_owner(x_init_data)
        work_date=day.isoformat()
        upload=read_upload(file,source=source,preview=True,camera_day=work_date)
        with session() as conn:
            conn.execute('BEGIN')
            return reviewed_report(conn,work_date,upload['rows'])

    @app.post('/api/delivery-schedule/camera-share')
    def create_camera_share(day:date=Form(...),file:UploadFile=File(...),x_init_data:str=Header(None)):
        user = require_camera_owner(x_init_data)
        jpeg = file.file.read(CAMERA_SHARE_MAX_BYTES + 1)
        if len(jpeg) > CAMERA_SHARE_MAX_BYTES:
            raise HTTPException(413, 'Сводка слишком большая для ссылки. Сохраните JPEG.')
        try:
            with Image.open(io.BytesIO(jpeg), formats=['JPEG']) as image:
                if image.width * image.height > 15_000_000:
                    raise ValueError('JPEG exceeds the report size')
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise HTTPException(400, 'Не удалось прочитать JPEG сводки') from None
        token = secrets.token_urlsafe(24)
        now = int(time.time())
        work_date = day.isoformat()
        with transaction() as conn:
            conn.execute('DELETE FROM camera_report_shares WHERE expires_at<=?', (now,))
            conn.execute('INSERT INTO camera_report_shares(token,work_date,expires_at,jpeg) VALUES (?,?,?,?)',
                         (token, work_date, now + CAMERA_SHARE_TTL, jpeg))
            audit(conn, user, 'Создали ссылку на сводку фотоаппаратов', work_date)
        return {'path': f'/schedule-share/{token}.jpg'}

    @app.get('/schedule-share/{token}.jpg', include_in_schema=False)
    def get_camera_share(token:str):
        with session() as conn:
            snapshot = conn.execute('''SELECT work_date,jpeg FROM camera_report_shares
                WHERE token=? AND expires_at>?''', (token, int(time.time()))).fetchone()
        if snapshot is None:
            raise HTTPException(404, 'Ссылка на сводку недействительна или истекла',
                                headers={'Cache-Control': 'no-store'})
        filename = f"schedule-{snapshot['work_date']}.jpg"
        return Response(snapshot['jpeg'], media_type='image/jpeg', headers={
            'Cache-Control': 'private, no-store',
            'Content-Disposition': f'inline; filename="{filename}"',
            'X-Content-Type-Options': 'nosniff',
            'X-Robots-Tag': 'noindex, noarchive',
        })

    @app.post('/api/delivery-schedule/camera-correction')
    def camera_correction(day:date=Form(...),name:str=Form(...,max_length=160),
                          action:str=Form(...,max_length=16),venue:str=Form('',max_length=160),
                          file:UploadFile|None=File(None),source:str=Form(''),x_init_data:str=Header(None)):
        user=require_camera_owner(x_init_data)
        work_date=day.isoformat()
        upload=read_upload(file,source=source,preview=True,camera_day=work_date)
        rows=upload['rows']
        with transaction() as conn:
            camera_rows=camera_rows_for_report(rows,camera_additions(conn,work_date))
            name=plain(name)
            if not name or not any(person_key(r['person'])==person_key(name) for r in camera_rows):
                raise HTTPException(404,'Сотрудник не найден в графике на эту дату')
            venue=plain(venue)
            if action=='venue' and venue not in {r['venue'] for r in rows+camera_rows if r['venue']}:
                raise HTTPException(400,'Выберите площадку на эту дату')
            try:
                save_camera_override(conn,work_date,name,action,venue)
            except ValueError as exc:
                raise HTTPException(400,str(exc)) from None
            audit(conn,user,'Ручная корректировка сводки камер',work_date+' · '+name+' · '+action+(' · '+venue if action=='venue' else ''))
            return reviewed_report(conn,work_date,rows)

    @app.post('/api/delivery-schedule/camera-addition')
    def camera_addition(day:date=Form(...),name:str=Form(...,max_length=160),
                        venue:str=Form('',max_length=160),remove:bool=Form(False),
                        file:UploadFile|None=File(None),source:str=Form(''),x_init_data:str=Header(None)):
        user=require_camera_owner(x_init_data)
        name,venue=plain(name),plain(venue)
        if not any(char.isalpha() for char in name) or (not venue and not remove):
            raise HTTPException(400,'Введите фамилию и площадку')
        work_date=day.isoformat()
        rows=read_upload(file,source=source,preview=True,camera_day=work_date)['rows']
        key=camera_name_key(name)
        active_names=active_camera_names(rows)
        with transaction() as conn:
            additions=camera_additions(conn,work_date)
            existing=next((row for row in additions if camera_name_key(row['name'])==key),None)
            if remove:
                if existing:
                    conn.execute('DELETE FROM camera_report_additions WHERE work_date=? AND person_key=?',
                                 (work_date,key))
                    if not has_camera_name(name,active_names):
                        save_camera_override(conn,work_date,existing['name'],'reset')
                    audit(conn,user,'Убрали разовое назначение камеры',f'{work_date} · {existing["venue"]} · {existing["name"]}')
            else:
                if has_camera_name(name,active_names):
                    raise HTTPException(409,'Фамилия уже есть в сводке на эту дату. Площадку можно поменять в корректировках.')
                if existing and person_key(existing['venue'])==person_key(venue):
                    return reviewed_report(conn,work_date,rows)
                if has_camera_name(name,{camera_name_key(row['name']) for row in additions}):
                    raise HTTPException(409,'Фамилия уже добавлена на эту дату. Укажите полное имя или уберите прежнюю запись.')
                venues={person_key(row['venue']):row['venue'] for row in rows+additions if row['venue']}
                venue=venues.get(person_key(venue),venue)
                conn.execute('INSERT INTO camera_report_additions(work_date,person_key,name,venue) VALUES (?,?,?,?)',
                             (work_date,key,name,venue))
                audit(conn,user,'Добавили разовое назначение камеры',f'{work_date} · {venue} · {name}')
            return reviewed_report(conn,work_date,rows)

    @app.get('/api/delivery-schedule/camera-always-held')
    def camera_always_held(x_init_data:str=Header(None)):
        require_camera_owner(x_init_data)
        with session() as conn:
            return {'names': list_camera_always_held(conn)}

    def change_camera_always_held(data, x_init_data, *, remove):
        user = require_camera_owner(x_init_data)
        name = plain(data.name)
        if not name:
            raise HTTPException(400, 'Введите фамилию')
        with transaction() as conn:
            if remove:
                if remove_camera_always_held(conn, name):
                    audit(conn, user, 'Убрали постоянное исключение для фотоаппаратов', name)
            elif add_camera_always_held(conn, name):
                audit(conn, user, 'Добавили постоянное исключение для фотоаппаратов', name)
            return {'names': list_camera_always_held(conn)}

    @app.post('/api/delivery-schedule/camera-always-held')
    def add_always_held(data:CameraAlwaysHeld,x_init_data:str=Header(None)):
        return change_camera_always_held(data, x_init_data, remove=False)

    @app.delete('/api/delivery-schedule/camera-always-held')
    def remove_always_held(data:CameraAlwaysHeld,x_init_data:str=Header(None)):
        return change_camera_always_held(data, x_init_data, remove=True)

    @app.post('/api/delivery-schedule/week-preview')
    def staff_preview(file:UploadFile|None=File(None),source:str=Form(''),day:date|None=Form(None),
                      x_init_data:str=Header(None)):
        require_admin(x_init_data)
        return read_upload(file,source=source,preview=True,week_day=day.isoformat() if day else None)

    @app.post('/api/delivery-schedule/upload')
    def upload_delivery(file:UploadFile=File(...),x_init_data:str=Header(None)):
        user=require_admin(x_init_data)
        data=read_upload(file)
        with transaction() as conn:
            save_schedule(conn,data,'Загружен Excel: '+os.path.basename(file.filename)[:100])
            audit(conn,user,'Обновление графика доставок',str(len(data['rows']))+' записей')
        return {'status':'ok','rows':len(data['rows']),
                'first_date':data['first_date'],'last_date':data['last_date']}
