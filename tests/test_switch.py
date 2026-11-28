import json
from pathlib import Path

from tests.support import GuideCase, emit_scenario


SWITCH_PATH = Path(__file__).resolve().parents[1] / 'samples' / 'switch.json'


def switch_sample():
    return json.loads(SWITCH_PATH.read_text(encoding='utf-8'))


def legacy(draft):
    return {
        'root': draft['root'],
        'menus': {
            menu_id: [{name: route[name] for name in ('key', 'revision_id', 'next_menu')}
                      for route in routes]
            for menu_id, routes in draft['menus'].items()
        },
    }


def rekey(draft, renames):
    renamed = {'root': renames.get(draft['root'], draft['root']), 'menus': {}}
    for menu_id, routes in draft['menus'].items():
        renamed['menus'][renames.get(menu_id, menu_id)] = [
            {**route, 'next_menu': renames.get(route['next_menu'], route['next_menu'])}
            for route in routes
        ]
    return renamed


class SwitchCase(GuideCase):
    def setUp(self):
        super().setUp()
        self.sample = switch_sample()
        self.guide.install(edition_id='ferry-day')
        for recording in self.sample['recordings']:
            self.post('/recordings', recording, 201)
        for label in ('old', 'new'):
            self.post(f'/drafts/{label}', self.sample[label])
            self.post(f'/drafts/{label}/publish', {'edition_id': f'ferry-switch-{label}'}, 201)

    def publish(self, draft_id, draft, edition_id):
        self.post(f'/drafts/{draft_id}', draft)
        return self.post(f'/drafts/{draft_id}/publish', {'edition_id': edition_id}, 201)

    def switch(self, request_id='s1', target='ferry-switch-new', *, call_id='c', status=200):
        return self.post(f'/calls/{call_id}/switch', {
            'request_id': request_id, 'target_edition_id': target,
        }, status)

    def open_old(self, call_id='c', tick=10, edition_id='ferry-switch-old'):
        return self.post('/calls', {
            'call_id': call_id, 'edition_id': edition_id, 'tick': tick,
        }, 201)


class SwitchContentTests(SwitchCase):
    def test_content_ids_round_trip(self):
        self.assertEqual(self.get('/drafts/old'), self.sample['old'])

    def test_duplicate_content_id_rejected(self):
        duplicate = json.loads(json.dumps(self.sample['new']))
        duplicate['menus']['quay'][0]['content_id'] = 'pier-story'
        self.post('/drafts/duplicate', duplicate)
        issues = self.post('/drafts/duplicate/review', {})['issues']
        self.assertIn({'code': 'duplicate_content_id', 'menu': 'root', 'key': '1',
                       'reference': 'pier-story'}, issues)
        self.assertIn({'code': 'duplicate_content_id', 'menu': 'quay', 'key': '2',
                       'reference': 'pier-story'}, issues)
        refused = self.post('/drafts/duplicate/publish', {'edition_id': 'dup-day'}, 422)
        self.assertEqual(refused['error'], 'draft_rejected')
        self.get('/editions/dup-day', 404)

    def test_mixed_content_ids_rejected(self):
        mixed = json.loads(json.dumps(self.sample['new']))
        del mixed['menus']['quay'][0]['content_id']
        self.post('/drafts/mixed', mixed, 422)

    def test_legacy_drafts_unchanged(self):
        self.publish('plain', legacy(self.sample['new']), 'plain-day')
        opened = self.post('/calls', {'call_id': 'legacy', 'edition_id': 'plain-day',
                                      'tick': 10}, 201)
        self.assertNotIn('content_id', opened['airings'][0])
        self.assertNotIn('next_edition_id', opened['airings'][0])


class SwitchFlowTests(SwitchCase):
    def test_switch_batched_remainder(self):
        self.open_old()
        self.keys('prefix', 11, '1', call_id='c')
        accepted = self.switch()
        self.assertEqual(accepted, {'status': 'accepted', 'call_id': 'c',
                                    'target_edition_id': 'ferry-switch-new'})
        state = self.get('/calls/c')
        self.assertEqual((state['edition_id'], state['current_menu'], state['tick']),
                         ('ferry-switch-old', 'root', 11))
        self.assertEqual(state['window']['prefix'], '1')
        result = self.keys('batch', 12, '27', call_id='c')
        actual = [[row['edition_id'], row['key'], row['revision_id'], row['announced_menu']]
                  for row in result['airings']]
        expected = [['ferry-switch-old', '12', 'z-boat', 'landing'],
                    ['ferry-switch-new', '7', 'm-steps', 'root']]
        self.assertEqual(actual, expected)
        self.assertEqual((result['edition_id'], result['current_menu']),
                         ('ferry-switch-new', 'root'))
        self.assertEqual(result['window']['deadline'], 16)
        boat, stairs = result['airings']
        self.assertEqual((boat['content_id'], boat['next_edition_id'], boat['next_menu']),
                         ('boat-story', 'ferry-switch-new', 'landing'))
        self.assertEqual(boat['prompt'], '按 7 听石阶录音')
        self.assertEqual((stairs['content_id'], stairs['next_menu']), ('stone-stairs', 'root'))
        self.assertEqual(len(self.history('c')), 3)

    def test_switch_deadline_short_key(self):
        self.open_old()
        self.keys('prefix', 11, '1', call_id='c')
        self.switch()
        result = self.keys('due', 14, '2', call_id='c')
        actual = [[row['key'], row['revision_id'], row['announced_menu']]
                  for row in result['airings']]
        self.assertEqual(actual, [['1', 'a-pier', 'quay'], ['2', 'a-hall', 'root']])
        self.assertEqual([row['edition_id'] for row in result['airings']],
                         ['ferry-switch-old', 'ferry-switch-new'])
        self.assertEqual(result['airings'][0]['next_menu'], 'quay')

    def test_switch_reannounce_same_menu(self):
        trim = json.loads(json.dumps(self.sample['old']))
        trim['menus']['root'] = [route for route in trim['menus']['root']
                                 if route['content_id'] == 'boat-story']
        del trim['menus']['pier']
        self.publish('trim', trim, 'ferry-switch-trim')
        self.open_old(edition_id='ferry-switch-trim')
        pending = self.keys('prefix', 11, '1', call_id='c')
        self.assertEqual(pending['window']['prefix'], '1')
        self.switch()
        result = self.keys('due', 14, '', call_id='c')
        self.assertEqual(len(result['airings']), 1)
        reannouncement = result['airings'][0]
        self.assertEqual((reannouncement['kind'], reannouncement['edition_id'],
                          reannouncement['next_edition_id']),
                         ('menu', 'ferry-switch-trim', 'ferry-switch-new'))
        self.assertEqual(reannouncement['prompt'], '按 12 听渡船录音')
        self.assertEqual((result['edition_id'], result['current_menu']),
                         ('ferry-switch-new', 'root'))
        self.assertEqual(result['window']['deadline'], 18)
        self.assertEqual(self.keys('after', 15, '12', call_id='c')['airings'][0]['revision_id'],
                         'hours-guide')

    def test_switch_missing_content(self):
        target = json.loads(json.dumps(self.sample['new']))
        target['menus']['root'] = [route for route in target['menus']['root']
                                   if route['content_id'] != 'pier-story']
        del target['menus']['quay']
        target['menus']['root'].append(
            {'key': '2', 'revision_id': 'a-hall', 'next_menu': 'root',
             'content_id': 'tide-label'})
        self.publish('target', target, 'ferry-switch-no-pier')
        self.open_old()
        self.keys('prefix', 11, '1', call_id='c')
        refused = self.switch(target='ferry-switch-no-pier', status=422)
        self.assertEqual(refused, {'error': 'missing_continuations',
                                   'missing_content_ids': ['pier-story'],
                                   'missing_menu_ids': []})
        self.assertEqual(self.get('/calls/c')['window']['prefix'], '1')
        self.switch()
        self.assertEqual(self.get('/calls/c')['window']['prefix'], '1')

    def test_switch_missing_menu(self):
        target = rekey(json.loads(json.dumps(self.sample['new'])), {'root': 'entry'})
        self.publish('target', target, 'ferry-switch-entry')
        trim = {'root': 'root', 'menus': {'root': [
            {'key': '12', 'revision_id': 'z-boat', 'next_menu': 'ferry',
             'content_id': 'boat-story'}],
            'ferry': [{'key': '7', 'revision_id': 'a-hall', 'next_menu': 'root',
                       'content_id': 'tide-label'}]}}
        self.publish('trim', trim, 'ferry-switch-trim')
        self.open_old(edition_id='ferry-switch-trim')
        self.keys('prefix', 11, '1', call_id='c')
        refused = self.switch(target='ferry-switch-entry', status=422)
        self.assertEqual(refused, {'error': 'missing_continuations',
                                   'missing_content_ids': [],
                                   'missing_menu_ids': ['root']})

    def test_switch_checks_expiry_fallback_entries(self):
        source = {'root': 'root', 'menus': {'root': [
            {'key': '1', 'revision_id': 'a-pier', 'next_menu': 'pier',
             'content_id': 'pier-story'},
            {'key': '123', 'revision_id': 'z-boat', 'next_menu': 'ferry',
             'content_id': 'boat-story'}],
            'pier': [{'key': '2', 'revision_id': 'm-steps', 'next_menu': 'root',
                      'content_id': 'stone-stairs'}],
            'ferry': [{'key': '7', 'revision_id': 'a-hall', 'next_menu': 'root',
                       'content_id': 'tide-label'}]}}
        self.publish('src', source, 'ferry-switch-src')
        target = json.loads(json.dumps(self.sample['new']))
        target['menus']['root'] = [route for route in target['menus']['root']
                                   if route['content_id'] not in {'pier-story', 'boat-story'}]
        del target['menus']['quay']
        target['menus']['root'].append(
            {'key': '123', 'revision_id': 'z-boat', 'next_menu': 'landing',
             'content_id': 'boat-story'})
        self.publish('target', target, 'ferry-switch-no-pier')
        self.open_old(edition_id='ferry-switch-src')
        pending = self.keys('prefix', 11, '12', call_id='c')
        self.assertEqual(pending['window']['prefix'], '12')
        # "12" only extends to key 123, but key 1 still falls back at the deadline.
        refused = self.switch(target='ferry-switch-no-pier', status=422)
        self.assertEqual(refused['missing_content_ids'], ['pier-story'])


class SwitchConflictTests(SwitchCase):
    def test_conflicts(self):
        self.open_old()
        self.keys('prefix', 11, '1', call_id='c')
        self.switch(target='ferry-switch-old', status=409)
        self.switch(target='ferry-day', status=422)
        self.assertEqual(self.switch(target='absent', status=404)['id'], 'absent')
        self.switch(call_id='absent', status=404)
        accepted = self.switch()
        self.switch('s2', status=409)
        self.switch('s1', target='ferry-switch-new')
        self.switch('s1', target='ferry-switch-old', status=409)
        self.guide.restart()
        self.assertEqual(self.switch(), accepted)
        self.close_call('end', call_id='c')
        self.switch('s3', status=409)

    def test_switch_accepts_empty_prefix_window(self):
        opened = self.open_old()
        self.assertEqual(self.switch()['status'], 'accepted')
        self.assertEqual(self.get('/calls/c')['window'], opened['window'])
        self.assertEqual({key: value for key, value in self.history('c')[-1].items()
                          if key != 'origin'}, opened['airings'][0])


class SwitchReplayTests(SwitchCase):
    def test_switch_and_keys_replay_recap(self):
        self.open_old()
        self.keys('prefix', 11, '1', call_id='c')
        self.switch()
        payload = {'request_id': 'batch', 'tick': 12, 'digits': '27'}
        self.guide.drop_committed('/calls/c/keys', payload)
        before = self.history('c')
        self.guide.restart()
        replay = self.post('/calls/c/keys', payload)
        self.assertEqual(replay['airings'], [
            {field: value for field, value in row.items() if field != 'origin'}
            for row in before[1:]])
        self.assertEqual(self.switch(), {'status': 'accepted', 'call_id': 'c',
                                         'target_edition_id': 'ferry-switch-new'})
        closed = self.close_call('end', call_id='c')
        recap = self.get(f"/calls/c/history?recap_id={closed['recap_id']}")
        self.assertEqual(recap['airings'], before)
        origin = recap['airings'][1]['origin']
        self.assertEqual((origin['interview_id'], origin['start_tick'], origin['end_tick']),
                         ('boat-source', 2, 6))
        self.assertEqual(recap['airings'][2]['edition_id'], 'ferry-switch-new')
        emit_scenario(
            'switch.batched_remainder', {'open_tick': 10, 'batches': [[11, '1'], [12, '27']]},
            [['ferry-switch-old', '12', 'z-boat'], ['ferry-switch-new', '7', 'm-steps']],
            [[row['edition_id'], row['key'], row['revision_id']] for row in before[1:]],
            {'edition_id': 'ferry-switch-new', 'menu': 'root', 'deadline': 16},
            {'edition_id': replay['edition_id'], 'menu': replay['current_menu'],
             'deadline': replay['window']['deadline']},
            ['calls/switch.py', 'calls/switching.py', 'keypad/digits.py', 'airing/playout.py'],
            '旧窗键 12 播旧渡船录音并报读新版 landing，余键 7 在新版 landing 播 m-steps。')

    def test_switch_buffered_long_key_moves_to_new_edition(self):
        source = json.loads(json.dumps(self.sample['old']))
        source['menus']['root'].append({'key': '123', 'revision_id': 'a-pier',
                                        'next_menu': 'pier', 'content_id': 'pier-plus'})
        target = json.loads(json.dumps(self.sample['new']))
        target['menus']['root'].append({'key': '123', 'revision_id': 'a-pier',
                                        'next_menu': 'quay', 'content_id': 'pier-plus'})
        self.publish('src', source, 'ferry-switch-src')
        self.publish('target', target, 'ferry-switch-target')
        self.open_old('k', edition_id='ferry-switch-src')
        self.keys('buffered', 11, '12', call_id='k')
        self.switch(target='ferry-switch-target', call_id='k')
        result = self.keys('finish', 12, '3', call_id='k')
        first = result['airings'][0]
        self.assertEqual((first['edition_id'], first['key'], first['revision_id'],
                          first['content_id'], first['announced_menu']),
                         ('ferry-switch-src', '123', 'a-pier', 'pier-plus', 'quay'))
        self.assertEqual((result['edition_id'], result['current_menu']),
                         ('ferry-switch-target', 'quay'))
