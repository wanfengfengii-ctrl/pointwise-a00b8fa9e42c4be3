import json
from pathlib import Path

from tests.support import GuideFixture, emit_scenario


SWITCH_PATH = Path(__file__).with_name('samples') / 'switch.json'


def original_regression(guide):
    edition = guide.install()
    opened = guide.checked('POST', '/calls', {
        'call_id': 'demo', 'edition_id': edition['edition_id'], 'tick': 10,
    }, status=201)
    keys_path = '/calls/demo/keys'
    pending = guide.checked('POST', keys_path, {'request_id': 'prefix', 'tick': 11, 'digits': '1'})
    if (pending['airings'] or pending['window']['prefix'] != '1'
            or pending['window']['deadline'] != 14
            or pending['window']['announcement_id'] != opened['announcement_id']):
        raise AssertionError(f'unexpected pending window: {pending}')

    batch = {'request_id': 'batch', 'tick': 12, 'digits': '27'}
    guide.drop_committed(keys_path, batch)
    before = guide.checked('GET', '/calls/demo/history')['airings']
    guide.restart()
    replay = guide.checked('POST', keys_path, batch)
    actual = [[item['key'], item['revision_id']] for item in replay['airings']]
    expected = [['12', 'z-boat'], ['7', 'a-hall']]
    if actual != expected or replay['current_menu'] != 'root':
        raise AssertionError(f'unexpected batch result: {replay}')
    if [item['receipt_id'] for item in replay['airings']] != [item['receipt_id'] for item in before[1:]]:
        raise AssertionError('replay did not return original receipts')
    if guide.checked('GET', '/calls/demo/history')['airings'] != before:
        raise AssertionError('replay altered actual airing history')

    closed = guide.checked('POST', '/calls/demo/close', {'request_id': 'end'})
    recap = guide.checked('GET', f"/calls/demo/history?recap_id={closed['recap_id']}")
    origin = recap['airings'][1]['origin']
    downstream = {'menu': replay['current_menu'], 'interview': origin['interview_id'],
                  'window': [origin['start_tick'], origin['end_tick']],
                  'sequences': [item['sequence'] for item in recap['airings']]}
    downstream_expected = {'menu': 'root', 'interview': 'boat-source', 'window': [2, 6],
                           'sequences': [1, 2, 3]}
    if recap['airings'] != before or downstream != downstream_expected:
        raise AssertionError(f'unexpected recap: {recap}')
    emit_scenario('long_key.batched_remainder', {'open_tick': 10, 'batches': [[11, '1'], [12, '27']]},
                  expected, actual, downstream_expected, downstream,
                  ['keypad/digits.py', 'keypad/remainder.py', 'airing/receipts.py',
                   'airing/history.py', 'recordings/provenance.py'],
                  '拍 12 完成原菜单的 12 并在渡船菜单解释 7。样例把渡船录音固定到船工访谈 [2,6)。')
    return {'edition': edition, 'open': opened, 'pending': pending,
            'replayed_batch': replay, 'recap': recap}


def switch_demo(guide):
    sample = json.loads(SWITCH_PATH.read_text(encoding='utf-8'))
    for recording in sample['recordings']:
        guide.checked('POST', '/recordings', recording, status=201)
    for label in ('old', 'new'):
        edition_id = f'ferry-switch-{label}'
        guide.checked('POST', f'/drafts/{edition_id}', sample[label])
        guide.checked('POST', f'/drafts/{edition_id}/publish', {'edition_id': edition_id},
                      status=201)
    opened = guide.checked('POST', '/calls', {
        'call_id': 'switch', 'edition_id': 'ferry-switch-old', 'tick': 10,
    }, status=201)
    keys_path = '/calls/switch/keys'
    pending = guide.checked('POST', keys_path, {'request_id': 'prefix', 'tick': 11, 'digits': '1'})
    if pending['window']['prefix'] != '1' or pending['window']['deadline'] != 14:
        raise AssertionError(f'unexpected pending window: {pending}')
    accepted = guide.checked('POST', '/calls/switch/switch', {
        'request_id': 'switch', 'target_edition_id': 'ferry-switch-new',
    })
    if accepted != {'status': 'accepted', 'call_id': 'switch',
                    'target_edition_id': 'ferry-switch-new'}:
        raise AssertionError(f'unexpected switch result: {accepted}')

    batch = {'request_id': 'batch', 'tick': 12, 'digits': '27'}
    guide.drop_committed(keys_path, batch)
    before = guide.checked('GET', '/calls/switch/history')['airings']
    guide.restart()
    replay = guide.checked('POST', keys_path, batch)
    actual = [[item['edition_id'], item['key'], item['revision_id'], item['announced_menu']]
              for item in replay['airings']]
    expected = [['ferry-switch-old', '12', 'z-boat', 'landing'],
                ['ferry-switch-new', '7', 'm-steps', 'root']]
    if actual != expected:
        raise AssertionError(f'unexpected switch batch: {replay}')
    if [item['receipt_id'] for item in replay['airings']] != [item['receipt_id'] for item in before[1:]]:
        raise AssertionError('switch replay did not return original receipts')

    closed = guide.checked('POST', '/calls/switch/close', {'request_id': 'switch-end'})
    recap = guide.checked('GET', f"/calls/switch/history?recap_id={closed['recap_id']}")
    origin = recap['airings'][1]['origin']
    downstream = {'edition_id': replay['edition_id'], 'menu': replay['current_menu'],
                  'interview': origin['interview_id'],
                  'window': [origin['start_tick'], origin['end_tick']],
                  'versions': [item['edition_id'] for item in recap['airings']]}
    downstream_expected = {'edition_id': 'ferry-switch-new', 'menu': 'root',
                           'interview': 'boat-source', 'window': [2, 6],
                           'versions': ['ferry-switch-old', 'ferry-switch-old',
                                        'ferry-switch-new']}
    if recap['airings'] != before or downstream != downstream_expected:
        raise AssertionError(f'unexpected switch recap: {recap}')
    emit_scenario('switch.batched_remainder',
                  {'open_tick': 10, 'batches': [[11, '1'], [12, '27']],
                   'switch': 'ferry-switch-new'},
                  expected, actual, downstream_expected, downstream,
                  ['calls/switch.py', 'calls/switching.py', 'keypad/digits.py',
                   'airing/playout.py', 'airing/history.py'],
                  '旧窗 12 播旧版渡船录音并报读新版 landing，同批余键 7 由新版 landing 播 m-steps。')
    print(json.dumps({'switch_edition': accepted, 'open': opened, 'pending': pending,
                      'replayed_batch': replay, 'recap': recap},
                     ensure_ascii=True, indent=2))


def main():
    with GuideFixture() as guide:
        original = original_regression(guide)
        switch_demo(guide)
        print(json.dumps({'original': original}, ensure_ascii=True, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
