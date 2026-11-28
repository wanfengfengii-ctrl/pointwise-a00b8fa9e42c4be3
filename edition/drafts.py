from dataclasses import asdict, dataclass
import json
import sqlite3

from edition.routes import MenuRoutes, RouteEntry


@dataclass(frozen=True)
class EditionDraft:
    draft_id: str
    root: str
    menus: dict[str, MenuRoutes]

    def to_payload(self) -> dict:
        return {
            'root': self.root,
            'menus': {
                menu_id: [_route_payload(entry) for entry in menu.entries]
                for menu_id, menu in self.menus.items()
            },
        }


def _route_payload(entry: RouteEntry) -> dict:
    payload = asdict(entry)
    if payload['content_id'] is None:
        del payload['content_id']
    return payload


def create_draft_schema(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS edition_drafts (
            draft_id TEXT PRIMARY KEY NOT NULL,
            document TEXT NOT NULL
        )
    ''')


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _parse_draft(draft_id, root, menus):
    if not _nonempty(draft_id) or not _nonempty(root) or not isinstance(menus, dict):
        raise ValueError('draft and root need identifiers and menus must be an object')
    parsed = {}
    named = False
    for menu_id, entries in menus.items():
        if not _nonempty(menu_id) or not isinstance(entries, list):
            raise ValueError('each named menu must contain a route array')
        routes = []
        for index, entry in enumerate(entries):
            if (not isinstance(entry, dict)
                    or not set(entry) <= {'key', 'revision_id', 'next_menu', 'content_id'}
                    or not {'key', 'revision_id', 'next_menu'} <= set(entry)
                    or not isinstance(entry['key'], str)
                    or not _nonempty(entry['revision_id']) or not _nonempty(entry['next_menu'])):
                raise ValueError(f'invalid route shape in menu {menu_id!r} at index {index}')
            content_id = entry.get('content_id')
            if content_id is not None:
                if not _nonempty(content_id):
                    raise ValueError(f'invalid content_id in menu {menu_id!r} at index {index}')
                named = True
            routes.append(RouteEntry(entry['key'], entry['revision_id'], entry['next_menu'],
                                     content_id))
        parsed[menu_id] = MenuRoutes(menu_id, tuple(routes))
    if named:
        for menu_id, menu in parsed.items():
            for entry in menu.entries:
                if entry.content_id is None:
                    raise ValueError(
                        f'all routes in a named draft need content_id (menu {menu_id!r})')
    return EditionDraft(draft_id, root, parsed)


def store_draft(db: sqlite3.Connection, draft_id: str, root: str, menus: dict) -> EditionDraft:
    draft = _parse_draft(draft_id, root, menus)
    db.execute('''
        INSERT INTO edition_drafts (draft_id, document) VALUES (?, ?)
        ON CONFLICT(draft_id) DO UPDATE SET document = excluded.document
    ''', (draft_id, json.dumps(draft.to_payload(), sort_keys=True)))
    return draft


def load_draft(db: sqlite3.Connection, draft_id: str) -> EditionDraft:
    row = db.execute('SELECT document FROM edition_drafts WHERE draft_id = ?',
                     (draft_id,)).fetchone()
    if row is None:
        raise KeyError(draft_id)
    return _parse_draft(draft_id, **json.loads(row['document']))
