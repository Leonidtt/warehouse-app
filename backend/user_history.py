"""Warehouse operations associated with one user by their stored ID."""


def user_history_page(conn, user_id, offset, page_size=40):
    rows = conn.execute("""
        WITH linked_checkouts AS (
            SELECT c.*, cr.reason AS close_reason, cr.buyer_name,
                   giver.full_name AS giver_name, returner.full_name AS returner_name,
                   COALESCE(NULLIF(TRIM(c.taken_for), ''), holder.full_name) AS recipient_name,
                   c.user_id=:user_id AND NOT (
                       c.giver_id IS c.user_id AND TRIM(COALESCE(c.taken_for, ''))<>''
                   ) AS is_holder
            FROM checkouts c
            LEFT JOIN users holder ON holder.tg_id=c.user_id
            LEFT JOIN users giver ON giver.tg_id=c.giver_id
            LEFT JOIN users returner ON returner.tg_id=c.returned_by
            LEFT JOIN checkout_close_reasons cr ON cr.checkout_id=c.id
            WHERE c.user_id=:user_id OR c.giver_id=:user_id OR c.returned_by=:user_id
        ),
        events AS (
            SELECT id, taken_at AS date, item_code, 1 AS quantity, 'checkout' AS type,
                   CASE WHEN is_holder THEN 'Получил' ELSE 'Выдал' END AS operation,
                   CASE WHEN is_holder AND giver_id<>:user_id THEN 'Выдал: ' || NULLIF(giver_name, '')
                        WHEN NOT is_holder THEN 'Кому: ' || NULLIF(recipient_name, '') END AS detail
            FROM linked_checkouts
            WHERE user_id=:user_id OR giver_id=:user_id
            UNION ALL
            SELECT id, returned_at, item_code, 1,
                   CASE WHEN close_reason='buyout' THEN 'buyout' ELSE 'return' END,
                   CASE WHEN close_reason='buyout' THEN 'Выкуплено'
                        WHEN NOT is_holder THEN 'Принял возврат'
                        WHEN returned_by IS NOT NULL AND returned_by<>:user_id THEN 'Возврат с рук'
                        ELSE 'Вернул' END,
                   CASE WHEN close_reason='buyout' THEN 'Покупатель: ' || NULLIF(buyer_name, '')
                        WHEN NOT is_holder THEN 'От кого: ' || NULLIF(recipient_name, '')
                        WHEN returned_by<>:user_id THEN 'Принял: ' || NULLIF(returner_name, '') END
            FROM linked_checkouts
            WHERE returned_at IS NOT NULL AND (is_holder OR returned_by=:user_id)
            UNION ALL
            SELECT m.id, m.created_at, m.item_code, m.quantity, 'move', 'Переместил',
                   COALESCE(src.name, '—') || ' → ' || COALESCE(dst.name, '—')
            FROM movements m
            LEFT JOIN locations src ON src.id=m.from_location
            LEFT JOIN locations dst ON dst.id=m.to_location
            WHERE m.user_id=:user_id
            UNION ALL
            SELECT id, created_at, item_code, quantity, 'writeoff', 'Списал', NULL
            FROM writeoffs WHERE user_id=:user_id
            UNION ALL
            SELECT id, created_at, item_code, quantity, 'return', 'Вернул расходники', NULL
            FROM consumable_returns WHERE user_id=:user_id
        )
        SELECT e.date, e.item_code, COALESCE(NULLIF(i.name, ''), e.item_code) AS name,
               e.quantity, e.type, e.operation, e.detail
        FROM events e
        LEFT JOIN items i ON i.code=e.item_code
        ORDER BY e.date DESC, e.type DESC, e.operation DESC, e.id DESC
        LIMIT :limit OFFSET :offset
    """, {'user_id': user_id, 'limit': page_size + 1, 'offset': offset}).fetchall()
    return {
        'rows': [dict(row) for row in rows[:page_size]],
        'next_offset': offset + page_size if len(rows) > page_size else None,
    }
