"""Run the Beta through its normal mobile web and PWA entry points."""

import argparse
from contextlib import closing
from pathlib import Path
import socket
import sys
from threading import Thread
from time import monotonic, sleep

from fastapi.responses import JSONResponse
from playwright.sync_api import expect, sync_playwright
from uvicorn import Config, Server

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'backend/tests')]
from test_shift_workflow import ADMIN_SESSION, EMPLOYEE_SESSION, FIRST_SITE, TODAY, disposable_beta, synthetic_workbook


def check_shared_layout(page, screenshots):
    catalog = page.locator('.beta-catalog-controls')
    sort = catalog.locator('.r186-sort-select')
    filters = catalog.get_by_role('button', name='Фильтры товаров')
    supplies = catalog.get_by_role('button', name='Расходники')
    for width in (320, 390, 430):
        page.set_viewport_size({'width': width, 'height': 844})
        expect(sort).to_be_visible()
        sort_box, filter_box, supplies_box = [item.bounding_box() for item in (sort, filters, supplies)]
        assert abs(sort_box['width'] - filter_box['width']) <= 1, (width, sort_box, filter_box)
        assert abs(sort_box['height'] - filter_box['height']) <= 1, (width, sort_box, filter_box)
        assert abs(supplies_box['x'] - filter_box['x']) <= 1, (width, supplies_box, filter_box)
        assert abs(supplies_box['width'] - filter_box['width']) <= 1, (width, supplies_box, filter_box)
        gap = catalog.evaluate('(node) => parseFloat(getComputedStyle(node).rowGap)')
        assert abs(sort_box['y'] - (supplies_box['y'] + supplies_box['height']) - gap) <= 1
    page.set_viewport_size({'width': 390, 'height': 844})
    filters.click()
    expect(filters).to_have_attribute('aria-expanded', 'true')
    expect(catalog.get_by_label('Помещение')).to_be_visible()
    filters.click()
    expect(filters).to_have_attribute('aria-expanded', 'false')

    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
        catalog.screenshot(path=screenshots/'catalog-controls.png', animations='disabled')

    page.locator('#nav-th').click()
    vessel = page.locator('#th-list article').filter(has_text='Судно А')
    expect(vessel).to_be_visible()
    label = vessel.get_by_text('Запас бумаги', exact=True)
    value = vessel.get_by_text('Две полные упаковки', exact=True)
    for theme in ('light', 'dark'):
        page.evaluate('(theme) => { document.documentElement.dataset.theme = theme; }', theme)
        for width in (320, 390):
            page.set_viewport_size({'width': width, 'height': 844})
            expect(label).to_be_visible()
            assert label.evaluate('(node) => parseFloat(getComputedStyle(node).fontSize)') >= 15
            assert label.bounding_box()['y'] < value.bounding_box()['y']
            assert vessel.evaluate('(card) => card.scrollWidth <= card.clientWidth + 1')
        if screenshots:
            vessel.screenshot(path=screenshots/f'vessel-{theme}.png', animations='disabled')

    page.locator('#screen-th').get_by_role('button', name='Нужно привезти', exact=False).click()
    expect(page.locator('#th-list article')).to_have_count(1)
    for nav in ('platforms', 'rooms', 'buyout-sheet', 'settings'):
        page.locator(f'#nav-{nav}').click()
        section = page.locator(f'#screen-{nav}')
        expect(section).to_be_visible()
        if nav == 'platforms':
            expect(section.get_by_text(FIRST_SITE, exact=True)).to_be_visible()
        if nav == 'buyout-sheet':
            expect(section.get_by_text('Тестов', exact=True)).to_be_visible()
        assert section.evaluate('(node) => node.scrollWidth <= node.clientWidth + 1'), nav
        if screenshots:
            page.screenshot(path=screenshots/f'{nav}-dark.png', animations='disabled')
    page.locator('#nav-main').click()
    expect(catalog).to_be_visible()


def check_beta(browser, origin, module, screenshots):
    context = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    context.add_cookies([{'name': module.WEB_COOKIE, 'value': ADMIN_SESSION, 'url': origin}])
    page = context.new_page()
    page.route('https://**/*', lambda route: route.abort())
    page.goto(origin+'/pwa/', wait_until='domcontentloaded')
    expect(page.locator('#screen-main')).to_be_visible()
    sort = page.locator('#screen-main button.r186-sort-select')
    check_shared_layout(page, screenshots)
    rest_border = sort.evaluate('(node) => getComputedStyle(node).borderColor')
    sort.click()
    expect(sort).to_have_attribute('aria-expanded', 'true')
    assert sort.evaluate('(node) => getComputedStyle(node).borderColor') != rest_border
    page.locator('.modal-overlay:not([inert])').click(position={'x': 10, 'y': 15})
    expect(sort).to_have_attribute('aria-expanded', 'false')
    expect(page.get_by_role('heading', name='Сортировка товаров')).to_have_count(0)
    assert sort.evaluate('(node) => getComputedStyle(node).borderColor') == rest_border

    camera = page.locator('#camera-schedule-entry')
    camera.locator(':scope > summary').click()
    with page.expect_file_chooser() as chooser:
        camera.get_by_role('button', name='Загрузить Excel').click()
    chooser.value.set_files({'name': 'schedule.xlsx', 'mimeType': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             'buffer': synthetic_workbook()})
    shift_date = camera.locator('input[type=date]')
    shift_date.fill(TODAY.isoformat())
    camera.get_by_role('button', name='Сверить с выдачами').click()
    expect(camera.get_by_role('heading', name='Сборка по площадкам')).to_be_visible()
    expect(camera.get_by_text('Требуют проверки · 3')).to_be_visible()
    venue = camera.locator('.camera-packing-venue').filter(has_text=FIRST_SITE)
    venue.locator('summary').click()
    venue.get_by_role('button', name='Сканировать QR · Орлова').click()
    scanner = page.get_by_role('dialog', name='Сканирование QR')
    scanner.locator('input').fill('CAM-FREE')
    scanner.get_by_role('button', name='Найти').click()
    expect(venue.get_by_text('CAM-FREE · Собрано')).to_be_visible()
    expect(venue.get_by_text('Уже на руках · CAM-HELD')).to_be_visible()
    assert camera.evaluate('(panel) => panel.scrollWidth <= panel.clientWidth + 1')

    attention = page.locator('#shift-attention')
    attention.locator('summary').click()
    try:
        expect(attention.get_by_text('Довезти винил', exact=False)).to_be_visible(timeout=10000)
    except AssertionError:
        print('Shift contents:', attention.inner_text())
        if screenshots:
            screenshots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=screenshots/'shift-failure.png')
        raise
    expect(attention.get_by_text('Судно Б', exact=True)).to_have_count(0)
    expect(attention.get_by_text('Судно В', exact=True)).to_have_count(0)
    expect(attention.get_by_text('Непосчитанный расходник')).to_be_visible()
    expect(attention.get_by_text('CAM-HELD · Canon')).to_be_visible()
    if screenshots:
        screenshots.mkdir(parents=True, exist_ok=True)
        camera.screenshot(path=screenshots/'camera-packing.png')
        attention.screenshot(path=screenshots/'shift-attention.png')

    before = module._WAREHOUSE_VERSION
    module._WAREHOUSE_VERSION = 'mobile-test-build'
    try:
        page.wait_for_timeout(2100)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        update = page.get_by_role('button', name='Обновить приложение')
        expect(update).to_be_visible()
        update.click()
        expect(page).to_have_url(origin+'/pwa/?build=mobile-test-build')
        expect(page.locator('meta[name=warehouse-app-version]')).to_have_attribute('content','mobile-test-build')
        expect(update).to_be_hidden()
        camera.locator(':scope > summary').click()
        try:
            expect(camera.locator('.schedule-filename')).to_have_text('schedule.xlsx')
            expect(camera.get_by_role('heading', name='Сборка по площадкам')).to_be_visible()
        except AssertionError:
            print('Camera contents after update:', camera.inner_text())
            if screenshots:
                page.screenshot(path=screenshots/'restore-failure.png')
            raise
        camera.locator('.camera-packing-venue').filter(has_text=FIRST_SITE).locator('summary').click()
        expect(camera.get_by_text('CAM-FREE · Собрано')).to_be_visible()
    finally:
        module._WAREHOUSE_VERSION = before
        context.close()

    employee = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    employee.add_cookies([{'name': module.WEB_COOKIE, 'value': EMPLOYEE_SESSION, 'url': origin}])
    with closing(employee):
        restricted = employee.new_page()
        restricted.route('https://**/*', lambda route: route.abort())
        restricted.goto(origin+'/pwa/', wait_until='domcontentloaded')
        expect(restricted.locator('#screen-main')).to_be_visible()
        expect(restricted.locator('#shift-attention')).to_be_hidden()
        expect(restricted.locator('#camera-schedule-entry')).to_be_hidden()
        expect(restricted.locator('#staff-schedule-panel')).to_be_hidden()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', choices=('webkit','chromium'), default='webkit')
    parser.add_argument('--executable')
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    with disposable_beta() as (module, _), socket.socket() as listener, sync_playwright() as pw:
        # Serve the sheet fixture through HTTP so the PWA's service worker can reach it
        # in both browsers without using live Google credentials.
        @module.app.middleware('http')
        async def test_sheets(request, call_next):
            if request.url.path == '/api/sync_google':
                if request.query_params.get('sheet_name') == 'кц':
                    return JSONResponse({'status': 'ok', 'data': [
                        {'Площадка': FIRST_SITE, 'Дата': TODAY.strftime('%d.%m.%Y'),
                         'чего не хватает': 'Всё есть', 'счетчик': 100},
                    ]})
                return JSONResponse({'status': 'ok', 'data': [
                    {'Название': 'Судно А', 'Дата': TODAY.strftime('%d.%m.%Y'), 'Что просят': 'Довезти винил',
                     'Счётчик': 12345, 'Запас бумаги': 'Две полные упаковки', 'Винил': 41, 'Рамки': 100},
                    {'Название': 'Судно Б', 'Дата': TODAY.strftime('%d.%m.%Y'), 'Что просят': 'Всё есть'},
                    {'Название': 'Судно В', 'Дата': TODAY.strftime('%d.%m.%Y'), 'Возврат долга': 'Не хватает оплаты'},
                ]})
            if request.url.path == '/api/beta/buyout-sheet':
                return JSONResponse({'snapshot': {
                    'synced_at': TODAY.isoformat(),
                    'rows': [['Фамилия', 'Модель', 'Сумма', 'Остаток'],
                             ['Тестов', 'Тестовый комплект', '10000', '5000']],
                }})
            return await call_next(request)

        listener.bind(('127.0.0.1', 0))
        server = Server(Config(module.app, lifespan='off', log_level='warning'))
        worker = Thread(target=server.run, kwargs={'sockets':[listener]}, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 8
            while not server.started:
                if not worker.is_alive() or monotonic() >= deadline:
                    raise RuntimeError('Test server failed to start')
                sleep(.05)
            origin = f'http://127.0.0.1:{listener.getsockname()[1]}'
            browser = getattr(pw, args.browser).launch(executable_path=args.executable)
            with closing(browser):
                check_beta(browser, origin, module, args.screenshots)
        finally:
            server.should_exit = True
            worker.join(timeout=8)
    print(f'{args.browser}: catalog, shift, QR preparation, roles and PWA update passed')


if __name__ == '__main__':
    main()
