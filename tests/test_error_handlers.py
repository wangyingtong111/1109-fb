import builtins
import io
import sys

import pytest

import falcon
from falcon import constants
from falcon import testing
import falcon.asgi
from falcon.util.deprecation import DeprecatedWarning

ExceptionGroup = getattr(builtins, 'ExceptionGroup', None)


def capture_error(req, resp, ex, params):
    resp.status = falcon.HTTP_723
    resp.text = f'error: {str(ex)}'


async def capture_error_async(*args):
    capture_error(*args)


def handle_error_first(req, resp, ex, params):
    resp.status = falcon.HTTP_200
    resp.text = 'first error handler'


class CustomBaseException(Exception):
    pass


class CustomException(CustomBaseException):
    @staticmethod
    def handle(req, resp, ex, params):
        raise falcon.HTTPError(
            falcon.HTTP_792,
            title='Internet crashed!',
            description='Catastrophic weather event',
            href='http://example.com/api/inconvenient-truth',
            href_text='Drill, baby drill!',
        )


class GroupMissingUnit(ValueError):
    pass


class GroupInvalidAmount(ValueError):
    pass


class GroupDetailedFailure(ValueError):
    pass


class GroupUnregisteredFailure(ValueError):
    pass


class ErroredClassResource:
    def on_get(self, req, resp):
        raise Exception('Plain Exception')

    def on_head(self, req, resp):
        raise CustomBaseException('CustomBaseException')

    def on_delete(self, req, resp):
        raise CustomException('CustomException')


@pytest.fixture
def client(asgi, util):
    app = util.create_app(asgi)
    app.add_route('/', ErroredClassResource())
    return testing.TestClient(app)


class TestErrorHandler:
    def test_caught_error(self, client):
        client.app.add_error_handler(Exception, capture_error)

        result = client.simulate_get()
        assert result.text == 'error: Plain Exception'

        result = client.simulate_head()
        assert result.status_code == 723
        assert not result.content

    @pytest.mark.parametrize(
        'get_headers, resp_content_type, resp_start',
        [
            (None, constants.MEDIA_JSON, '{"'),
            ({'accept': constants.MEDIA_JSON}, constants.MEDIA_JSON, '{"'),
            ({'accept': constants.MEDIA_XML}, constants.MEDIA_XML, '<?xml'),
        ],
    )
    def test_uncaught_python_error(
        self, client, get_headers, resp_content_type, resp_start
    ):
        client.app.resp_options.xml_error_serialization = True
        result = client.simulate_get(headers=get_headers)
        assert result.status_code == 500
        assert result.headers['content-type'] == resp_content_type
        assert result.text.startswith(resp_start)

    def test_caught_error_async(self, asgi):
        if not asgi:
            pytest.skip('Test only applies to ASGI')

        app = falcon.asgi.App()
        app.add_route('/', ErroredClassResource())
        app.add_error_handler(Exception, capture_error_async)

        client = testing.TestClient(app)

        result = client.simulate_get()
        assert result.text == 'error: Plain Exception'

        result = client.simulate_head()
        assert result.status_code == 723
        assert not result.content

    def test_uncaught_error(self, client):
        client.app._error_handlers.clear()
        client.app.add_error_handler(CustomException, capture_error)
        with pytest.raises(Exception):
            client.simulate_get()

    def test_uncaught_error_else(self, client):
        client.app._error_handlers.clear()
        with pytest.raises(Exception):
            client.simulate_get()

    def test_converted_error(self, client):
        client.app.add_error_handler(CustomException)

        result = client.simulate_delete()
        assert result.status_code == 792
        assert result.json['title'] == 'Internet crashed!'

    def test_handle_not_defined(self, client):
        with pytest.raises(AttributeError):
            client.app.add_error_handler(CustomBaseException)

    def test_subclass_error(self, client):
        client.app.add_error_handler(CustomBaseException, capture_error)

        result = client.simulate_delete()
        assert result.status_code == 723
        assert result.text == 'error: CustomException'

    def test_error_precedence_duplicate(self, client):
        client.app.add_error_handler(Exception, capture_error)
        client.app.add_error_handler(Exception, handle_error_first)

        result = client.simulate_get()
        assert result.text == 'first error handler'

    def test_error_precedence_subclass(self, client):
        client.app.add_error_handler(Exception, capture_error)
        client.app.add_error_handler(CustomException, handle_error_first)

        result = client.simulate_delete()
        assert result.status_code == 200
        assert result.text == 'first error handler'

        result = client.simulate_get()
        assert result.status_code == 723
        assert result.text == 'error: Plain Exception'

    def test_error_precedence_subclass_order_indifference(self, client):
        client.app.add_error_handler(CustomException, handle_error_first)
        client.app.add_error_handler(Exception, capture_error)

        result = client.simulate_delete()
        assert result.status_code == 200
        assert result.text == 'first error handler'

    @pytest.mark.parametrize(
        'exceptions',
        [
            (Exception, CustomException),
            [Exception, CustomException],
        ],
    )
    def test_handler_multiple_exception_iterable(self, client, exceptions):
        client.app.add_error_handler(exceptions, capture_error)

        result = client.simulate_get()
        assert result.status_code == 723

        result = client.simulate_delete()
        assert result.status_code == 723

    def test_handler_single_exception_iterable(self, client):
        def exception_list_generator():
            yield CustomException

        client.app.add_error_handler(exception_list_generator(), capture_error)

        result = client.simulate_delete()
        assert result.status_code == 723

    @pytest.mark.parametrize(
        'exceptions',
        [
            NotImplemented,
            'Hello, world!',
            frozenset([ZeroDivisionError, int, NotImplementedError]),
            [float, float],
        ],
    )
    def test_invalid_add_exception_handler_input(self, client, exceptions):
        with pytest.raises(TypeError):
            client.app.add_error_handler(exceptions, capture_error)

    def test_handler_signature_shim(self, util):
        def check_args(ex, req, resp):
            assert isinstance(ex, BaseException)
            assert isinstance(req, falcon.Request)
            assert isinstance(resp, falcon.Response)

        def legacy_handler1(ex, req, resp, params):
            check_args(ex, req, resp)

        def legacy_handler2(error_obj, request, response, params):
            check_args(error_obj, request, response)

        def legacy_handler3(err, rq, rs, prms):
            check_args(err, rq, rs)

        app = util.create_app(asgi=False)
        app.add_route('/', ErroredClassResource())
        client = testing.TestClient(app)

        with pytest.warns(DeprecatedWarning, match='deprecated signature'):
            client.app.add_error_handler(Exception, legacy_handler1)
        with pytest.warns(DeprecatedWarning, match='deprecated signature'):
            client.app.add_error_handler(CustomBaseException, legacy_handler2)
        with pytest.warns(DeprecatedWarning, match='deprecated signature'):
            client.app.add_error_handler(CustomException, legacy_handler3)

        client.simulate_delete()
        client.simulate_get()
        client.simulate_head()

    def test_handler_must_be_coroutine_for_asgi(self, util):
        app = util.create_app(True)

        with util.disable_asgi_non_coroutine_wrapping():
            with pytest.raises(ValueError):
                app.add_error_handler(Exception, capture_error)

    def test_catch_http_no_route_error(self, asgi, util):
        class Resource:
            def on_get(self, req, resp):
                raise falcon.HTTPNotFound()

        def capture_error(req, resp, ex, params):
            resp.set_header('X-name', ex.__class__.__name__)
            raise ex

        app = util.create_app(asgi)
        app.add_route('/', Resource())
        app.add_error_handler(falcon.HTTPError, capture_error)

        client = testing.TestClient(app)

        result = client.simulate_get('/')
        assert result.status_code == 404
        assert result.headers['X-name'] == 'HTTPNotFound'

        result = client.simulate_get('/404')
        assert result.status_code == 404
        assert result.headers['X-name'] == 'HTTPRouteNotFound'

    def test_faulty_serializer(self, asgi, util):
        def faulty_serializer(req, resp, ex):
            resp.content_type = falcon.MEDIA_TEXT
            resp.text = f'status={ex.status_code} bitrate={0 / 0}\n'

        app = util.create_app(asgi)
        app.set_error_serializer(faulty_serializer)

        wsgierrors = io.StringIO()
        with pytest.raises(ZeroDivisionError):
            falcon.testing.simulate_get(app, '/404', wsgierrors=wsgierrors)

        # NOTE(vytas): The error is left for the app server to handle (and log);
        #   wsgierrors is unused with ASGI, but passing it is harmless.
        assert wsgierrors.getvalue() == ''


class NoBodyResource:
    def on_get(self, req, res):
        res.data = b'foo'
        raise falcon.HTTPError(falcon.HTTP_IM_A_TEAPOT)

    def on_post(self, req, res):
        res.media = {'a': 1}
        raise falcon.HTTPError(falcon.HTTP_740)

    def on_put(self, req, res):
        res.text = 'foo'
        raise falcon.HTTPError(falcon.HTTP_701)


class TestNoBodyWithStatus:
    @pytest.fixture()
    def body_client(self, asgi, util):
        app = util.create_app(asgi=asgi)
        app.add_route('/error', NoBodyResource())

        def no_reps(req, resp, exception):
            pass

        app.set_error_serializer(no_reps)
        return testing.TestClient(app)

    def test_data_is_set(self, body_client):
        res = body_client.simulate_get('/error')
        assert res.status == falcon.HTTP_IM_A_TEAPOT
        assert res.status_code == 418
        assert res.content == b''

    def test_media_is_set(self, body_client):
        res = body_client.simulate_post('/error')
        assert res.status == falcon.HTTP_740
        assert res.content == b''

    def test_body_is_set(self, body_client):
        res = body_client.simulate_put('/error')
        assert res.status == falcon.HTTP_701
        assert res.content == b''


class CustomErrorResource:
    def on_get(self, req, res):
        res.data = b'foo'
        raise ZeroDivisionError()

    def on_post(self, req, res):
        res.media = {'a': 1}
        raise ZeroDivisionError()

    def on_put(self, req, res):
        res.text = 'foo'
        raise ZeroDivisionError()


class TestCustomError:
    @pytest.fixture()
    def body_client(self, asgi, util):
        app = util.create_app(asgi=asgi)
        app.add_route('/error', CustomErrorResource())

        if asgi:

            async def handle_zero_division(req, resp, ex, params):
                assert await resp.render_body() is None
                resp.status = falcon.HTTP_719

        else:

            def handle_zero_division(req, resp, ex, params):  # type: ignore[misc]
                assert resp.render_body() is None
                resp.status = falcon.HTTP_719

        app.add_error_handler(ZeroDivisionError, handle_zero_division)
        return testing.TestClient(app)

    def test_data_is_set(self, body_client):
        res = body_client.simulate_get('/error')
        assert res.status == falcon.HTTP_719
        assert res.content == b''

    def test_media_is_set(self, body_client):
        res = body_client.simulate_post('/error')
        assert res.status == falcon.HTTP_719
        assert res.content == b''

    def test_body_is_set(self, body_client):
        res = body_client.simulate_put('/error')
        assert res.status == falcon.HTTP_719
        assert res.content == b''


@pytest.mark.skipif(
    sys.version_info < (3, 11), reason='ExceptionGroup requires Python 3.11+'
)
class TestExceptionGroupReceipt:
    def _make_resource(self, asgi, failures):
        if asgi:

            class Row:
                def __init__(self):
                    self.calls = 0

                async def on_get(self, req, resp):
                    self.calls += 1
                    raise failures

        else:

            class Row:  # type: ignore[no-redef]
                def __init__(self):
                    self.calls = 0

                def on_get(self, req, resp):
                    self.calls += 1
                    raise failures

        return Row()

    def test_mixed_group_aggregates_existing_handlers(self, asgi, util):
        app = util.create_app(asgi)
        handled = []

        def handle_missing_unit(req, resp, ex, params):
            handled.append(ex)
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        def handle_invalid_amount(req, resp, ex, params):
            handled.append(ex)
            resp.status = falcon.HTTP_409
            resp.media = ['amount']

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        app.add_error_handler(GroupInvalidAmount, handle_invalid_amount)

        resource = self._make_resource(
            asgi, ExceptionGroup('rows', [GroupMissingUnit(), GroupInvalidAmount()])
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 422
        assert result.json == ['unit', 'amount']
        assert resource.calls == 1
        assert [type(ex) for ex in handled] == [
            GroupMissingUnit,
            GroupInvalidAmount,
        ]

    def test_status_is_independent_of_branch_order(self, asgi, util):
        app = util.create_app(asgi)

        def handle_missing_unit(req, resp, ex, params):
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        def handle_invalid_amount(req, resp, ex, params):
            resp.status = falcon.HTTP_409
            resp.media = ['amount']

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        app.add_error_handler(GroupInvalidAmount, handle_invalid_amount)

        resource = self._make_resource(
            asgi, ExceptionGroup('rows', [GroupInvalidAmount(), GroupMissingUnit()])
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 422
        assert result.json == ['amount', 'unit']

    def test_nested_groups_preserve_positions_and_use_app_deduplication(
        self, asgi, util
    ):
        app = util.create_app(asgi)
        handled = []
        seen = set()

        def handle_missing_unit(req, resp, ex, params):
            handled.append(ex)
            if id(ex) in seen:
                return
            seen.add(id(ex))
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        def handle_detail(req, resp, ex, params):
            handled.append(ex)
            resp.status = falcon.HTTP_400
            resp.media = ['detail']

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        app.add_error_handler(GroupDetailedFailure, handle_detail)

        repeated = GroupMissingUnit()
        failures = ExceptionGroup(
            'report',
            [
                ExceptionGroup(
                    'left',
                    [repeated, ExceptionGroup('deep', [GroupDetailedFailure()])],
                ),
                repeated,
            ],
        )
        resource = self._make_resource(asgi, failures)
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 422
        assert result.json == ['unit', 'detail']
        assert handled[0] is repeated
        assert handled[-1] is repeated

    def test_unregistered_branch_uses_generic_item(self, asgi, util):
        app = util.create_app(asgi)

        def handle_missing_unit(req, resp, ex, params):
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        resource = self._make_resource(
            asgi,
            ExceptionGroup(
                'rows', [GroupMissingUnit(), GroupUnregisteredFailure()]
            ),
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 500
        assert result.json == ['unit', {'title': '500 Internal Server Error'}]

    def test_group_without_leaf_handlers_uses_normal_behavior(self, asgi, util):
        app = util.create_app(asgi)
        resource = self._make_resource(
            asgi,
            ExceptionGroup(
                'rows',
                [GroupUnregisteredFailure(), GroupUnregisteredFailure()],
            ),
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 500
        assert result.json == {'title': '500 Internal Server Error'}

    def test_dedicated_group_handler_takes_precedence(self, asgi, util):
        app = util.create_app(asgi)
        handled = []

        def handle_missing_unit(req, resp, ex, params):
            handled.append(ex)
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        def handle_group(req, resp, ex, params):
            resp.status = falcon.HTTP_400
            resp.media = {'sub_exceptions': len(ex.exceptions)}

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        app.add_error_handler(ExceptionGroup, handle_group)
        resource = self._make_resource(
            asgi, ExceptionGroup('rows', [GroupMissingUnit()])
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 400
        assert result.json == {'sub_exceptions': 1}
        assert handled == []

    def test_single_exception_uses_original_handler_path(self, asgi, util):
        app = util.create_app(asgi)

        def handle_missing_unit(req, resp, ex, params):
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        resource = self._make_resource(asgi, GroupMissingUnit())
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 422
        assert result.json == ['unit']

    def test_application_generic_handler_explains_unregistered_branch(
        self, asgi, util
    ):
        app = util.create_app(asgi)

        def handle_missing_unit(req, resp, ex, params):
            resp.status = falcon.HTTP_422
            resp.media = ['unit']

        def handle_generic(req, resp, ex, params):
            resp.status = falcon.HTTP_418
            resp.media = {'failure_type': type(ex).__name__}

        app.add_error_handler(GroupMissingUnit, handle_missing_unit)
        app.add_error_handler(Exception, handle_generic)
        resource = self._make_resource(
            asgi,
            ExceptionGroup(
                'rows', [GroupMissingUnit(), GroupUnregisteredFailure()]
            ),
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 422
        assert result.json == [
            'unit',
            {'failure_type': 'GroupUnregisteredFailure'},
        ]

    def test_http_error_leaves_become_receipt_items(self, asgi, util):
        app = util.create_app(asgi)
        resource = self._make_resource(
            asgi,
            ExceptionGroup(
                'http-errors', [falcon.HTTPNotFound(), falcon.HTTPConflict()]
            ),
        )
        app.add_route('/row', resource)
        result = testing.TestClient(app).simulate_get('/row')

        assert result.status_code == 409
        assert result.json == [
            {'title': '404 Not Found'},
            {'title': '409 Conflict'},
        ]
