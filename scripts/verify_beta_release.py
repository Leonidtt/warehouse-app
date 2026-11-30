"""Check that the Beta web entry points serve the exact checked-out release."""

from hashlib import sha256
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen
import urllib.error


ORIGIN = 'https://determined-fascination-production.up.railway.app'
BACKEND = Path(__file__).resolve().parents[1] / 'backend'


def read(path):
    request = Request(ORIGIN + path, headers={'Cache-Control': 'no-cache'})
    with urlopen(request, timeout=12) as response:
        return response.read()


def main():
    assets = sorted(p for p in BACKEND.iterdir() if p.suffix in ('.py', '.html', '.css', '.js'))
    version = sha256(b''.join(p.name.encode() + b'\0' + sha256(p.read_bytes()).digest() for p in assets)).hexdigest()[:20]
    marker = f'name="warehouse-app-version" content="{version}"'.encode()
    checks = {
        'health': lambda: json.loads(read('/health')) == {'status': 'ok'},
        'version': lambda: json.loads(read('/app/version'))['version'] == version,
        'web': lambda: marker in read('/'),
        'pwa': lambda: marker in read('/pwa/'),
        'schedule_js': lambda: read('/delivery_schedule.js') == (BACKEND/'delivery_schedule.js').read_bytes(),
    }
    deadline = time.monotonic() + 240
    while True:
        results = {}
        for name, verify in checks.items():
            try:
                results[name] = verify()
            except (OSError, KeyError, ValueError, urllib.error.URLError):
                results[name] = False
        if all(results.values()) or time.monotonic() >= deadline:
            break
        time.sleep(8)
    report = {'build': version, 'checks': results}
    print(json.dumps(report))
    Path('beta-release.json').write_text(json.dumps(report, indent=2) + '\n')
    if not all(results.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
