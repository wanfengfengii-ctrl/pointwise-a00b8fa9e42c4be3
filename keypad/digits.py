from airing.playout import play_menu, play_selection, switch_reannounce, switch_selection
from airing.receipts import RequestConflict, find_request_result, store_request_result
from calls.menu import is_named_edition, load_call, set_announced_menu
from calls.switching import consume_switch, load_switch
from calls.timing import advance_clock
from edition.releases import load_edition_menu
from keypad.expiry import resolve_expiry
from keypad.matching import match_digit
from keypad.remainder import DigitCursor
from keypad.windows import call_state, load_window, save_prefix, start_window


def validate_digits(digits: str) -> None:
    if not isinstance(digits, str) or any(digit not in '0123456789' for digit in digits):
        raise ValueError('digits must be a string containing only ASCII digits')


def _advance(db, call, receipt, pending_switch):
    """Announce a receipt, start its window and reload the now-active routes."""
    call = set_announced_menu(db, call, receipt.receipt_id)
    window = start_window(db, call, receipt)
    if pending_switch is not None and receipt.next_edition_id is not None \
            and receipt.next_edition_id != receipt.edition_id:
        consume_switch(db, call.call_id)
    routes, _ = load_edition_menu(db, call.edition_id, call.current_menu)
    return call, window, routes


def submit_keys(db, call_id: str, request_id: str, tick: int, digits: str) -> dict:
    arguments = {'tick': tick, 'digits': digits}
    prior = find_request_result(db, 'keys', call_id, request_id, arguments)
    if prior is not None:
        return prior
    validate_digits(digits)
    call = load_call(db, call_id)
    if call.closed:
        raise RequestConflict('call is closed')
    window = load_window(db, call_id)
    if window is None or window.announcement_id != call.announcement_id:
        raise ValueError('the call has no window for its current announcement')
    call = advance_clock(db, call, tick)
    pending_switch = load_switch(db, call_id)
    routes, _ = load_edition_menu(db, call.edition_id, call.current_menu)
    cursor = DigitCursor(digits)
    airings = []

    # Only the window present on entry can expire in this request.
    expiry = resolve_expiry(window, routes, tick)
    if expiry.kind != 'pending':
        if expiry.kind == 'selection':
            if pending_switch is not None:
                receipt = switch_selection(db, call_id, call.edition_id, call.current_menu,
                                           expiry.key, tick, pending_switch.target_edition_id)
            else:
                receipt = play_selection(db, call_id, call.edition_id, call.current_menu,
                                         expiry.key, tick,
                                         named=is_named_edition(db, call.edition_id))
            cursor.prepend(expiry.remainder)
        else:
            if pending_switch is not None:
                receipt = switch_reannounce(db, call_id, call.edition_id, call.current_menu,
                                            tick, pending_switch.target_edition_id)
            else:
                receipt = play_menu(db, call_id, call.edition_id, call.current_menu, tick,
                                    named=is_named_edition(db, call.edition_id))
        airings.append(receipt)
        call, window, routes = _advance(db, call, receipt, pending_switch)
        pending_switch = None

    prefix = window.prefix
    while cursor.has_next():
        digit = cursor.take()
        decision = match_digit(routes, prefix, digit)
        if decision.kind == 'waiting':
            prefix = decision.prefix
            continue
        if decision.kind == 'invalid':
            raise ValueError(f'digits {prefix + digit!r} have no route in menu {routes.menu_id!r}')

        if pending_switch is not None:
            receipt = switch_selection(db, call_id, call.edition_id, call.current_menu,
                                       decision.key, tick, pending_switch.target_edition_id)
        else:
            receipt = play_selection(db, call_id, call.edition_id, call.current_menu,
                                     decision.key, tick,
                                     named=is_named_edition(db, call.edition_id))
        airings.append(receipt)
        call, window, routes = _advance(db, call, receipt, pending_switch)
        pending_switch = None
        prefix = window.prefix
        cursor.prepend(decision.remainder)

    if prefix != window.prefix:
        window = save_prefix(db, window, prefix)
    result = {**call_state(call, window), 'airings': [receipt.to_payload() for receipt in airings]}
    store_request_result(db, 'keys', call_id, request_id, arguments, result)
    return result
