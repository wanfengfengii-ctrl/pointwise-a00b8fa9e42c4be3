from dataclasses import dataclass


@dataclass(frozen=True)
class RouteEntry:
    key: str
    revision_id: str
    next_menu: str
    content_id: str | None = None

    def to_payload(self) -> dict:
        payload = {'key': self.key, 'revision_id': self.revision_id, 'next_menu': self.next_menu}
        if self.content_id is not None:
            payload['content_id'] = self.content_id
        return payload


@dataclass(frozen=True)
class MenuRoutes:
    menu_id: str
    entries: tuple[RouteEntry, ...]


def validate_route_key(key: str) -> bool:
    return isinstance(key, str) and key.isascii() and key.isdecimal()


def route_for_key(menu: MenuRoutes, key: str) -> RouteEntry:
    for entry in menu.entries:
        if entry.key == key:
            return entry
    raise KeyError(key)
