"""Run the Beta through its normal mobile web and PWA entry points."""

import argparse
from contextlib import closing
from datetime import date
from pathlib import Path
import socket
import sys
from threading import Thread
from time import monotonic, sleep
from unittest.mock import AsyncMock, patch

from fastapi.responses import JSONResponse
from playwright.sync_api import expect, sync_playwright
from uvicorn import Config, Server

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'backend/tests')]
from test_shift_workflow import ADMIN_SESSION, EMPLOYEE_SESSION, FIRST_SITE, TODAY, disposable_beta, synthetic_workbook


def check_home_gear(page, screenshots):
    group = page.locator('#dashboard-v17 .r188-disclosure')
    group.locator('summary').click()
    totals = group.locator('.r188-bottom .r182-total')
    expect(totals).to_have_count(2)
    top_art = page.locator('#dashboard-v17 .r188-top .r182-total').first
    for scheme, setting, light in [('dark', '', False), ('light', 'dark', False),
                                   ('light', '', True), ('dark', 'light', True)]:
        page.emulate_media(color_scheme=scheme)
        page.evaluate('(theme) => { document.documentElement.dataset.theme = theme; }', setting)
        artwork = totals.evaluate_all('''nodes => nodes.map(node => {
            const style = getComputedStyle(node, '::before');
            return {image: style.backgroundImage !== 'none', clip: style.clipPath, filter: style.filter,
                    mask: style.maskImage, opacity: Number(style.opacity)};
        })''')
        assert all(art['image'] and (art['clip'] != 'none') == light for art in artwork), (scheme, setting, artwork)
        if light:
            top_mask = top_art.evaluate("node => getComputedStyle(node, '::before').maskImage")
            assert top_mask != 'none' and all(art['mask'] == top_mask and 0 < art['opacity'] < 1
                                              for art in artwork), artwork
        else:
            assert all(art['filter'] == 'brightness(1.32)' and art['mask'] == 'none' and art['opacity'] == 1
                       for art in artwork), artwork
        if screenshots and setting:
            screenshots.mkdir(parents=True, exist_ok=True)
            group.screenshot(path=screenshots/f'home-gear-{setting}.png', animations='disabled')
    page.evaluate("document.documentElement.dataset.theme = ''")
    page.emulate_media(color_scheme=None)
    group.locator('summary').click()


def check_employee_gear(page, *, illustration_only=False, screenshots=None):
    group = page.locator('#dashboard-v17 .r188-disclosure')
    summary = group.locator(':scope > summary')
    cards = group.locator('[data-gear]')
    expect(summary).to_have_text('Техника')
    expect(group).not_to_have_attribute('open', '')
    expect(page.locator('#dashboard-v17 > .r188-top')).to_have_count(0)
    assert cards.count() == 4 and all(not card.is_visible() for card in cards.all())
    summary.tap()
    for label in ('Фотоаппараты','Вспышки','Ноутбуки','Принтеры'):
        expect(group.get_by_role('heading', name=label, exact=True)).to_be_visible()
    assert cards.locator('.r182-total').evaluate_all(
        "els => els.length === 4 && els.every(el => getComputedStyle(el, '::before').backgroundImage !== 'none')"
    )
    assert group.evaluate('(panel) => panel.scrollWidth <= panel.clientWidth + 1')
    if illustration_only:
        expect(group.get_by_role('button')).to_have_count(0)
    else:
        expect(group.get_by_role('button', name='Показать все товары:', exact=False)).to_have_count(4)
        page.evaluate('loadDashboard17({force:true})')
        expect(group).to_have_attribute('open', '')
        if screenshots:
            group.screenshot(path=screenshots/'employee-equipment.png', animations='disabled')
    summary.tap()
    expect(group).not_to_have_attribute('open', '')
    for card in cards.all():
        expect(card).to_be_hidden()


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

    check_home_gear(page, screenshots)
    check_placements_and_inventory(page, screenshots)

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
        restricted.set_viewport_size({'width':320,'height':844})
        check_employee_gear(restricted, screenshots=screenshots)


def check_camera_publication(browser, origin, module, screenshots):
    day = date(2026, 12, 5)
    with module.transaction() as conn:
        conn.execute('INSERT INTO beta_snapshot_state VALUES (1)')
        conn.execute("UPDATE items SET needs_repair=1 WHERE code IN ('TEST-CAM-01','TEST-CAM-02')")
    mobile = {'viewport': {'width': 320, 'height': 820}, 'is_mobile': True, 'has_touch': True}
    with closing(browser.new_context(**mobile)) as owner, closing(browser.new_context(**mobile)) as employee:
        for context, session in ((owner, ADMIN_SESSION), (employee, EMPLOYEE_SESSION)):
            context.add_cookies([{'name': module.WEB_COOKIE, 'value': session, 'url': origin}])
            context.route('https://**/*', lambda route: route.abort())
        editor, viewer = owner.new_page(), employee.new_page()
        for page in (editor, viewer):
            page.goto(origin+'/pwa/', wait_until='domcontentloaded')
            expect(page.locator('#screen-main')).to_be_visible()
        camera = editor.locator('#camera-schedule-entry')
        camera.locator(':scope > summary').tap()
        with editor.expect_file_chooser() as chooser:
            camera.get_by_role('button', name='Загрузить Excel').tap()
        chooser.value.set_files({'name':'schedule.xlsx', 'mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                                 'buffer':synthetic_workbook(day)})
        camera.locator('input[type=date]').fill(day.isoformat())
        camera.get_by_role('button', name='Сверить с выдачами').tap()
        publish = camera.get_by_role('button', name='Опубликовать на главной')
        expect(publish).to_be_enabled()
        card = viewer.locator('.camera-publication-card')
        expect(viewer.get_by_text('Опубликованной сводки пока нет.')).to_be_visible()
        expect(card).to_have_count(0)
        expect(viewer.locator('#camera-schedule-entry')).to_be_hidden()
        check_employee_gear(viewer, illustration_only=True)

        publish.tap()
        expect(camera.get_by_text('Сводка на 5 декабря 2026 г. опубликована.')).to_be_visible()
        viewer.reload(wait_until='domcontentloaded')
        expect(card.get_by_role('heading', name='Сводка по камерам на 5 декабря 2026 г.')).to_be_visible()
        for meaning, count in [('delivery', '3'), ('held', '1'), ('shortage', '1')]:
            expect(card.locator(f'.camera-schedule-stat.camera-schedule-{meaning} strong')).to_have_text(count)
        table = card.get_by_role('table', name='Распределение по площадкам')
        expect(table).to_be_visible()
        expect(card.get_by_role('button', name='Открыть сводку')).to_have_count(0)
        owner_card = editor.locator('.camera-publication-card')
        expect(owner_card.get_by_role('button', name='Открыть сводку')).to_be_visible()
        expect(owner_card.get_by_role('table')).to_be_hidden()
        gear = viewer.locator('#dashboard-v17 .r188-disclosure > summary')
        expect(gear).to_be_visible()
        assert card.bounding_box()['y'] < gear.bounding_box()['y']
        expect(table.get_by_role('rowheader', name=FIRST_SITE)).to_be_visible()
        expect(table.get_by_text('Орлова', exact=True)).to_be_visible()
        expect(table.get_by_text('НоутбукТест', exact=True)).to_have_count(0)
        assert card.evaluate('(card) => card.scrollWidth <= card.clientWidth + 1')
        if screenshots:
            card.screenshot(path=screenshots/'published-cameras.png', animations='disabled')

        corrections = camera.locator('.camera-correction-box')
        corrections.locator('summary').tap()
        corrections.get_by_label('Сотрудник').select_option('Орлова')
        corrections.get_by_label('Корректировка').select_option('held')
        corrections.get_by_role('button', name='Применить').tap()
        expect(camera.locator('.camera-schedule-stat.camera-schedule-delivery strong')).to_have_text('2')
        camera.get_by_role('button', name='Сверить с выдачами').tap()
        expect(publish).to_be_enabled()
        viewer.reload(wait_until='domcontentloaded')
        expect(card.locator('.camera-schedule-stat.camera-schedule-delivery strong')).to_have_text('3')
        publish.tap()
        expect(camera.get_by_text('Сводка на 5 декабря 2026 г. опубликована.')).to_be_visible()
        viewer.reload(wait_until='domcontentloaded')
        expect(card.locator('.camera-schedule-stat.camera-schedule-delivery strong')).to_have_text('2')


def check_equipment_card(browser, origin, module, screenshots):
    with module.transaction() as conn:
        conn.execute("UPDATE items SET budget_tag='КЦ' WHERE code='TEST-CAM-02'")
    mobile = {'viewport': {'width':320,'height':820}, 'is_mobile':True, 'has_touch':True}
    with closing(browser.new_context(**mobile)) as owner, closing(browser.new_context(**mobile)) as employee:
        for context, session in ((owner, ADMIN_SESSION), (employee, EMPLOYEE_SESSION)):
            context.add_cookies([{'name':module.WEB_COOKIE,'value':session,'url':origin}])
            context.route('https://**/*', lambda route: route.abort())
        admin, worker = owner.new_page(), employee.new_page()
        for page in (admin, worker):
            page.goto(origin+'/pwa/', wait_until='domcontentloaded')
            page.locator('#items-list article').filter(has_text='Тест · Sony A7 III').tap()
            expect(page.locator('#screen-item')).to_be_visible()
        item = worker.locator('#screen-item')
        expect(item.locator('#item-qr-details')).to_be_hidden()
        expect(item.locator('#item-kit-section')).to_be_hidden()
        expect(item.get_by_text('Бюджет',exact=True)).to_have_count(0)
        stock = item.locator('#item-stock-rows')
        expect(stock).not_to_contain_text('шт.')
        expect(stock.locator('.beta-item-kit-inline .beta-item-detail-value')).to_have_text(
            'Sony A7 III · FE 28-70mm · Godox V860III-S')
        repair = item.get_by_role('button', name='Требует ремонта', exact=True)
        expect(repair).to_be_enabled()
        expect(item.locator('.beta-item-card > :last-child')).to_have_attribute('id','repair-btn')
        assert item.evaluate('(screen) => screen.scrollWidth <= screen.clientWidth + 1')
        if screenshots:
            item.locator('.beta-item-card').screenshot(path=screenshots/'employee-item.png', animations='disabled')
        admin_item = admin.locator('#screen-item')
        expect(admin_item.locator('#item-qr-details')).to_be_visible()
        expect(admin_item.locator('#item-kit-section')).to_be_visible()
        expect(admin_item.locator('#item-stock-rows')).to_contain_text('1 шт.')

        text = 'Проверили крепление камеры'
        comments = item.locator('#item-comments-section')
        comments.locator('summary').tap()
        comments.get_by_role('textbox',name='Комментарий').fill(text)
        comments.get_by_role('button',name='Отправить').tap()
        expect(comments.get_by_text(text,exact=False)).to_be_visible()
        expect(comments.get_by_role('button',name='Удалить комментарий')).to_have_count(0)

        admin.reload(wait_until='domcontentloaded')
        admin.locator('#items-list article').filter(has_text='Тест · Sony A7 III').tap()
        admin_comments = admin_item.locator('#item-comments-section')
        admin_comments.locator('summary').tap()
        admin.once('dialog',lambda dialog:dialog.accept())
        admin_comments.get_by_role('button',name='Удалить комментарий').tap()
        expect(admin_comments.get_by_text(text,exact=False)).to_have_count(0)

        with patch.object(module, 'notify_admin_action', AsyncMock()):
            worker.once('dialog',lambda dialog:dialog.accept('Тест ремонта'))
            repair.tap()
            expect(item.locator('#item-status-box')).to_have_text('В ремонте')
            expect(repair).to_be_disabled()


def check_placements_and_inventory(page, screenshots):
    page.locator('#nav-rooms').click()
    stock = page.locator('#r191-stock-catalog')
    expect(stock.get_by_role('button', name='Теплоходы')).to_be_visible()
    stock.get_by_role('button', name='Площадки').click()
    places = page.get_by_role('dialog', name='Площадки')
    places.get_by_role('button', name=FIRST_SITE+' · 0 шт.').click()
    expect(page.locator('#room-title')).to_have_text('Площадка · '+FIRST_SITE)
    page.locator('#nav-main').click()
    page.locator('.beta-catalog-controls').get_by_role('button', name='Ноутбуки').click()
    page.locator('#items-list article').filter(has_text='Тест · Ноутбук Lenovo ThinkPad').click()
    item = page.locator('#screen-item')
    item.get_by_role('button', name='Переместить', exact=True).click()
    transfer = page.locator('#screen-move-item')
    transfer.get_by_role('button', name='Площадка · '+FIRST_SITE).click()
    transfer.get_by_role('button', name='Переместить', exact=True).click()
    expect(item.locator('#item-status-box')).to_have_text('Закреплено')
    expect(item.get_by_role('button', name='Взять технику')).to_have_count(0)
    if screenshots:
        page.screenshot(path=screenshots/'placed-laptop.png',animations='disabled')

    page.locator('#nav-main').click()
    page.locator('.beta-catalog-controls').get_by_role('button', name='Расходники').click()
    page.locator('#items-list article').filter(has_text='Тест · Пакеты для фотографий').click()
    item.get_by_role('button', name='Переместить', exact=True).click()
    transfer.get_by_role('button', name='Теплоход · Судно А').click()
    transfer.get_by_role('spinbutton', name='Количество').fill('3')
    transfer.get_by_role('button', name='Переместить', exact=True).click()
    expect(item.locator('#item-stock-rows')).to_contain_text('Теплоход · Судно А')
    expect(item.locator('#item-stock-rows')).to_contain_text('3 шт.')
    page.locator('#nav-th').click()
    page.locator('#th-list article').filter(has_text='Судно А').get_by_role('button', name='Оборудование теплохода').click()
    page.get_by_role('dialog', name='Судно А').get_by_role('button', name='Открыть помещение').click()
    expect(page.locator('#room-items')).to_contain_text('Тест · Пакеты для фотографий')

    page.locator('#nav-settings').click()
    page.locator('#screen-settings').get_by_text('Учёт и аналитика', exact=True).click()
    page.locator('#screen-settings').get_by_role('button', name='Инвентаризация', exact=True).click()
    inventory = page.locator('#screen-inventory')
    expect(inventory.get_by_label('Что проверяем')).to_have_value('equipment')
    inventory.get_by_role('button', name='Сканировать QR подряд').click()
    scanner = page.get_by_role('dialog', name='Сканирование QR')
    for code in ('CAM-FREE','CAM-FREE','TEST-LAP-01','НЕИЗВЕСТНЫЙ-КОД'):
        scanner.locator('input').fill(code)
        scanner.get_by_role('button', name='Найти').click()
    scanner.get_by_role('button', name='Закрыть').click()
    expect(inventory.locator('#inv-scanned-list > .extra-card')).to_have_count(3)
    inventory.get_by_role('button', name='Завершить инвентаризацию').click()
    result = page.get_by_role('dialog', name='Результат инвентаризации')
    expect(result.get_by_text('Есть расхождения', exact=True)).to_be_visible()
    expect(result.get_by_text('Код не найден', exact=False)).to_be_visible()
    expect(result.get_by_text('Числится: Площадка · '+FIRST_SITE, exact=False)).to_be_visible()
    if screenshots:
        page.screenshot(path=screenshots/'equipment-inventory.png',animations='disabled')
    result.get_by_role('button', name='Закрыть').click()
    page.locator('#nav-main').click()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', choices=('webkit','chromium'), default='webkit')
    parser.add_argument('--executable')
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    with disposable_beta() as (module, _), socket.socket() as listener, sync_playwright() as pw:
        with module.transaction() as conn:
            module.remember_destinations(conn,'site',[FIRST_SITE])
            module.remember_destinations(conn,'vessel',['Судно А'])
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
                    {'Название': 'Судно В', 'Дата': TODAY.strftime('%d.%m.%Y'), 'Возврат долга ₽': 'Не хватает оплаты'},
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
                check_equipment_card(browser, origin, module, args.screenshots)
                check_camera_publication(browser, origin, module, args.screenshots)
        finally:
            server.should_exit = True
            worker.join(timeout=8)
    print(f'{args.browser}: catalog, shift, QR preparation, roles, PWA update, item cards and camera publication passed')


if __name__ == '__main__':
    main()
