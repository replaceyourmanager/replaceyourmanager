"""Offline security regressions using fake providers and temporary SQLite."""
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import itertools
from flask.testing import FlaskClient

from rym_api.app import create_app
from rym_api.client_identity import ClientIdentity
from rym_api.security_state import SecurityState
from rym_api.share import FilmStore
from rym_api.providers import LiteLLMProvider
from rym_api.admission import ProviderAdmission


@pytest.fixture(autouse=True)
def paid_request_ids(monkeypatch):
    original = FlaskClient.post
    numbers = itertools.count(1)

    def post(self, *args, **kwargs):
        path = args[0] if args else kwargs.get('path', '')
        body = kwargs.get('json')
        if path in ('/api/escalate', '/api/film/short', '/api/film/scene'):
            self.get('/healthz')
        if isinstance(body, dict) and (path in ('/api/escalate', '/api/film/short') or
                                       (path == '/api/film/scene' and body.get('scene', 1) == 1)):
            kwargs['json'] = {'request_id': f'synthetic-hardening-{next(numbers):016d}', **body}
        if path == '/api/films' and isinstance(body, dict) and body.get('confirm_publication') is True \
                and 'preview_token' not in body:
            preview = original(self, '/api/films/preview', json=body)
            if preview.status_code == 200:
                kwargs['json'] = {**body, 'preview_token': preview.get_json()['preview_token']}
        return original(self, *args, **kwargs)

    monkeypatch.setattr(FlaskClient, 'post', post)


class Writer:
    name = 'fake'

    def __init__(self, question='Can we fix backups?', line='We need a meeting.'):
        self.calls = 0
        self.question = question
        self.line = line
        self.lock = threading.Lock()
        self.users = []

    def complete(self, system, user):
        with self.lock:
            self.calls += 1
            self.users.append(user)
        return json.dumps({'reply': self.line,
                           'artifact': {'type': 'rag_slide', 'title': 'Meeting', 'status': 'amber', 'bullets': ['Meet']},
                           'lines': [{'speaker': 'escalator', 'text': self.line}],
                           'safety': {'clean_question': self.question, 'names_removed': [],
                                      'gallery_safe': True, 'category': None}})


def make(tmp_path, provider=None, **options):
    config = {'DATA_DIR': str(tmp_path), 'SECRET': 'synthetic-audit-secret',
              'RATE_LIMIT': 100, 'SEED': 1, **options}
    return create_app(provider=provider, config=config)


def scene(client, n, previous=None, question='Can we fix backups?'):
    previous = previous or []
    body = {'scene': n, 'question': question, 'previous': previous}
    body.update({'manager': 'escalator'} if n == 1 else {'cast': previous[0]['cast']})
    return client.post('/api/film/scene', json=body)


def full_film(client, question='Can we fix backups?'):
    scenes = []
    for n in range(1, 6):
        response = scene(client, n, scenes, question)
        assert response.status_code == 200, response.get_json()
        scenes.append(response.get_json())
    return scenes


def publish(client, scenes, question='Can we fix backups?'):
    return client.post('/api/films', json={'question': question, 'cast': scenes[0]['cast'],
                                           'scenes': scenes, 'confirm_publication': True})


def test_sequential_replay_and_legitimate_continuation(tmp_path):
    writer = Writer()
    client = make(tmp_path, writer).test_client()
    first = scene(client, 1).get_json()
    second = scene(client, 2, [first])
    replay = scene(client, 2, [first])
    assert second.status_code == replay.status_code == 200
    assert second.get_json() == replay.get_json()
    assert writer.calls == 2
    assert scene(client, 3, [first, second.get_json()]).status_code == 200
    assert writer.calls == 3


def test_scene_one_request_id_is_idempotent(tmp_path):
    writer = Writer()
    client = make(tmp_path, writer, RATE_LIMIT=1).test_client()
    body = {'scene': 1, 'question': 'Can we fix backups?', 'manager': 'escalator',
            'request_id': 'synthetic-request-0001'}
    first = client.post('/api/film/scene', json=body)
    second = client.post('/api/film/scene', json=body)
    assert first.status_code == second.status_code == 200
    assert first.get_json() == second.get_json()
    assert writer.calls == 1
    assert client.post('/api/film/scene', json={**body, 'question': 'Another question'}).status_code == 400


def test_scene_one_concurrent_duplicate_does_not_reenter_provider(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class Slow(Writer):
        def complete(self, system, user):
            entered.set()
            assert release.wait(3)
            return super().complete(system, user)

    writer = Slow()
    app = make(tmp_path, writer)
    client = app.test_client()
    client.get('/')
    body = {'scene': 1, 'question': 'Can we fix backups?',
            'request_id': 'synthetic-request-0002'}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(lambda: client.post('/api/film/scene', json=body))
        assert entered.wait(3)
        duplicate = client.post('/api/film/scene', json=body)
        assert duplicate.status_code == 409
        release.set()
        assert first.result().status_code == 200
    assert writer.calls == 1


def test_concurrent_duplicate_is_in_progress_then_cached(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class Slow(Writer):
        def complete(self, system, user):
            if self.calls == 1:
                entered.set()
                assert release.wait(3)
            return super().complete(system, user)

    writer = Slow()
    app = make(tmp_path, writer)
    client = app.test_client()
    first = scene(client, 1).get_json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(lambda: scene(client, 2, [first]))
        assert entered.wait(3)
        duplicate = scene(client, 2, [first])
        assert duplicate.status_code == 409
        assert duplicate.get_json()['code'] == 'generation_in_progress'
        release.set()
        assert future.result().status_code == 200
    assert scene(client, 2, [first]).status_code == 200
    assert writer.calls == 2


def test_interrupted_reservation_becomes_terminal_without_new_call(tmp_path):
    writer = Writer()
    app = make(tmp_path, writer, GENERATION_LEASE=180)
    client = app.test_client()
    first = scene(client, 1).get_json()
    state = SecurityState(tmp_path / 'films.sqlite3', 100, lease_seconds=180)
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        owner = db.execute('SELECT owner FROM generations WHERE id = ?', (first['generation_id'],)).fetchone()[0]
    status, _ = state.claim(first['generation_id'], first['question'], first['cast'], 2, [first], owner=owner)
    assert status == 'reserved'
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        db.execute("UPDATE generation_scenes SET started = ? WHERE scene = 2", (time.time() - 200,))
    retry = scene(client, 2, [first])
    assert retry.status_code == 503 and retry.get_json()['code'] == 'generation_failed'
    assert writer.calls == 1


def test_expired_continuation_is_rejected(tmp_path):
    writer = Writer()
    app = make(tmp_path, writer)
    client = app.test_client()
    first = scene(client, 1).get_json()
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        db.execute('UPDATE generations SET expires = ? WHERE id = ?',
                   (time.time() - 1, first['generation_id']))
    response = scene(client, 2, [first])
    assert response.status_code == 410 and response.get_json()['code'] == 'generation_expired'
    assert writer.calls == 1


def test_untrusted_proxy_and_chain_validation(tmp_path):
    writer = Writer()
    c = make(tmp_path, writer, RATE_LIMIT=1, TRUSTED_PROXIES='10.0.0.1/32', PROXY_HOPS=1).test_client()
    request = {'problem': 'meeting', 'agent': 'escalator'}
    assert c.post('/api/escalate', json=request, headers={'X-Forwarded-For': '198.51.100.1'}).status_code == 200
    assert c.post('/api/escalate', json=request, headers={'X-Forwarded-For': '198.51.100.2'}).status_code == 429
    resolver = ClientIdentity('10.0.0.1/32,10.0.0.2/32', 2)
    assert resolver.resolve('10.0.0.2', '198.51.100.9, 10.0.0.1') == '198.51.100.9'
    assert resolver.resolve('10.0.0.2', 'bad, 10.0.0.1') == '10.0.0.2'
    assert resolver.resolve('10.0.0.2', '198.51.100.9, 203.0.113.2') == '10.0.0.2'


def test_budget_shared_across_restart_and_instances(tmp_path):
    writer = Writer()
    body = {'problem': 'meeting', 'agent': 'escalator'}
    one = make(tmp_path, writer, DAILY_LLM_CALLS=1).test_client()
    two = make(tmp_path, writer, DAILY_LLM_CALLS=1).test_client()
    assert one.post('/api/escalate', json=body).status_code == 200
    stopped = two.post('/api/escalate', json=body)
    assert stopped.status_code == 503 and stopped.get_json()['code'] == 'out_of_office'
    assert writer.calls == 1
    three = make(tmp_path, writer, DAILY_LLM_CALLS=1).test_client()
    assert three.post('/api/escalate', json=body).status_code == 503


def test_parallel_instances_share_atomic_allowance(tmp_path):
    writer = Writer()
    apps = [make(tmp_path, writer, DAILY_LLM_CALLS=1) for _ in range(2)]
    ready = threading.Barrier(2)
    def post(app, ip):
        ready.wait(3)
        return app.test_client().post('/api/escalate', json={'problem': 'meeting', 'agent': 'escalator'},
                                      environ_base={'REMOTE_ADDR': ip}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(post, apps[0], '198.51.100.1')
        b = pool.submit(post, apps[1], '198.51.100.2')
        assert sorted([a.result(), b.result()]) == [200, 503]
    assert writer.calls == 1


def test_budget_circuit_persists_and_usage_is_recorded(tmp_path):
    class Exhausted:
        name = 'fake'
        def complete(self, system, user):
            raise RuntimeError('Budget has been exceeded')
    failed = make(tmp_path, Exhausted()).test_client().post(
        '/api/escalate', json={'problem': 'meeting', 'agent': 'escalator'})
    assert failed.status_code == 503 and failed.get_json()['code'] == 'out_of_office'
    good = Writer()
    retry = make(tmp_path, good).test_client().post(
        '/api/escalate', json={'problem': 'meeting', 'agent': 'escalator'})
    assert retry.status_code == 503 and good.calls == 0
    state = SecurityState(tmp_path / 'films.sqlite3', 100)
    state.record_usage({'prompt_tokens': 12, 'completion_tokens': 5})
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        assert db.execute('SELECT input_tokens, output_tokens FROM resource_days').fetchone() == (12, 5)


def test_litellm_usage_is_recorded_without_network(tmp_path):
    class LocalLiteLLM(LiteLLMProvider):
        def _call(self, system, user, max_tokens=None):
            return {'choices': [{'message': {'content': json.dumps({
                'reply': 'Meeting.', 'artifact': {'type': 'rag_slide', 'title': 'Meeting',
                                                   'status': 'amber', 'bullets': ['Meet']}})},
                                 'finish_reason': 'stop'}],
                    'usage': {'prompt_tokens': 20, 'completion_tokens': 8}}
    client = make(tmp_path, LocalLiteLLM('http://invalid.local', 'fake')).test_client()
    assert client.post('/api/escalate', json={'problem': 'meeting', 'agent': 'escalator'}).status_code == 200
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        assert db.execute('SELECT input_tokens, output_tokens FROM resource_days').fetchone() == (20, 8)


def test_report_dedup_and_existing_published_film(tmp_path):
    client = make(tmp_path).test_client()
    scenes = full_film(client)
    saved = publish(client, scenes)
    assert saved.status_code == 201, saved.get_json()
    fid = saved.get_json()['id']
    for _ in range(3):
        assert client.post(f'/api/films/{fid}/report').status_code == 200
    assert client.get(f'/api/films/{fid}').status_code == 200
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        assert db.execute('SELECT reports FROM films WHERE id = ?', (fid,)).fetchone()[0] == 1
        assert db.execute('SELECT reporter FROM film_reporters').fetchone()[0] != '127.0.0.1'
    assert client.post(f'/api/films/{fid}/report', environ_base={'REMOTE_ADDR': '198.51.100.1'}).status_code == 200
    assert client.post(f'/api/films/{fid}/report', environ_base={'REMOTE_ADDR': '198.51.100.2'}).status_code == 200
    assert client.get(f'/api/films/{fid}').status_code == 404
    # Existing SQLite film format remains readable after creating a new app instance.
    second = make(tmp_path, ADMIN_TOKEN='synthetic-admin').test_client()
    assert second.post(f'/api/admin/films/{fid}/hide', headers={'Authorization': 'Bearer synthetic-admin'}).status_code == 200
    assert second.delete(f'/api/admin/films/{fid}/hide', headers={'Authorization': 'Bearer synthetic-admin'}).status_code == 200
    assert second.get(f'/api/films/{fid}').status_code == 200


def test_reporter_key_retention_is_bounded_for_featured_films(tmp_path):
    client = make(tmp_path).test_client()
    fid = publish(client, full_film(client)).get_json()['id']
    client.post(f'/api/films/{fid}/report')
    store = FilmStore(tmp_path / 'films.sqlite3')
    assert store.set_featured(fid, True)
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        db.execute('UPDATE film_reporters SET created = ?', (time.time() - 91 * 86400,))
    store.cleanup_expired()
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM film_reporters').fetchone()[0] == 0
    assert client.get(f'/api/films/{fid}').status_code == 200


def test_model_verdict_cannot_publish_identifying_text(tmp_path):
    question = 'Alice at Acme wants a raise'
    writer = Writer(question=question, line='Alice at Acme wants a meeting.')
    client = make(tmp_path, writer).test_client()
    first = scene(client, 1, question=question).get_json()
    assert first['shareable'] is False
    assert 'Alice' not in writer.users[0] and 'Acme' not in writer.users[0]
    # API rechecks every signed scene, including later dialogue and artifacts.
    safe = Writer()
    other = make(tmp_path / 'other', safe).test_client()
    scenes = full_film(other)
    assert publish(other, scenes).status_code == 201
    assert other.post('/api/films', json={'question': 'Can we fix backups?', 'cast': scenes[0]['cast'],
                                          'scenes': scenes}).status_code == 400


def test_later_stage_direction_is_screened_before_publication(tmp_path):
    class UnsafeStage(Writer):
        def complete(self, system, user):
            payload = json.loads(super().complete(system, user))
            system_text = system if isinstance(system, str) else '\n'.join(system)
            if 'Scene 2 of 5' in system_text:
                payload['lines'][0]['action'] = 'calls Alice at Acme'
            return json.dumps(payload)
    writer = UnsafeStage()
    client = make(tmp_path, writer).test_client()
    scenes = full_film(client)
    assert scenes[0]['shareable'] is True
    assert publish(client, scenes).status_code == 403


def test_global_capacity_and_client_limit(tmp_path):
    active = 0
    peak = 0
    lock = threading.Lock()
    entered = threading.Event()
    release = threading.Event()

    class Slow(Writer):
        def complete(self, system, user):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
                if active == 2:
                    entered.set()
            release.wait(3)
            try:
                return super().complete(system, user)
            finally:
                with lock:
                    active -= 1

    writer = Slow()
    app = make(tmp_path, writer, MAX_PROVIDER_CALLS=2)
    body = {'problem': 'meeting', 'agent': 'escalator'}
    def post(ip):
        return app.test_client().post('/api/escalate', json=body, environ_base={'REMOTE_ADDR': ip})
    with ThreadPoolExecutor(max_workers=3) as pool:
        a = pool.submit(post, '198.51.100.1')
        b = pool.submit(post, '198.51.100.2')
        assert entered.wait(3)
        assert post('198.51.100.1').status_code == 429
        assert post('198.51.100.3').status_code == 429
        release.set()
        assert a.result().status_code == b.result().status_code == 200
    assert peak == 2 and writer.calls == 2


def test_retry_is_bounded_to_one_recovery(tmp_path):
    class RefuseThenTruncate:
        name = 'fake'
        calls = 0
        def complete_with_meta(self, system, user):
            self.calls += 1
            return ('', 'refusal') if self.calls == 1 else ('', 'length')
    writer = RefuseThenTruncate()
    response = scene(make(tmp_path, writer).test_client(), 1)
    assert response.status_code == 503
    assert writer.calls == 2


def test_provider_slot_released_after_error(tmp_path):
    gate = ProviderAdmission(1)
    ledger = SecurityState(tmp_path / 'slots.sqlite3', 3)
    def broken():
        raise RuntimeError('synthetic provider failure')
    with pytest.raises(RuntimeError):
        gate.call('198.51.100.1', ledger, broken)
    assert gate.call('198.51.100.1', ledger, lambda: 'recovered') == 'recovered'
    assert ledger.remaining() == 1  # both attempts were reserved before invocation


def test_scene_one_capacity_rejection_can_retry_same_request_id(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class Slow(Writer):
        def complete(self, system, user):
            if not entered.is_set():
                entered.set()
                assert release.wait(3)
            return super().complete(system, user)

    writer = Slow()
    app = make(tmp_path, writer, MAX_PROVIDER_CALLS=1)
    body = {'scene': 1, 'question': 'Can we fix backups?', 'manager': 'escalator',
            'request_id': 'synthetic-request-0003'}
    with ThreadPoolExecutor(max_workers=2) as pool:
        busy = pool.submit(lambda: app.test_client().post('/api/escalate',
            json={'problem': 'meeting', 'agent': 'escalator'}, environ_base={'REMOTE_ADDR': '198.51.100.1'}))
        assert entered.wait(3)
        rejected = app.test_client().post('/api/film/scene', json=body,
                                          environ_base={'REMOTE_ADDR': '198.51.100.2'})
        assert rejected.status_code == 429
        release.set()
        assert busy.result().status_code == 200
    retry = app.test_client().post('/api/film/scene', json=body,
                                   environ_base={'REMOTE_ADDR': '198.51.100.2'})
    assert retry.status_code == 200 and writer.calls == 2


def test_expired_cleanup_without_publication(tmp_path):
    store = FilmStore(tmp_path / 'films.sqlite3', ttl_days=1)
    fid = store.save('synthetic question', {'manager': 'escalator'}, [], now=time.time() - 3 * 86400)
    store.report(fid, 'other', 'synthetic detail')
    state = SecurityState(tmp_path / 'films.sqlite3', 100)
    gid, _, _ = state.start('q', {'manager': 'escalator'})
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        db.execute('UPDATE generations SET expires = ? WHERE id = ?', (time.time() - 1, gid))
    state.maybe_cleanup(store)
    with sqlite3.connect(tmp_path / 'films.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM films WHERE id = ?', (fid,)).fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM report_details WHERE film_id = ?', (fid,)).fetchone()[0] == 0
        assert db.execute('SELECT question FROM generations WHERE id = ?', (gid,)).fetchone()[0] == 'q'


def test_legacy_published_film_schema_remains_readable(tmp_path):
    path = tmp_path / 'films.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE films (id TEXT PRIMARY KEY, created REAL NOT NULL, question TEXT NOT NULL, '
                   'cast_json TEXT NOT NULL, scenes_json TEXT NOT NULL, reports INTEGER NOT NULL DEFAULT 0)')
        cast = {'domain': 'it', 'manager': 'escalator', 'meeting': ['kpi-alchemist'],
                'technicians': ['l1-oracle', 'contractor']}
        scenes = [{'lines': [{'speaker': 'escalator', 'text': 'A meeting.'}], 'set': 'office'}]
        db.execute('INSERT INTO films VALUES (?, ?, ?, ?, ?, 0)',
                   ('legacy01', time.time(), 'A legacy question', json.dumps(cast), json.dumps(scenes)))
    app = make(tmp_path)
    response = app.test_client().get('/api/films/legacy01')
    assert response.status_code == 200 and response.get_json()['question'] == 'A legacy question'
