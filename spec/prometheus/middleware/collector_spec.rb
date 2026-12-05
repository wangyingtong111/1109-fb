# encoding: UTF-8

require 'rack/test'
require 'prometheus/middleware/collector'

describe Prometheus::Middleware::Collector do
  include Rack::Test::Methods

  # Reset the data store
  before do
    Prometheus::Client.config.data_store = Prometheus::Client::DataStores::Synchronized.new
  end

  let(:registry) do
    Prometheus::Client::Registry.new
  end

  let(:original_app) do
    ->(_) { [200, { 'content-type' => 'text/html' }, ['OK']] }
  end

  let!(:app) do
    described_class.new(original_app, registry: registry)
  end

  let(:dummy_error) { RuntimeError.new("Dummy error from tests") }

  it 'returns the app response' do
    get '/foo'

    expect(last_response).to be_ok
    expect(last_response.body).to eql('OK')
  end

  it 'handles errors in the registry gracefully' do
    counter = registry.get(:http_server_requests_total)
    expect(counter).to receive(:increment).and_raise(dummy_error)

    get '/foo'

    expect(last_response).to be_ok
  end

  it 'traces request information' do
    expect(app).to receive(:realtime).and_yield.and_return(0.2)

    get '/foo'

    metric = :http_server_requests_total
    labels = { method: 'get', path: '/foo', code: '200' }
    expect(registry.get(metric).get(labels: labels)).to eql(1.0)

    metric = :http_server_request_duration_seconds
    labels = { method: 'get', path: '/foo' }
    expect(registry.get(metric).get(labels: labels)).to include("0.1" => 0, "0.25" => 1)
  end

  it 'includes SCRIPT_NAME in the path if provided' do
    metric = :http_server_requests_total

    get '/foo'
    expect(registry.get(metric).values.keys.last[:path]).to eql("/foo")

    env('SCRIPT_NAME', '/engine')
    get '/foo'
    env('SCRIPT_NAME', nil)
    expect(registry.get(metric).values.keys.last[:path]).to eql("/engine/foo")
  end

  it 'normalizes paths containing numeric IDs by default' do
    expect(app).to receive(:realtime).and_yield.and_return(0.3)

    get '/foo/42/bars'

    metric = :http_server_requests_total
    labels = { method: 'get', path: '/foo/:id/bars', code: '200' }
    expect(registry.get(metric).get(labels: labels)).to eql(1.0)

    metric = :http_server_request_duration_seconds
    labels = { method: 'get', path: '/foo/:id/bars' }
    expect(registry.get(metric).get(labels: labels)).to include("0.1" => 0, "0.5" => 1)
  end

  it 'normalizes paths containing UUIDs by default' do
    expect(app).to receive(:realtime).and_yield.and_return(0.3)

    get '/foo/5180349d-a491-4d73-af30-4194a46bdff3/bars'

    metric = :http_server_requests_total
    labels = { method: 'get', path: '/foo/:uuid/bars', code: '200' }
    expect(registry.get(metric).get(labels: labels)).to eql(1.0)

    metric = :http_server_request_duration_seconds
    labels = { method: 'get', path: '/foo/:uuid/bars' }
    expect(registry.get(metric).get(labels: labels)).to include("0.1" => 0, "0.5" => 1)
  end

  it 'handles consecutive path segments containing IDs' do
    expect(app).to receive(:realtime).and_yield.and_return(0.3)

    get '/foo/42/24'

    metric = :http_server_requests_total
    labels = { method: 'get', path: '/foo/:id/:id', code: '200' }
    expect(registry.get(metric).get(labels: labels)).to eql(1.0)

    metric = :http_server_request_duration_seconds
    labels = { method: 'get', path: '/foo/:id/:id' }
    expect(registry.get(metric).get(labels: labels)).to include("0.1" => 0, "0.5" => 1)
  end

  it 'handles consecutive path segments containing UUIDs' do
    expect(app).to receive(:realtime).and_yield.and_return(0.3)

    get '/foo/5180349d-a491-4d73-af30-4194a46bdff3/5180349d-a491-4d73-af30-4194a46bdff2'

    metric = :http_server_requests_total
    labels = { method: 'get', path: '/foo/:uuid/:uuid', code: '200' }
    expect(registry.get(metric).get(labels: labels)).to eql(1.0)

    metric = :http_server_request_duration_seconds
    labels = { method: 'get', path: '/foo/:uuid/:uuid' }
    expect(registry.get(metric).get(labels: labels)).to include("0.1" => 0, "0.5" => 1)
  end

  context 'when the app raises an exception' do
    let(:original_app) do
      lambda do |env|
        raise dummy_error if env['PATH_INFO'] == '/broken'

        [200, { 'content-type' => 'text/html' }, ['OK']]
      end
    end

    before do
      get '/foo'
    end

    it 'traces exceptions' do
      expect { get '/broken' }.to raise_error RuntimeError

      metric = :http_server_exceptions_total
      labels = { exception: 'RuntimeError' }
      expect(registry.get(metric).get(labels: labels)).to eql(1.0)
    end
  end

  context 'when streaming metrics are enabled' do
    let(:env) { Rack::MockRequest.env_for('/stream') }

    let(:stream_body) do
      Class.new do
        def each
          yield 'first'
          sleep 0.05
          yield 'second'
        end
      end.new
    end

    let(:original_app) do
      ->(_) { [200, { 'content-type' => 'text/plain' }, stream_body] }
    end

    let!(:app) do
      described_class.new(original_app, registry: registry, streaming: true)
    end

    def stream_request_value(outcome, code: '200', method: 'get', path: '/stream')
      registry.get(:http_server_streaming_requests_total).get(
        labels: {
          code: code,
          method: method,
          path: path,
          outcome: outcome,
        }
      )
    end

    it 'records only when the body reaches a terminal state' do
      response = app.call(env)

      expect(stream_request_value('success')).to eql(0.0)
      expect(stream_request_value('closed')).to eql(0.0)
      expect(stream_request_value('exception')).to eql(0.0)
      expect(registry.get(:http_server_requests_total).values).to be_empty
      expect(registry.get(:http_server_request_duration_seconds).values).to be_empty
    end

    it 'yields chunks as they are read and measures the full streaming duration' do
      body = app.call(env).last
      chunks = []
      body.each { |chunk| chunks << chunk }
      body.close

      expect(chunks).to eql(%w[first second])
      expect(stream_request_value('success')).to eql(1.0)
      expect(registry.get(:http_server_requests_total).get(
        labels: { code: '200', method: 'get', path: '/stream' }
      )).to eql(1.0)

      duration = registry.get(:http_server_streaming_request_duration_seconds).get(
        labels: { method: 'get', path: '/stream', outcome: "success" }
      )
      expect(duration["+Inf"]).to eql(1.0)
      expect(duration["sum"]).to be >= 0.05

      duration = registry.get(:http_server_request_duration_seconds).get(
        labels: { method: 'get', path: '/stream' }
      )
      expect(duration["+Inf"]).to eql(1.0)
      expect(duration["sum"]).to be >= 0.05
    end

    context 'when body enumeration raises after the first chunk' do
      let(:stream_body) do
        Class.new do
          def initialize(dummy_error)
            @dummy_error = dummy_error
          end

          def each
            yield 'first'
            raise @dummy_error
          end

          def close
            @closed = true
          end
        end.new(dummy_error)
      end

      it 'records one stream failure and never turns cleanup into a success' do
        body = app.call(env).last

        expect(stream_request_value('exception')).to eql(0.0)
        expect { body.each { |_chunk| } }.to raise_error RuntimeError
        expect(stream_request_value('exception')).to eql(1.0)
        expect(registry.get(:http_server_requests_total).values).to be_empty
        expect(registry.get(:http_server_streaming_failures_total).get(
          labels: { exception: 'RuntimeError' }
        )).to eql(1.0)

        body.close

        expect(registry.get(:http_server_streaming_failures_total).get(
          labels: { exception: 'RuntimeError' }
        )).to eql(1.0)
        expect(stream_request_value('success')).to eql(0.0)
      end
    end

    context 'when the reader stops early' do
      it 'records an early close only once' do
        body = app.call(env).last
        body.each { |_chunk| break }

        expect(stream_request_value('success')).to eql(0.0)
        expect(stream_request_value('closed')).to eql(0.0)

        body.close
        body.close

        expect(stream_request_value('closed')).to eql(1.0)
        expect(stream_request_value('success')).to eql(0.0)
      end
    end
  end

  context 'when provided a custom metrics_prefix' do
    let!(:app) do
      described_class.new(
        original_app,
        registry: registry,
        metrics_prefix: 'lolrus',
      )
    end

    it 'provides alternate metric names' do
      expect(
        registry.get(:lolrus_requests_total),
      ).to be_a(Prometheus::Client::Counter)
      expect(
        registry.get(:lolrus_request_duration_seconds),
      ).to be_a(Prometheus::Client::Histogram)
      expect(
        registry.get(:lolrus_exceptions_total),
      ).to be_a(Prometheus::Client::Counter)
      expect(registry.get(:lolrus_streaming_requests_total)).to be(nil)
      expect(registry.get(:lolrus_streaming_request_duration_seconds)).to be(nil)
      expect(registry.get(:lolrus_streaming_failures_total)).to be(nil)
    end

    it "doesn't register the default metrics" do
      expect(registry.get(:http_server_requests_total)).to be(nil)
      expect(registry.get(:http_server_request_duration_seconds)).to be(nil)
      expect(registry.get(:http_server_exceptions_total)).to be(nil)
    end
  end
end
