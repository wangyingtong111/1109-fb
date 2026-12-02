require_relative 'test_helper'
require 'json'

class RouteTraceTest < Minitest::Test
  def trace_report
    JSON.parse(last_response.headers.fetch(Sinatra::RouteTrace::HEADER))
  end

  it 'leaves ordinary requests unchanged when tracing is disabled' do
    fallback_calls = 0

    mock_app {
      get '/r' do
        'primary'
      end

      get '/r' do
        fallback_calls += 1
        'fallback'
      end
    }

    get '/r'

    assert_equal 200, status
    assert_equal 'primary', body
    assert_equal 0, fallback_calls
    assert_nil last_response.headers[Sinatra::RouteTrace::HEADER]
  end

  it 'records an entered route that explicitly passes before the archive route handles it' do
    primary_calls = 0
    archive_calls = 0

    mock_app {
      set :route_trace, :header

      get '/r' do
        primary_calls += 1
        pass
        'primary'
      end

      get '/r' do
        archive_calls += 1
        'archive'
      end
    }

    get '/r'

    assert_equal 200, status
    assert_equal 'archive', body
    assert_equal 1, primary_calls
    assert_equal 1, archive_calls

    report = trace_report
    assert_equal 200, report['response_status']
    assert_equal 2, report['entries'].length

    primary, archive = report['entries']
    assert_equal '/r', primary['pattern']
    assert_equal true, primary['path_matched']
    assert_equal true, primary['block_entered']
    assert_equal 'explicit_pass', primary['state']
    assert_equal true, primary['explicit_pass']
    assert_equal false, primary['selected']

    assert_equal '/r', archive['pattern']
    assert_equal 'handled', archive['state']
    assert_equal true, archive['selected']
    assert_equal archive['id'], report['selected']['id']
  end

  it 'distinguishes an explicit pass from a condition returning false' do
    second_condition_calls = 0
    archive_calls = 0

    mock_app {
      set :route_trace, :header

      define_singleton_method(:reject_first_condition) do |_enabled = nil|
        condition { false }
        condition { second_condition_calls += 1; true }
      end

      get '/r', reject_first_condition: true do
        'primary'
      end

      get '/r' do
        archive_calls += 1
        'archive'
      end
    }

    get '/r'

    assert_equal 'archive', body
    assert_equal 0, second_condition_calls
    assert_equal 1, archive_calls

    primary, archive = trace_report['entries']
    assert_equal 'condition_rejected', primary['state']
    assert_equal false, primary['selected']

    first_condition, second_condition = primary['conditions']
    assert_equal 'rejected', first_condition['state']
    assert_equal false, first_condition['value']
    assert_equal 'unchecked', second_condition['state']
    assert_nil second_condition['value']
    assert_nil second_condition['result_class']

    assert_equal 'handled', archive['state']
    assert_equal true, archive['selected']
  end

  it 'records nil conditions as passed because only false rejects a route' do
    mock_app {
      set :route_trace, :header
      condition { nil }
      get '/r' do
        'ok'
      end
    }

    get '/r'

    assert_equal 'ok', body
    entry = trace_report['entries'].first
    condition = entry['conditions'].first
    assert_equal 'passed', condition['state']
    assert_nil condition['value']
    assert_equal 'NilClass', condition['result_class']
    assert_equal 'handled', entry['state']
  end

  it 'uses the actual changing condition result from each request and never replays it' do
    checks = [0]
    values = [true, false]

    mock_app {
      set :route_trace, :header

      define_singleton_method(:changing_gate) do |checks, values|
        condition { checks[0] += 1; values.shift }
      end

      get '/r', changing_gate: [checks, values] do
        pass
        'primary'
      end

      get '/r' do
        'archive'
      end
    }

    get '/r'
    first_report = trace_report
    first_primary = first_report['entries'].first
    first_condition = first_primary['conditions'].first

    assert_equal 'archive', body
    assert_equal 1, checks[0]
    assert_equal [false], values
    assert_equal 'passed', first_condition['state']
    assert_equal true, first_condition['value']
    assert_equal 'explicit_pass', first_primary['state']

    get '/r'
    second_report = trace_report
    second_primary = second_report['entries'].first
    second_condition = second_primary['conditions'].first

    assert_equal 'archive', body
    assert_equal 2, checks[0]
    assert_equal [], values
    assert_equal 'rejected', second_condition['state']
    assert_equal false, second_condition['value']
    assert_equal 'condition_rejected', second_primary['state']
  end

  it 'records path mismatch separately and preserves parameterized matching' do
    mock_app {
      set :route_trace, :header

      get '/other' do
        'other'
      end

      get '/users/:id' do |id|
        "user-#{id}"
      end
    }

    get '/users/42'

    assert_equal 'user-42', body
    mismatch, matched = trace_report['entries']

    assert_equal '/other', mismatch['pattern']
    assert_equal false, mismatch['path_matched']
    assert_equal 'path_mismatch', mismatch['state']
    assert_equal [], mismatch['conditions']

    assert_equal '/users/:id', matched['pattern']
    assert_equal true, matched['path_matched']
    assert_equal '42', matched['path_params']['id']
    assert_equal 'handled', matched['state']
  end

  it 'records an unconsidered later route as not reached without executing it' do
    fallback_calls = 0

    mock_app {
      set :route_trace, :header

      get '/r' do
        'primary'
      end

      get '/r' do
        fallback_calls += 1
        'archive'
      end
    }

    get '/r'

    assert_equal 'primary', body
    assert_equal 0, fallback_calls
    report = trace_report
    assert_equal 2, report['entries'].length

    primary, fallback = report['entries']
    assert_equal 'handled', primary['state']
    assert_equal true, primary['selected']
    assert_equal 'not_reached', fallback['state']
    assert_equal false, fallback['reached']
    assert_nil fallback['path_matched']
    assert_equal 0, fallback_calls
  end

  it 'leaves conditions on an unconsidered backup route unchecked' do
    backup_condition_calls = 0
    backup_route_calls = 0

    mock_app {
      set :route_trace, :header

      define_singleton_method(:backup_gate) do |_enabled = nil|
        condition { backup_condition_calls += 1; true }
      end

      get '/r' do
        'primary'
      end

      get '/r', backup_gate: true do
        backup_route_calls += 1
        'archive'
      end
    }

    get '/r'

    assert_equal 'primary', body
    assert_equal 0, backup_condition_calls
    assert_equal 0, backup_route_calls

    primary, backup = trace_report['entries']
    assert_equal 'handled', primary['state']
    assert_equal 'not_reached', backup['state']
    condition = backup['conditions'].first
    assert_equal 'unchecked', condition['state']
    assert_nil condition['value']
    assert_nil condition['result_class']
  end

  it 'exposes the trace object from request and after-filter code' do
    mock_app {
      set :route_trace, true

      after('/trace') do
        response['X-Trace-Entry-Count'] = route_trace.entries.length.to_s
      end

      get '/trace' do
        'traced'
      end
    }

    get '/trace'

    assert_equal 200, status
    assert_equal 'traced', body
    assert_equal '1', last_response.headers['X-Trace-Entry-Count']
    assert_nil last_response.headers[Sinatra::RouteTrace::HEADER]
  end
end
