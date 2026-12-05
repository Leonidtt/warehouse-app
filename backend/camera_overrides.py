"""Report-only camera corrections and standing exceptions."""
from collections import defaultdict


def person_key(name):
    return ' '.join(str(name or '').split()).casefold().replace('ё', 'е')


def init_camera_overrides(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS camera_report_overrides(
        work_date TEXT NOT NULL, person_key TEXT NOT NULL,
        excluded INTEGER NOT NULL DEFAULT 0 CHECK(excluded IN (0,1)),
        state TEXT NOT NULL DEFAULT '' CHECK(state IN ('','held','delivery')),
        venue TEXT NOT NULL DEFAULT '', PRIMARY KEY(work_date,person_key))''')
    conn.execute('''CREATE TABLE IF NOT EXISTS camera_report_always_held(
        person_key TEXT PRIMARY KEY, name TEXT NOT NULL)''')


def list_camera_always_held(conn):
    return [row['name'] for row in conn.execute(
        'SELECT name FROM camera_report_always_held ORDER BY person_key')]


def add_camera_always_held(conn, name):
    return bool(conn.execute(
        'INSERT OR IGNORE INTO camera_report_always_held(person_key,name) VALUES (?,?)',
        (person_key(name), name)).rowcount)


def remove_camera_always_held(conn, name):
    return bool(conn.execute('DELETE FROM camera_report_always_held WHERE person_key=?',
                             (person_key(name),)).rowcount)


def seed_camera_always_held(conn, initial):
    names = [' '.join(line.split()) for line in initial.splitlines()]
    names = [name for name in names if 0 < len(name) <= 160]
    if not names or not conn.execute('INSERT OR IGNORE INTO warehouse_release_meta(version) VALUES (?)',
                                    ('camera-always-held-initial-v1',)).rowcount:
        return None
    return sum(add_camera_always_held(conn, name) for name in names)


def save_camera_override(conn, day, name, action, venue=''):
    key = person_key(name)
    if action == 'reset':
        conn.execute('DELETE FROM camera_report_overrides WHERE work_date=? AND person_key=?', (day,key))
        return
    if action not in ('exclude','held','delivery','venue') or not key or (action == 'venue' and not venue):
        raise ValueError('Некорректная корректировка')
    conn.execute('INSERT OR IGNORE INTO camera_report_overrides(work_date,person_key) VALUES (?,?)',(day,key))
    if action == 'exclude':
        conn.execute('UPDATE camera_report_overrides SET excluded=1 WHERE work_date=? AND person_key=?',(day,key))
    elif action in ('held','delivery'):
        conn.execute('UPDATE camera_report_overrides SET excluded=0,state=? WHERE work_date=? AND person_key=?',(action,day,key))
    else:
        conn.execute('UPDATE camera_report_overrides SET excluded=0,venue=? WHERE work_date=? AND person_key=?',(venue,day,key))


def apply_camera_overrides(conn, report):
    changes = {r['person_key']: dict(r) for r in conn.execute(
        'SELECT * FROM camera_report_overrides WHERE work_date=?',(report['date'],))}
    always_held = {r['person_key'] for r in conn.execute('SELECT person_key FROM camera_report_always_held')}
    by_surname = defaultdict(set)
    if always_held:
        people = list(report['unmatched'])
        for group in report['venues']:
            people.extend(group['deliver'])
            people.extend(group['held'])
        for person in people:
            key = person_key(person['name'])
            by_surname[key.partition(' ')[0]].add(key)
    groups = defaultdict(lambda: {'deliver': [], 'held': []})
    excluded, corrections, unmatched = [], [], []

    def place(person, venue, state, reason=None):
        person = dict(person)
        key = person_key(person['name'])
        change = changes.get(key)
        surname, _, given_names = key.partition(' ')
        if change:
            if change['excluded']:
                excluded.append({'name':person['name'],'venue':venue})
                return
            venue = change['venue'] or venue
            person['manual'] = True
            corrections.append({'name':person['name'],'venue':change['venue'],'state':change['state']})
        if change and change['state']:
            state = change['state']
        elif venue and ((given_names and key in always_held)
                        or (surname in always_held and len(by_surname[surname]) == 1)):
            state = 'held'
        if not venue or state not in ('delivery','held'):
            unmatched.append({'name':person['name'],'venue':venue,'reason':reason or 'Уточните площадку и наличие камеры'})
            return
        if state == 'held' or (change and change['state'] == 'delivery'):
            person.pop('suggested_camera',None)
        if state != 'held':
            person.pop('camera_codes',None)
        groups[venue]['held' if state == 'held' else 'deliver'].append(person)

    for group in report['venues']:
        for person in group['deliver']:
            place(person,group['name'],'delivery')
        for person in group['held']:
            place(person,group['name'],'held')
    for person in report['unmatched']:
        place({'name':person['name']},person.get('venue',''),'',person['reason'])
    venues = [dict(name=name, **group) for name,group in sorted(groups.items(),key=lambda p:(-len(p[1]['deliver']),p[0].casefold()))]
    return dict(report,venues=venues,unmatched=unmatched,excluded=excluded,corrections=corrections,
                deliver=sum(len(v['deliver']) for v in venues),held=sum(len(v['held']) for v in venues),
                delivery_venues=sum(bool(v['deliver']) for v in venues))
