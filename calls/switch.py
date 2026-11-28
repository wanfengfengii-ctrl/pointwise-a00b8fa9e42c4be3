from airing.receipts import RequestConflict, find_request_result, store_request_result
from calls.menu import is_named_edition, load_call
from calls.switching import create_switch, has_switch
from edition.releases import load_edition, load_edition_menu, load_edition_menus
from keypad.matching import longest_complete_prefix
from keypad.windows import load_window


class MissingContinuations(ValueError):
    def __init__(self, missing_content_ids, missing_menu_ids):
        super().__init__('the target edition is missing continuations')
        self.missing_content_ids = sorted(missing_content_ids)
        self.missing_menu_ids = sorted(missing_menu_ids)

    def to_payload(self) -> dict:
        return {
            'error': 'missing_continuations',
            'missing_content_ids': self.missing_content_ids,
            'missing_menu_ids': self.missing_menu_ids,
        }


def still_possible_selections(menu, prefix: str):
    """Entries the buffered prefix can still resolve to at the deadline.

    Any entry extending the prefix can still be completed by later digits; the
    longest complete prefix is the one a deadline fallback would select.
    """
    possible = {entry.key: entry for entry in menu.entries if entry.key.startswith(prefix)}
    fallback = longest_complete_prefix(menu, prefix)
    if fallback is not None:
        possible.setdefault(fallback, next(entry for entry in menu.entries
                                           if entry.key == fallback))
    return list(possible.values())


def accept_switch(db, call_id: str, request_id: str, target_edition_id: str) -> dict:
    arguments = {'target_edition_id': target_edition_id}
    prior = find_request_result(db, 'switch', call_id, request_id, arguments)
    if prior is not None:
        return prior
    if not isinstance(target_edition_id, str) or not target_edition_id.strip():
        raise ValueError('target_edition_id must be a nonempty string')
    call = load_call(db, call_id)
    target = load_edition(db, target_edition_id)
    if call.closed:
        raise RequestConflict('call is closed')
    if target.edition_id == call.edition_id:
        raise RequestConflict('call already uses the target edition')
    if has_switch(db, call_id):
        raise RequestConflict('a switch is already accepted for this call')
    if not is_named_edition(db, call.edition_id) or not is_named_edition(db, target.edition_id):
        raise ValueError('both editions must carry content ids')
    window = load_window(db, call_id)
    if window is None or window.announcement_id != call.announcement_id:
        raise ValueError('the call has no window for its current announcement')
    if call.tick >= window.deadline:
        raise ValueError('the announced window is no longer valid')

    source_menu, _ = load_edition_menu(db, call.edition_id, call.current_menu)
    target_menus = load_edition_menus(db, target.edition_id)
    target_contents = {entry.content_id
                       for menu in target_menus.values() for entry in menu.entries}
    missing_contents = {entry.content_id
                        for entry in still_possible_selections(source_menu, window.prefix)
                        if entry.content_id not in target_contents}
    missing_menus = set()
    if (longest_complete_prefix(source_menu, window.prefix) is None
            and call.current_menu not in target_menus):
        missing_menus.add(call.current_menu)
    if missing_contents or missing_menus:
        raise MissingContinuations(missing_contents, missing_menus)

    create_switch(db, call_id, target.edition_id)
    result = {'status': 'accepted', 'call_id': call_id,
              'target_edition_id': target.edition_id}
    store_request_result(db, 'switch', call_id, request_id, arguments, result)
    return result
