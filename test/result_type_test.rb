# frozen_string_literal: true

require_relative 'test_helper'

$LOAD_PATH.unshift(File.expand_path('../sinatra-contrib/lib', __dir__))
require 'sinatra/namespace'

class ResultTypeTest < Minitest::Test
  def test_legacy_two_tuple_keeps_positional_status_protocol
    mock_app do
      get('/legacy') { [202, 'saved'] }
    end

    get '/legacy'

    assert_equal 202, status
    assert_equal 'saved', body
    assert_includes response.headers['Content-Type'], 'text/html'
  end

  def test_undeclared_integer_first_array_still_uses_legacy_protocol
    mock_app do
      get('/draft-like-business') { [202, 'draft'] }
    end

    get '/draft-like-business'

    assert_equal 202, status
    assert_equal 'draft', body
  end

  def test_declared_array_is_rendered_as_business_list_with_normal_status
    mock_app do
      result_type :business_list, content_type: :json, preview: [2, 'draft'] do |data|
        JSON.generate(data)
      end

      get('/business', result_type: :business_list, result_preview: [202, 'draft']) do
        headers 'X-Reconcile' => 'confirmed-count'
        [202, 'draft']
      end
    end

    get '/business'

    assert_equal 200, status
    assert_equal 'application/json', response.headers['Content-Type'].split(';').first
    assert_equal [202, 'draft'], JSON.parse(body)
    assert_equal 'confirmed-count', response.headers['X-Reconcile']

    preview = @app.result_type_preview(:business_list)
    assert_equal 200, preview[0]
    assert_equal 'application/json', preview[1]['content-type'].split(';').first
    assert_equal [2, 'draft'], JSON.parse(preview[2])

    route = @app.result_route_catalog.find do |item|
      item[:method] == 'GET' && item[:path] == '/business'
    end
    assert_equal :business_list, route[:result_type]
    assert_equal [202, 'draft'], JSON.parse(route[:preview][2])
  end

  def test_same_application_can_serve_legacy_and_declared_actions
    mock_app do
      result_type :business_list, content_type: :json do |data|
        JSON.generate(data)
      end

      get('/legacy') { [202, 'saved'] }
      get('/business', result_type: :business_list) { [202, 'draft'] }
    end

    get '/legacy'
    assert_equal [202, 'saved'], [status, body]

    get '/business'
    assert_equal 200, status
    assert_equal [202, 'draft'], JSON.parse(body)

    legacy = @app.result_route_catalog.find { |item| item[:path] == '/legacy' && item[:method] == 'GET' }
    business = @app.result_route_catalog.find { |item| item[:path] == '/business' && item[:method] == 'GET' }
    assert_nil legacy[:result_type]
    assert_equal :business_list, business[:result_type]
  end

  def test_helper_result_inherits_route_declaration_and_marker_carries_type
    mock_app do
      result_type :business_list, content_type: :json do |data|
        JSON.generate(data)
      end

      get('/helper', result_type: :business_list) { confirmed_materials }
      get('/marked') do
        business_result([7, 'marked'], type: :business_list,
                                      headers: { 'X-Marker' => 'present' })
      end

      def confirmed_materials
        [3, 'confirmed']
      end
    end

    get '/helper'
    assert_equal 200, status
    assert_equal [3, 'confirmed'], JSON.parse(body)

    get '/marked'
    assert_equal 200, status
    assert_equal [7, 'marked'], JSON.parse(body)
    assert_equal 'present', response.headers['X-Marker']
  end

  def test_unresolvable_declared_type_uses_registered_business_error
    mock_app do
      set :raise_errors, false

      error Sinatra::ResultTypes::UnknownResultType do |error|
        status 422
        content_type :json
        JSON.generate(error: error.type_name)
      end

      get('/missing-type') { business_result([1], type: :does_not_exist) }
    end

    get '/missing-type'

    assert_equal 422, status
    assert_equal 'does_not_exist', JSON.parse(body)['error']
  end

  def test_partial_success_synthesizes_atomically_and_uses_registered_error
    mock_app do
      set :raise_errors, false

      result_type :partial_receipt, status: 207, content_type: :json do
        render { |data| JSON.generate(data) }
        on_error Sinatra::ResultTypes::CompositionError,
                 status: 422, content_type: :json do |error|
          JSON.generate(error: 'composition_failed', section: error.section)
        end
      end

      get('/partial-ok') do
        partial_success(
          :partial_receipt,
          [-> { { count: 1 } }, -> { { value: 'draft' } }],
          headers: { 'X-Partial' => 'yes' }
        )
      end

      get('/partial-failed') do
        partial_success(
          :partial_receipt,
          [-> { { count: 1 } }, -> { raise 'section exploded' }],
          headers: { 'X-Partial' => 'not-committed' }
        )
      end
    end

    get '/partial-ok'
    assert_equal 207, status
    assert_equal [{ 'count' => 1 }, { 'value' => 'draft' }], JSON.parse(body)
    assert_equal 'yes', response.headers['X-Partial']

    get '/partial-failed'
    assert_equal 422, status
    assert_equal({ 'error' => 'composition_failed', 'section' => 1 }, JSON.parse(body))
    assert_nil response.headers['X-Partial']
  end

  def test_after_filter_can_wrap_a_normal_view_in_a_partial_success
    mock_app do
      result_type :partial_receipt, status: 207, content_type: :json do
        render { |sections| JSON.generate(sections) }
        on_error Sinatra::ResultTypes::CompositionError,
                 status: 422, content_type: :json do |error|
          JSON.generate(error: 'composition_failed', section: error.section)
        end
      end

      after do
        partial_success(
          :partial_receipt,
          [-> { JSON.parse(response.body.join) }, -> { { value: 'draft' } }],
          headers: { 'X-Partial' => 'yes' }
        )
      end

      get('/wrapped') { JSON.generate(count: 2) }
    end

    get '/wrapped'
    assert_equal 207, status
    assert_equal [{ 'count' => 2 }, { 'value' => 'draft' }], JSON.parse(body)
    assert_equal 'yes', response.headers['X-Partial']
  end

  def test_namespace_scope_selects_same_category_definition
    app = Class.new(Sinatra::Base)
    app.register(Sinatra::Namespace)

    app.namespace('/alpha') do
      result_type :receipt, content_type: :json do |data|
        JSON.generate(space: 'alpha', items: data)
      end

      get('/receipt', result_type: :receipt) { [202, 'alpha'] }
      get('/array-body') { ['alpha-', 'chunk'] }
    end

    app.namespace('/beta') do
      result_type :receipt, content_type: :json do |data|
        JSON.generate(space: 'beta', items: data)
      end

      get('/receipt', result_type: :receipt) { [202, 'beta'] }
    end

    @app = app

    get '/alpha/receipt'
    assert_equal 200, status
    assert_equal({ 'space' => 'alpha', 'items' => [202, 'alpha'] }, JSON.parse(body))

    get '/beta/receipt'
    assert_equal 200, status
    assert_equal({ 'space' => 'beta', 'items' => [202, 'beta'] }, JSON.parse(body))

    get '/alpha/array-body'
    assert_equal 200, status
    assert_equal 'alpha-chunk', body
  end

  def test_json_response_wrapper_is_explicit_business_response
    mock_app do
      get('/json-wrapper') do
        Sinatra::JsonResponse.new(
          [202, 'draft'], headers: { 'X-Json-Wrapper' => 'yes' }
        )
      end

      get('/json-helper') { json_response({ count: 2 }, status: 201) }
    end

    get '/json-wrapper'
    assert_equal 200, status
    assert_equal 'application/json', response.headers['Content-Type'].split(';').first
    assert_equal [202, 'draft'], JSON.parse(body)
    assert_equal 'yes', response.headers['X-Json-Wrapper']

    get '/json-helper'
    assert_equal 201, status
    assert_equal({ 'count' => 2 }, JSON.parse(body))
  end

  def test_route_signature_exposes_declared_result_type_for_docs
    mock_app do
      result_type(:business_list, content_type: :json) { |data| JSON.generate(data) }
      get('/documented', result_type: :business_list) { [1, 'ok'] }
    end

    signature = @app.routes['GET'].find { |route| route[0].to_s == '/documented' }
    assert_equal :business_list, signature.result_type
    assert_equal :business_list, signature.result_metadata.name
  end
end
