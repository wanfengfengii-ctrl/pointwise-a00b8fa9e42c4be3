from dataclasses import dataclass
import json
import sqlite3


class RequestConflict(ValueError):
    pass


@dataclass(frozen=True)
class AiringReceipt:
    receipt_id: int
    call_id: str
    sequence: int
    tick: int
    edition_id: str
    kind: str
    source_menu: str
    announced_menu: str
    prompt: str
    key: str | None
    revision_id: str | None
    recording_title: str | None
    recording_ticks: int | None
    named: bool = False
    content_id: str | None = None
    next_edition_id: str | None = None
    next_menu: str | None = None

    def to_payload(self) -> dict:
        payload = {
            'receipt_id': self.receipt_id,
            'call_id': self.call_id,
            'sequence': self.sequence,
            'tick': self.tick,
            'edition_id': self.edition_id,
            'kind': self.kind,
            'source_menu': self.source_menu,
            'announced_menu': self.announced_menu,
            'prompt': self.prompt,
            'key': self.key,
            'revision_id': self.revision_id,
            'recording_title': self.recording_title,
            'recording_ticks': self.recording_ticks,
        }
        if self.named:
            payload['content_id'] = self.content_id
            payload['next_edition_id'] = self.next_edition_id
            payload['next_menu'] = self.next_menu
        return payload


_RECEIPT_COLUMNS = (
    'receipt_id', 'call_id', 'sequence', 'tick', 'edition_id', 'kind', 'source_menu',
    'announced_menu', 'prompt', 'key', 'revision_id', 'recording_title', 'recording_ticks',
    'named', 'content_id', 'next_edition_id', 'next_menu',
)


def create_receipt_schema(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS airing_receipts (
            receipt_id INTEGER PRIMARY KEY,
            call_id TEXT NOT NULL REFERENCES live_calls(call_id),
            sequence INTEGER NOT NULL,
            tick INTEGER NOT NULL,
            edition_id TEXT NOT NULL REFERENCES editions(edition_id),
            kind TEXT NOT NULL CHECK (kind IN ('menu', 'recording')),
            source_menu TEXT NOT NULL,
            announced_menu TEXT NOT NULL,
            prompt TEXT NOT NULL,
            key TEXT,
            revision_id TEXT REFERENCES recording_revisions(revision_id),
            recording_title TEXT,
            recording_ticks INTEGER,
            named INTEGER NOT NULL DEFAULT 0 CHECK (named IN (0, 1)),
            content_id TEXT,
            next_edition_id TEXT REFERENCES editions(edition_id),
            next_menu TEXT,
            UNIQUE (call_id, sequence),
            CHECK ((kind = 'recording' AND revision_id IS NOT NULL AND key IS NOT NULL
                    AND recording_title IS NOT NULL AND recording_ticks > 0
                    AND recording_ticks IS NOT NULL)
                OR (kind = 'menu' AND revision_id IS NULL AND key IS NULL
                    AND recording_title IS NULL AND recording_ticks IS NULL))
        )
    ''')
    # Older databases predate the named-edition columns; add them in place.
    existing = {row['name'] for row in db.execute('PRAGMA table_info(airing_receipts)')}
    for name, declaration in (
        ('named', 'INTEGER NOT NULL DEFAULT 0 CHECK (named IN (0, 1))'),
        ('content_id', 'TEXT'),
        ('next_edition_id', 'TEXT REFERENCES editions(edition_id)'),
        ('next_menu', 'TEXT'),
    ):
        if name not in existing:
            db.execute(f'ALTER TABLE airing_receipts ADD COLUMN {name} {declaration}')
    db.execute('''
        CREATE TABLE IF NOT EXISTS request_results (
            operation TEXT NOT NULL,
            scope TEXT NOT NULL,
            request_id TEXT NOT NULL,
            arguments TEXT NOT NULL,
            result TEXT NOT NULL,
            PRIMARY KEY (operation, scope, request_id)
        )
    ''')


def append_receipt(db: sqlite3.Connection, *, call_id: str, tick: int, edition_id: str,
                   kind: str, source_menu: str, announced_menu: str, prompt: str,
                   key: str | None = None, revision_id: str | None = None,
                   recording_title: str | None = None,
                   recording_ticks: int | None = None, named: bool = False,
                   content_id: str | None = None, next_edition_id: str | None = None,
                   next_menu: str | None = None) -> AiringReceipt:
    row = db.execute('''
        SELECT COALESCE(MAX(sequence), 0) + 1 AS next_sequence
        FROM airing_receipts WHERE call_id = ?
    ''', (call_id,)).fetchone()
    sequence = row['next_sequence']
    inserted = db.execute('''
        INSERT INTO airing_receipts (call_id, sequence, tick, edition_id, kind, source_menu,
            announced_menu, prompt, key, revision_id, recording_title, recording_ticks,
            named, content_id, next_edition_id, next_menu)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (call_id, sequence, tick, edition_id, kind, source_menu, announced_menu, prompt,
          key, revision_id, recording_title, recording_ticks, int(named), content_id,
          next_edition_id, next_menu))
    return load_receipt(db, inserted.lastrowid)


def list_receipts(db: sqlite3.Connection, call_id: str) -> list[AiringReceipt]:
    rows = db.execute('SELECT * FROM airing_receipts WHERE call_id = ? ORDER BY sequence',
                      (call_id,))
    return [_receipt_from_row(row) for row in rows]


def load_receipt(db: sqlite3.Connection, receipt_id: int) -> AiringReceipt:
    row = db.execute('SELECT * FROM airing_receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        raise KeyError(receipt_id)
    return _receipt_from_row(row)


def _receipt_from_row(row: sqlite3.Row) -> AiringReceipt:
    data = {name: row[name] for name in _RECEIPT_COLUMNS}
    data['named'] = bool(data['named'])
    return AiringReceipt(**data)


def _encode(document: dict) -> str:
    return json.dumps(document, sort_keys=True, separators=(',', ':'), allow_nan=False)


def find_request_result(db: sqlite3.Connection, operation: str, scope: str, request_id: str,
                        arguments: dict) -> dict | None:
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError('request_id must be a nonempty string')
    row = db.execute('''
        SELECT arguments, result FROM request_results
        WHERE operation = ? AND scope = ? AND request_id = ?
    ''', (operation, scope, request_id)).fetchone()
    if row is None:
        return None
    if row['arguments'] != _encode(arguments):
        raise RequestConflict('request_id was committed with different arguments')
    return json.loads(row['result'])


def store_request_result(db: sqlite3.Connection, operation: str, scope: str, request_id: str,
                         arguments: dict, result: dict) -> None:
    db.execute('''
        INSERT INTO request_results (operation, scope, request_id, arguments, result)
        VALUES (?, ?, ?, ?, ?)
    ''', (operation, scope, request_id, _encode(arguments), _encode(result)))
