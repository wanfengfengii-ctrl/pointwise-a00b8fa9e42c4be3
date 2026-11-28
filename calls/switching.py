from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True)
class PendingSwitch:
    call_id: str
    target_edition_id: str
    accepted_order: int


def create_switch_schema(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS call_switches (
            call_id TEXT PRIMARY KEY NOT NULL REFERENCES live_calls(call_id),
            target_edition_id TEXT NOT NULL REFERENCES editions(edition_id),
            accepted_order INTEGER NOT NULL,
            consumed INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1))
        )
    ''')
    existing = {row['name'] for row in db.execute('PRAGMA table_info(call_switches)')}
    if 'consumed' not in existing:
        db.execute('ALTER TABLE call_switches ADD COLUMN consumed '
                   'INTEGER NOT NULL DEFAULT 0 CHECK (consumed IN (0, 1))')
    db.execute('''
        CREATE TABLE IF NOT EXISTS switch_order (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            next_order INTEGER NOT NULL
        )
    ''')
    db.execute('INSERT INTO switch_order (singleton, next_order) VALUES (1, 1) '
               'ON CONFLICT(singleton) DO NOTHING')
    # Re-opening an older library keeps the acceptance order monotonic.
    db.execute('''
        UPDATE switch_order SET next_order = MAX(next_order,
            (SELECT COALESCE(MAX(accepted_order), 0) + 1 FROM call_switches))
        WHERE singleton = 1
    ''')


def has_switch(db: sqlite3.Connection, call_id: str) -> bool:
    return db.execute('SELECT 1 FROM call_switches WHERE call_id = ?',
                      (call_id,)).fetchone() is not None


def load_switch(db: sqlite3.Connection, call_id: str) -> PendingSwitch | None:
    row = db.execute('''
        SELECT call_id, target_edition_id, accepted_order
        FROM call_switches WHERE call_id = ? AND consumed = 0
    ''', (call_id,)).fetchone()
    return None if row is None else PendingSwitch(**dict(row))


def create_switch(db: sqlite3.Connection, call_id: str, target_edition_id: str) -> PendingSwitch:
    row = db.execute('SELECT next_order FROM switch_order WHERE singleton = 1').fetchone()
    order = row['next_order']
    db.execute('UPDATE switch_order SET next_order = ? WHERE singleton = 1', (order + 1,))
    db.execute('''
        INSERT INTO call_switches (call_id, target_edition_id, accepted_order, consumed)
        VALUES (?, ?, ?, 0)
    ''', (call_id, target_edition_id, order))
    return PendingSwitch(call_id, target_edition_id, order)


def consume_switch(db: sqlite3.Connection, call_id: str) -> None:
    db.execute('UPDATE call_switches SET consumed = 1 WHERE call_id = ?', (call_id,))
