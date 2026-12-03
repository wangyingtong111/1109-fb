import asyncio
from collections import Counter
import logging
import threading
import time

import pytest

import falcon
from falcon import testing
from falcon.asgi import App


@pytest.mark.slow
def test_multiple():
    class SomeResource:
        def __init__(self):
            self.counter = Counter()

        async def on_get(self, req, resp):
            async def background_job_async():
                self.counter['background:on_get:async'] += 1

            def background_job_sync():
                self.counter['background:on_get:sync'] += 20

            with pytest.raises(TypeError):
                resp.schedule(background_job_sync)

            resp.schedule_sync(background_job_sync)
            resp.schedule(background_job_async)
            resp.schedule_sync(background_job_sync)
            resp.schedule(background_job_async)

        async def on_post(self, req, resp):
            async def background_job_async():
                self.counter['background:on_get:async'] += 1000

            def background_job_sync():
                self.counter['background:on_get:sync'] += 2000

            resp.schedule(background_job_async)
            resp.schedule(background_job_async)
            resp.schedule_sync(background_job_sync)
            resp.schedule_sync(background_job_sync)

        async def on_put(self, req, resp):
            async def background_job_async():
                self.counter['background:on_get:async'] += 1000

            c = background_job_async()

            try:
                resp.schedule(c)
            finally:
                await c

    resource = SomeResource()

    app = App()
    app.add_route('/', resource)

    client = testing.TestClient(app)

    client.simulate_get()
    client.simulate_post()

    time.sleep(0.5)

    assert resource.counter['background:on_get:async'] == 2002
    assert resource.counter['background:on_get:sync'] == 4040

    result = client.simulate_put()
    assert result.status_code == 500

    # NOTE(kgriffs): Remove default handlers so that we can check the raised
    #   exception is what we expected.
    app._error_handlers.clear()
    with pytest.raises(TypeError) as exinfo:
        client.simulate_put()

    assert 'coroutine' in str(exinfo.value)


class SimpleCallback:
    def __init__(self):
        self.called = 0
        self.event = asyncio.Event()

    async def _call_me(self):
        self.called += 1
        self.event.set()

    async def on_get(self, req, resp):
        resp.content_type = 'text/plain'
        resp.data = b'Hello, World!\n'
        resp.schedule(self._call_me)

    on_head = on_get

    async def on_get_sse(self, req, resp):
        async def nop_emitter():
            yield None

        resp.sse = nop_emitter()
        resp.schedule(self._call_me)

    async def on_get_stream(self, req, resp):
        async def stream():
            yield b'One\n'
            yield b'Two\n'
            yield b'Three\n'

        resp.content_type = 'text/plain'
        resp.stream = stream()
        resp.schedule(self._call_me)


@pytest.fixture()
def simple_resource():
    return SimpleCallback()


@pytest.fixture()
def callback_app(simple_resource):
    app = App()
    app.add_route('/', simple_resource)
    app.add_route('/sse', simple_resource, suffix='sse')
    app.add_route('/stream', simple_resource, suffix='stream')

    return app


@pytest.mark.parametrize(
    'method,uri,expected',
    [
        ('GET', '/', 'Hello, World!\n'),
        ('HEAD', '/', ''),
        ('GET', '/sse', ': ping\n\n'),
        ('GET', '/stream', 'One\nTwo\nThree\n'),
    ],
)
async def test_callback(callback_app, simple_resource, method, uri, expected):
    async with testing.ASGIConductor(callback_app) as conductor:
        resp = await conductor.simulate_request(method, uri)
        assert resp.status_code == 200
        assert resp.text == expected

        await asyncio.wait_for(simple_resource.event.wait(), 3.0)

        assert simple_resource.called == 1


class OnSentCallback:
    def __init__(self):
        self.counter = Counter()
        self.records = []
        self.async_event = asyncio.Event()
        self.sync_event = threading.Event()

    def _async_callback(self, resp):
        async def callback():
            self.counter['on_sent:async'] += 1
            self.records.append(('on_sent', 'async', resp.status))
            self.async_event.set()

        return callback

    def _sync_callback(self, resp):
        def callback():
            self.counter['on_sent:sync'] += 1
            self.records.append(('on_sent', 'sync', resp.status))
            self.sync_event.set()

        return callback

    async def on_get(self, req, resp):
        resp.content_type = 'text/plain'
        resp.data = b'Report ready\n'
        resp.schedule(self._async_callback(resp), on_sent=True)
        resp.schedule_sync(self._sync_callback(resp), on_sent=True)

    on_head = on_get

    async def on_get_sse(self, req, resp):
        async def nop_emitter():
            yield None

        resp.sse = nop_emitter()
        resp.schedule(self._async_callback(resp), on_sent=True)
        resp.schedule_sync(self._sync_callback(resp), on_sent=True)

    async def on_get_stream(self, req, resp):
        async def stream():
            yield b'One\n'
            yield b'Two\n'

        resp.content_type = 'text/plain'
        resp.stream = stream()
        resp.schedule(self._async_callback(resp), on_sent=True)
        resp.schedule_sync(self._sync_callback(resp), on_sent=True)

    async def on_post(self, req, resp):
        resp.schedule(self._async_callback(resp), on_sent=True)
        resp.schedule_sync(self._sync_callback(resp), on_sent=True)
        raise falcon.HTTPConflict(title='Missing Material')

    async def on_put(self, req, resp):
        async def failing_async():
            raise RuntimeError('async deferred step needs review')

        def failing_sync():
            raise RuntimeError('sync deferred step needs review')

        resp.content_type = 'text/plain'
        resp.data = b'Report ready\n'
        resp.schedule(failing_async, on_sent=True)
        resp.schedule(self._async_callback(resp), on_sent=True)
        resp.schedule_sync(failing_sync, on_sent=True)
        resp.schedule_sync(self._sync_callback(resp), on_sent=True)


@pytest.fixture()
def on_sent_resource():
    return OnSentCallback()


@pytest.fixture()
def on_sent_app(on_sent_resource):
    app = App()
    app.add_route('/', on_sent_resource)
    app.add_route('/sse', on_sent_resource, suffix='sse')
    app.add_route('/stream', on_sent_resource, suffix='stream')

    return app


async def _wait_for_on_sent(resource):
    await asyncio.wait_for(resource.async_event.wait(), 3.0)
    sync_done = await asyncio.wait_for(
        asyncio.to_thread(resource.sync_event.wait, 3.0), 4.0
    )
    assert sync_done


@pytest.mark.parametrize(
    'method,uri,expected',
    [
        ('GET', '/', 'Report ready\n'),
        ('HEAD', '/', ''),
        ('GET', '/sse', ': ping\n\n'),
        ('GET', '/stream', 'One\nTwo\n'),
    ],
)
async def test_on_sent_callback(on_sent_app, on_sent_resource, method, uri, expected):
    async with testing.ASGIConductor(on_sent_app) as conductor:
        resp = await conductor.simulate_request(method, uri)
        assert resp.status_code == 200
        assert resp.text == expected

        await _wait_for_on_sent(on_sent_resource)

        assert on_sent_resource.counter['on_sent:async'] == 1
        assert on_sent_resource.counter['on_sent:sync'] == 1
        assert ('on_sent', 'async', '200 OK') in on_sent_resource.records
        assert ('on_sent', 'sync', '200 OK') in on_sent_resource.records


async def test_on_sent_callback_cancelled_on_error(on_sent_app, on_sent_resource):
    async with testing.ASGIConductor(on_sent_app) as conductor:
        resp = await conductor.simulate_post('/')
        assert resp.status_code == 409

        # NOTE: Give any erroneously scheduled callback a chance to run.
        await asyncio.sleep(0.1)

        assert on_sent_resource.counter['on_sent:async'] == 0
        assert on_sent_resource.counter['on_sent:sync'] == 0
        assert on_sent_resource.records == []


async def test_on_sent_callback_error_is_logged(on_sent_app, on_sent_resource, caplog):
    with caplog.at_level(logging.ERROR, logger='falcon'):
        async with testing.ASGIConductor(on_sent_app) as conductor:
            resp = await conductor.simulate_put('/')
            assert resp.status_code == 200
            assert resp.text == 'Report ready\n'

            await _wait_for_on_sent(on_sent_resource)

            for _ in range(100):
                errors = [
                    record
                    for record in caplog.records
                    if 'scheduled response callback' in record.getMessage()
                ]
                if len(errors) == 2:
                    break

                await asyncio.sleep(0.01)

    assert len(errors) == 2
    logged = ' '.join(
        str(record.exc_info[1]) for record in errors if record.exc_info
    )
    assert 'async deferred step needs review' in logged
    assert 'sync deferred step needs review' in logged

    assert on_sent_resource.counter['on_sent:async'] == 1
    assert on_sent_resource.counter['on_sent:sync'] == 1


async def test_on_sent_callback_runs_after_response_is_sent():
    collected = testing.ASGIResponseEventCollector()
    observed = []

    class Resource:
        async def on_get(self, req, resp):
            async def callback():
                observed.append(len(collected.events))

            resp.data = b'Report ready\n'
            resp.schedule(callback, on_sent=True)

    app = App()
    app.add_route('/', Resource())

    scope = testing.create_scope()
    emitter = testing.ASGIRequestEventEmitter()

    await app(scope, emitter, collected)

    # NOTE: Allow the scheduled callback task to run.
    await asyncio.sleep(0.1)

    assert [event['type'] for event in collected.events] == [
        'http.response.start',
        'http.response.body',
    ]
    assert observed == [2]
