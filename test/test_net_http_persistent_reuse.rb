require 'rubygems'
require 'minitest/autorun'
require 'net/http/persistent'
require 'socket'
require 'stringio'
require 'timeout'

class TestNetHttpPersistentReuse < Minitest::Test
  class StubHTTP
    attr_accessor :keep_alive_timeout, :max_retries
    attr_reader :req

    def started?
      true
    end

    def finish
    end

    def request(req, &block)
      @req = req

      response = Net::HTTPResponse.allocate
      response.instance_variable_set :@header, {}

      def response.http_version
        '1.1'
      end

      def response.read_body
        :read_body
      end

      yield response if block_given?

      response
    end
  end

  class LoopbackCollector
    attr_reader :port, :records, :errors

    def initialize
      @server  = TCPServer.new '127.0.0.1', 0
      @port    = @server.addr[1]
      @records = []
      @errors  = []
      @closing = false
      @thread  = Thread.new { accept_loop }
    end

    def uri path = '/collect'
      URI "http://127.0.0.1:#{@port}#{path}"
    end

    def stop
      @closing = true
      @server.close rescue nil
      @thread.join 3 rescue nil
    end

    private

    def accept_loop
      until @closing
        begin
          readable = IO.select [@server], nil, nil, 0.2
        rescue IOError, Errno::EBADF, Errno::ENOTSOCK
          break
        end
        next unless readable

        begin
          client = @server.accept
          serve client
        rescue IOError, Errno::EBADF, Errno::ENOTSOCK
          break
        rescue StandardError => error
          @errors << "#{error.class}: #{error.message}"
        end
      end
    end

    def serve client
      request_line = client.gets("\r\n")
      return unless request_line

      headers = {}
      while (line = client.gets("\r\n"))
        break if line == "\r\n" || line.nil?
        name, value = line.split(':', 2)
        headers[name.downcase] = value.strip if name
      end

      length = headers['content-length']&.to_i || 0
      body   = length.positive? ? client.read(length) : ''
      tags   = headers['x-tag'] ? headers['x-tag'].split(',').map(&:strip) : []

      @records << { tags: tags, env: headers['x-env'], body: body }

      client.write "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
    ensure
      client.close rescue nil
    end
  end

  def setup
    ENV.delete 'http_proxy'
    ENV.delete 'HTTP_PROXY'
    ENV.delete 'http_proxy_user'
    ENV.delete 'HTTP_PROXY_USER'
    ENV.delete 'http_proxy_pass'
    ENV.delete 'HTTP_PROXY_PASS'
    ENV.delete 'no_proxy'
    ENV.delete 'NO_PROXY'
  end

  def shared_request
    request = Net::HTTP::Post.new '/collect'
    request.add_field 'X-Tag', 'caller-a'
    request.add_field 'X-Tag', 'caller-b'
    request['X-Env'] = 'base'
    request
  end

  def stub_client
    client = Net::HTTP::Persistent.new
    http   = StubHTTP.new

    connection = Net::HTTP::Persistent::Connection.allocate
    connection.http = http
    connection.ssl_generation = client.ssl_generation
    connection.reset
    connection.last_use = Time.now

    args = ['collector.example', 80, nil, nil, nil, nil]
    client.pool.available.push connection, connection_args: args

    [client, http]
  end

  def test_shared_request_is_synthesized_per_client_with_ordered_tags
    jia, jia_http = stub_client
    jia.headers['X-Tag']       = 'first'
    jia.override_headers['X-Env'] = 'override'

    yi, yi_http = stub_client
    yi.headers['X-Tag'] = 'next'

    original = shared_request

    jia.request 'http://collector.example/collect', original
    yi.request  'http://collector.example/collect', original

    jia_sent = jia_http.req
    yi_sent  = yi_http.req

    assert_equal %w[caller-a caller-b first], jia_sent.get_fields('X-Tag')
    assert_equal 'override',                  jia_sent['X-Env']
    assert_equal %w[caller-a caller-b next],  yi_sent.get_fields('X-Tag')
    assert_equal 'base',                     yi_sent['X-Env']

    assert_equal %w[caller-a caller-b], original.get_fields('X-Tag')
    assert_equal 'base',                original['X-Env']

    refute_same original, jia_sent
    refute_same original, yi_sent
    refute_same jia_sent, yi_sent
    refute_same jia_sent.instance_variable_get(:@header),
                original.instance_variable_get(:@header)
    refute_same jia_sent.get_fields('X-Tag'), original.get_fields('X-Tag')
  end

  def test_repeated_sends_through_one_client_do_not_accumulate_headers
    client, http = stub_client
    client.headers['X-Tag'] = 'first'

    original = shared_request

    client.request 'http://collector.example/collect', original
    first_sent = http.req

    client.request 'http://collector.example/collect', original
    second_sent = http.req

    assert_equal %w[caller-a caller-b first], first_sent.get_fields('X-Tag')
    assert_equal %w[caller-a caller-b first], second_sent.get_fields('X-Tag')
    assert_equal %w[caller-a caller-b], original.get_fields('X-Tag')
    refute_same first_sent, second_sent
  end

  def test_request_reuse_forwards_response_block
    client, http = stub_client
    client.override_headers['X-Env'] = 'override'

    original = shared_request
    yielded = nil

    client.request_reuse 'http://collector.example/collect', original do |response|
      yielded = response
      response.read_body
    end

    assert_kind_of Net::HTTPResponse, yielded
    assert_equal 'override', http.req['X-Env']
    assert_equal 'base',     original['X-Env']
  end

  def test_synthesize_request_deep_copies_headers_and_borrows_body_stream
    client, = stub_client

    stream  = StringIO.new 'body-data'
    request = shared_request
    request.content_length = 'body-data'.bytesize
    request.body_stream    = stream

    copy = client.synthesize_request request

    assert_same stream, copy.body_stream
    assert_equal 0, stream.pos
    refute_same request.instance_variable_get(:@header),
                copy.instance_variable_get(:@header)

    copy.add_field 'X-Tag', 'extra'

    assert_equal %w[caller-a caller-b extra], copy.get_fields('X-Tag')
    assert_equal %w[caller-a caller-b],      request.get_fields('X-Tag')
    assert_equal 0, stream.pos
  end

  def test_end_to_end_two_collectors_observe_their_synthesized_messages
    jia_server     = LoopbackCollector.new
    yi_server      = LoopbackCollector.new
    neutral_server = LoopbackCollector.new

    begin
      jia = Net::HTTP::Persistent.new name: 'jia-reuse-test'
      jia.headers['X-Tag']           = 'first'
      jia.override_headers['X-Env'] = 'override'

      yi = Net::HTTP::Persistent.new name: 'yi-reuse-test'
      yi.headers['X-Tag'] = 'next'

      neutral = Net::HTTP::Persistent.new name: 'neutral-reuse-test'

      original = shared_request

      Timeout.timeout(15) do
        jia.request     jia_server.uri,     original
        yi.request      yi_server.uri,      original
        neutral.request neutral_server.uri, original
      end

      assert_equal [ %w[caller-a caller-b first], 'override' ],
                   [jia_server.records.first[:tags], jia_server.records.first[:env]]
      assert_equal [ %w[caller-a caller-b next], 'base' ],
                   [yi_server.records.first[:tags], yi_server.records.first[:env]]
      assert_equal [ %w[caller-a caller-b], 'base' ],
                   [neutral_server.records.first[:tags], neutral_server.records.first[:env]]

      assert_equal %w[caller-a caller-b], original.get_fields('X-Tag')
      assert_equal 'base',                 original['X-Env']

      assert_empty jia_server.errors + yi_server.errors + neutral_server.errors
    ensure
      [jia_server, yi_server, neutral_server].each(&:stop)
    end
  end

  def test_end_to_end_borrowed_stream_is_sent_and_rewindable
    first_server  = LoopbackCollector.new
    second_server = LoopbackCollector.new

    begin
      payload = 'STREAM-PAYLOAD-0123456789'
      stream  = StringIO.new payload

      request = Net::HTTP::Post.new '/body'
      request.add_field 'X-Tag', 'caller-a'
      request.add_field 'X-Tag', 'caller-b'
      request.content_length = payload.bytesize
      request.body_stream    = stream

      jia = Net::HTTP::Persistent.new name: 'body-jia-test'
      Timeout.timeout(15) { jia.request first_server.uri('/body'), request }

      assert_equal payload, first_server.records.first[:body]
      assert stream.eof?

      stream.rewind

      yi = Net::HTTP::Persistent.new name: 'body-yi-test'
      Timeout.timeout(15) { yi.request second_server.uri('/body'), request }

      assert_equal payload, second_server.records.first[:body]
      assert_empty first_server.errors + second_server.errors
    ensure
      [first_server, second_server].each(&:stop)
    end
  end
end
