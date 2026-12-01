from urllib.parse import quote

import pytest

import falcon
from falcon import testing

FILTER_7 = quote('{"x": 7}', safe='')
FILTER_9 = quote('{"x": 9}', safe='')


def make_req(util, asgi, query_string='', wrapper='filter'):
    options = falcon.RequestOptions()
    options.query_media_param = wrapper
    return util.create_req(asgi, options=options, query_string=query_string)


class ShowResource:
    """Detail-list endpoint reading conditions in mixed mode."""

    def __init__(self):
        self.conditions = None
        self.captured_params = None
        self.form = None
        self.item_id = None

    def on_get(self, req, resp, item_id=None):
        self.captured_params = dict(req.params)
        self.conditions = req.get_query_conditions()
        self.form = req.query_string_form
        self.item_id = item_id
        resp.media = {
            'conditions': dict(self.conditions),
            'sources': {
                name: list(sources)
                for name, sources in self.conditions.sources.items()
            },
            'form': self.form,
            'item_id': item_id,
        }


class WholeStringResource:
    """Legacy endpoint deserializing the entire query string as media."""

    def on_get(self, req, resp):
        resp.media = {
            'media': req.get_query_string_as_media(),
            'form': req.query_string_form,
        }


@pytest.fixture()
def mixed_client(asgi, util):
    app = util.create_app(asgi)
    app.req_options.query_media_param = 'filter'
    resource = ShowResource()
    app.add_route('/show', resource)
    app.add_route('/show/{item_id}', resource)
    return testing.TestClient(app), resource


class TestShowEndpoint:
    def test_ambiguous_filter_reports_both_positions(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get(
            '/show', query_string=f'filter={FILTER_7}&filter={FILTER_9}'
        )

        assert resp.status == falcon.HTTP_400
        assert resp.json['title'] == 'Ambiguous query parameter'
        assert "'filter'" in resp.json['description']
        assert 'positions 1, 2' in resp.json['description']
        # No business result may be produced from just one of the values.
        assert resource.conditions is None

    def test_single_filter_is_readable(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get('/show', query_string=f'filter={FILTER_7}')

        assert resp.status == falcon.HTTP_200
        assert resp.json['conditions'] == {'x': 7}
        assert resp.json['sources'] == {'x': ['media']}
        assert resp.json['form'] == 'mixed'
        assert resource.conditions['x'] == 7

    def test_path_param_still_bound_by_router(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get('/show/42', query_string=f'filter={FILTER_7}')

        assert resp.status == falcon.HTTP_200
        assert resp.json['item_id'] == '42'
        assert resource.item_id == '42'

    def test_plain_params_remain_available(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get(
            '/show', query_string=f'filter={FILTER_7}&y=2'
        )

        assert resp.status == falcon.HTTP_200
        assert resource.captured_params['filter'] == '{"x": 7}'
        assert resource.captured_params['y'] == '2'

    def test_malformed_filter_reports_param_position(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get('/show', query_string='filter=%7Bbad&x=1')

        assert resp.status == falcon.HTTP_400
        assert "'filter'" in resp.json['description']
        assert resource.conditions is None

    def test_empty_query_is_not_a_parse_error(self, mixed_client):
        client, resource = mixed_client

        resp = client.simulate_get('/show')

        assert resp.status == falcon.HTTP_200
        assert resp.json['conditions'] == {}
        # The app explicitly selected the mixed contract for this request.
        assert resp.json['form'] == 'mixed'


class TestWholeQueryStringMedia:
    def test_legacy_partner_whole_json_query_string(self, asgi, util):
        app = util.create_app(asgi)
        app.add_route('/legacy', WholeStringResource())
        client = testing.TestClient(app)

        resp = client.simulate_get(
            '/legacy', query_string=quote('{"x": 7}', safe='')
        )

        assert resp.status == falcon.HTTP_200
        assert resp.json == {'media': {'x': 7}, 'form': 'media'}


class TestQueryParamAsMedia:
    def test_missing_param(self, asgi, util):
        req = make_req(util, asgi, 'x=1')

        assert req.get_query_param_as_media('filter') is None
        assert req.get_query_param_as_media(
            'filter', default_when_empty={'a': 1}
        ) == {'a': 1}

    def test_blank_value(self, asgi, util):
        req = make_req(util, asgi, 'filter=')

        with pytest.raises(falcon.MediaNotFoundError):
            req.get_query_param_as_media('filter')
        # The cached empty-value error still honors a default.
        assert req.get_query_param_as_media('filter', default_when_empty={}) == {}

    def test_blank_value_with_default(self, asgi, util):
        req = make_req(util, asgi, 'filter=')

        assert req.get_query_param_as_media('filter', default_when_empty={}) == {}

    def test_malformed_value_names_param(self, asgi, util):
        req = make_req(util, asgi, 'filter=%7Bbad')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_param_as_media('filter')

        assert exc_info.value.title == 'Invalid query parameter'
        assert "'filter'" in exc_info.value.description

    def test_unknown_media_type(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}')

        with pytest.raises(ValueError, match='No media handler is configured'):
            req.get_query_param_as_media('filter', 'application/x-nope')

    def test_result_is_cached(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}')

        first = req.get_query_param_as_media('filter')
        req.query_string = f'filter={FILTER_9}'
        assert req.get_query_param_as_media('filter') is first
        assert first == {'x': 7}

    def test_error_is_cached(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&filter={FILTER_9}')

        with pytest.raises(falcon.HTTPBadRequest) as first:
            req.get_query_param_as_media('filter')
        # The caller fixes the outer ambiguity.
        req.query_string = f'filter={FILTER_7}'
        with pytest.raises(falcon.HTTPBadRequest) as second:
            req.get_query_param_as_media('filter')

        assert second.value is first.value

    def test_non_wrapper_param_does_not_select_mixed_form(self, asgi, util):
        req = make_req(util, asgi, 'other=%7B%22a%22%3A%201%7D')

        assert req.get_query_param_as_media('other') == {'a': 1}
        assert req.query_string_form == 'params'


class TestQueryConditions:
    def test_requires_query_media_param_option(self, asgi, util):
        req = util.create_req(asgi, query_string='x=1')

        with pytest.raises(ValueError, match='query_media_param'):
            req.get_query_conditions()

    def test_missing_wrapper_param(self, asgi, util):
        req = make_req(util, asgi, 'x=1')

        conditions = req.get_query_conditions()

        assert conditions == {'x': 1}
        assert conditions.sources == {'x': ('params',)}

    def test_blank_wrapper_param(self, asgi, util):
        req = make_req(util, asgi, 'filter=&x=1')

        conditions = req.get_query_conditions()

        assert conditions == {'x': 1}
        assert conditions.sources == {'x': ('params',)}

    def test_non_object_structure(self, asgi, util):
        req = make_req(util, asgi, 'filter=' + quote('[1, 2]', safe=''))

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert 'must deserialize to an object' in exc_info.value.description

    def test_equal_values_merge_into_one_condition(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&x=7&y=2')

        conditions = req.get_query_conditions()

        assert conditions == {'x': 7, 'y': 2}
        assert conditions.sources == {'x': ('media', 'params'), 'y': ('params',)}
        assert conditions.form == 'mixed'

    @pytest.mark.parametrize(
        'media_value, plain_value',
        [
            ('true', 'true'),
            ('"abc"', 'abc'),
            ('7.5', '7.5'),
        ],
    )
    def test_equal_normalized_scalars_merge(
        self, asgi, util, media_value, plain_value
    ):
        structure = quote('{"x": %s}' % media_value, safe='')
        req = make_req(util, asgi, f'filter={structure}&x={plain_value}')

        conditions = req.get_query_conditions()

        assert conditions.sources['x'] == ('media', 'params')

    def test_conflicting_values_are_not_dropped(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&x=9')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'
        description = exc_info.value.description
        assert "'x'" in description
        assert '7' in description
        assert '9' in description

    def test_bool_does_not_equal_number(self, asgi, util):
        structure = quote('{"x": true}', safe='')
        req = make_req(util, asgi, f'filter={structure}&x=1')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'

    def test_string_does_not_equal_number(self, asgi, util):
        structure = quote('{"x": "7"}', safe='')
        req = make_req(util, asgi, f'filter={structure}&x=7')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'

    def test_array_is_not_backfilled_from_params(self, asgi, util):
        structure = quote('{"tags": [1, 2]}', safe='')
        req = make_req(util, asgi, f'filter={structure}&tags=3')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'
        assert 'never implicitly backfilled' in exc_info.value.description

    def test_explicit_null_is_not_backfilled_from_params(self, asgi, util):
        structure = quote('{"flag": null}', safe='')
        req = make_req(util, asgi, f'filter={structure}&flag=1')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'

    def test_repeated_plain_param_conflicts_with_scalar(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&x=7&x=8')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        assert exc_info.value.title == 'Conflicting query conditions'

    def test_repeated_plain_param_normalizes_to_list(self, asgi, util):
        req = make_req(util, asgi, 'x=1&x=2')

        conditions = req.get_query_conditions()

        assert conditions == {'x': [1, 2]}
        assert conditions.sources == {'x': ('params',)}

    def test_broken_source_reports_independent_conditions(self, asgi, util):
        req = make_req(util, asgi, 'filter=%7Bbad&x=1&y=2')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        description = exc_info.value.description
        assert "'filter'" in description
        assert 'x, y' in description
        assert 'could not be established' in description

    def test_broken_source_without_plain_params(self, asgi, util):
        req = make_req(util, asgi, 'filter=%7Bbad')

        with pytest.raises(falcon.HTTPBadRequest) as exc_info:
            req.get_query_conditions()

        description = exc_info.value.description
        assert 'No independent conditions' in description
        assert 'could not be established' in description

    def test_resolved_conditions_are_cached(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&y=2')

        conditions = req.get_query_conditions()
        # The caller mutates the request afterwards.
        req.query_string = f'filter={FILTER_9}'
        req._params = {'filter': '{"x": 9}'}

        assert req.get_query_conditions() is conditions
        assert conditions['x'] == 7

    def test_resolution_error_is_cached(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&filter={FILTER_9}')

        with pytest.raises(falcon.HTTPBadRequest) as first:
            req.get_query_conditions()
        # The caller fixes the outer ambiguity.
        req.query_string = f'filter={FILTER_7}'
        req._params = {'filter': '{"x": 7}'}
        with pytest.raises(falcon.HTTPBadRequest) as second:
            req.get_query_conditions()

        assert second.value is first.value


class TestQueryConditionsMapping:
    def test_mapping_protocol(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&y=2')

        conditions = req.get_query_conditions()

        assert isinstance(conditions, falcon.QueryConditions)
        assert len(conditions) == 2
        assert set(conditions) == {'x', 'y'}
        assert 'x' in conditions
        assert conditions.get('missing') is None
        assert dict(conditions.items()) == {'x': 7, 'y': 2}
        assert 'QueryConditions' in repr(conditions)


class TestQueryStringForm:
    def test_empty(self, asgi, util):
        req = make_req(util, asgi, '')

        assert req.query_string_form == 'empty'
        # The classification is cached.
        assert req.query_string_form == 'empty'

    def test_params(self, asgi, util):
        req = make_req(util, asgi, 'x=1')

        assert req.query_string_form == 'params'

    def test_mixed_classified_lazily(self, asgi, util):
        req = make_req(util, asgi, f'filter={FILTER_7}&x=1')

        assert req.query_string_form == 'mixed'

    def test_media_pinned_by_accessor(self, asgi, util):
        req = util.create_req(asgi, query_string=quote('{"x": 7}', safe=''))

        assert req.query_string_form == 'params'
        assert req.get_query_string_as_media() == {'x': 7}
        assert req.query_string_form == 'media'

    def test_mixed_pinned_by_conditions_accessor(self, asgi, util):
        req = make_req(util, asgi, 'x=1')

        assert req.query_string_form == 'params'
        req.get_query_conditions()
        assert req.query_string_form == 'mixed'
