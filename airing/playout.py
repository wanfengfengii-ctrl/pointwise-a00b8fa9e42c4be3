from airing.receipts import AiringReceipt, append_receipt
from edition.releases import find_content_route, load_edition_menu
from edition.routes import route_for_key
from recordings.revisions import load_recording_revision


def _prompt(db, edition_id: str, menu_id: str):
    _, prompt = load_edition_menu(db, edition_id, menu_id)
    return prompt


def play_menu(db, call_id: str, edition_id: str, menu_id: str, tick: int,
              named: bool = False) -> AiringReceipt:
    prompt = _prompt(db, edition_id, menu_id)
    if named:
        return append_receipt(
            db, call_id=call_id, tick=tick, edition_id=edition_id, kind='menu',
            source_menu=menu_id, announced_menu=prompt.menu_id, prompt=prompt.text,
            named=True, content_id=None, next_edition_id=edition_id, next_menu=prompt.menu_id)
    return append_receipt(db, call_id=call_id, tick=tick, edition_id=edition_id, kind='menu',
                          source_menu=menu_id, announced_menu=prompt.menu_id, prompt=prompt.text)


def play_selection(db, call_id: str, edition_id: str, menu_id: str, key: str,
                   tick: int, named: bool = False) -> AiringReceipt:
    routes, _ = load_edition_menu(db, edition_id, menu_id)
    entry = route_for_key(routes, key)
    recording = load_recording_revision(db, entry.revision_id)
    prompt = _prompt(db, edition_id, entry.next_menu)
    if named:
        return append_receipt(
            db, call_id=call_id, tick=tick, edition_id=edition_id, kind='recording',
            source_menu=menu_id, announced_menu=prompt.menu_id, prompt=prompt.text,
            key=key, revision_id=recording.revision_id,
            recording_title=recording.title, recording_ticks=recording.ticks,
            named=True, content_id=entry.content_id, next_edition_id=edition_id,
            next_menu=entry.next_menu)
    return append_receipt(db, call_id=call_id, tick=tick, edition_id=edition_id, kind='recording',
                          source_menu=menu_id, announced_menu=prompt.menu_id, prompt=prompt.text,
                          key=key, revision_id=recording.revision_id,
                          recording_title=recording.title, recording_ticks=recording.ticks)


def switch_selection(db, call_id: str, edition_id: str, menu_id: str, key: str, tick: int,
                     target_edition_id: str) -> AiringReceipt:
    """A selection in the old window that hands the continuation to the target edition."""
    routes, _ = load_edition_menu(db, edition_id, menu_id)
    entry = route_for_key(routes, key)
    recording = load_recording_revision(db, entry.revision_id)
    found = find_content_route(db, target_edition_id, entry.content_id)
    if found is None:
        raise ValueError('the target edition is missing the content id')
    _, target_entry = found
    prompt = _prompt(db, target_edition_id, target_entry.next_menu)
    return append_receipt(
        db, call_id=call_id, tick=tick, edition_id=edition_id, kind='recording',
        source_menu=menu_id, announced_menu=prompt.menu_id, prompt=prompt.text,
        key=key, revision_id=recording.revision_id, recording_title=recording.title,
        recording_ticks=recording.ticks, named=True, content_id=entry.content_id,
        next_edition_id=target_edition_id, next_menu=target_entry.next_menu)


def switch_reannounce(db, call_id: str, edition_id: str, menu_id: str, tick: int,
                      target_edition_id: str) -> AiringReceipt:
    """Re-report the old-window prompt, then take keys from the target edition's same menu."""
    _, old_prompt = load_edition_menu(db, edition_id, menu_id)
    load_edition_menu(db, target_edition_id, menu_id)
    return append_receipt(
        db, call_id=call_id, tick=tick, edition_id=edition_id, kind='menu',
        source_menu=menu_id, announced_menu=old_prompt.menu_id, prompt=old_prompt.text,
        named=True, content_id=None, next_edition_id=target_edition_id, next_menu=menu_id)
