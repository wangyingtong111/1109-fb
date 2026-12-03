require_relative "../spec_helper"

describe "json_parser plugin" do 
  deprecated "parses incoming json if content type specifies json" do
    app(:json_parser){|r| r.params['a']['b'].to_s}
    body('rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'text/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
  end
end

describe "json_parser plugin" do 
  def json_parser_app(&block)
    app(:bare) do
      plugin :json_parser, :content_type_regexp=>/\Aapplication\/json\b/i
      route(&block)
    end
  end

  before do
    json_parser_app{|r| r.params['a']['b'].to_s}
  end

  it "parses incoming json if content type specifies json" do
    body('rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
  end

  it "Handles Rack::Request#POST being called in advance" do
    env = req_env('rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST')
    r = Rack::Request.new(env)
    r.POST
    body(env).must_equal '1'
  end

  it "doesn't affect parsing of non-json content type" do
    body('rack.input'=>rack_input('a[b]=1'), 'REQUEST_METHOD'=>'POST').must_equal '1'
  end

  it "parses incoming json if content type specifies json and body is already read" do
    @app.route do |r|
      r.body.read
      r.params['a']['b'].to_s
    end
    body('rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
  end unless Rack.release >= '2.3'

  it "returns 400 for invalid json" do
    req('rack.input'=>rack_input('{"a":{"b":1}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal [400, {}, []]
  end

  deprecated "returns 400 for invalid json when using params_capturing plugin" do
    @app.plugin :params_capturing
    req('rack.input'=>rack_input('{"a":{"b":1}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal [400, {}, []]
  end

  it "raises by default if r.params is called and a non-hash is submitted" do
    proc do
      req('rack.input'=>rack_input('[1]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST')
    end.must_raise
  end
end

describe "json_parser plugin" do 
  def json_parser_app(&block)
    app(:bare) do
      plugin :json_parser, :content_type_regexp=>/\Aapplication\/json\b/i
      route(&block)
    end
  end

  it "handles empty request bodies" do
    json_parser_app do |r|
      r.params.length.to_s
    end
    body('rack.input'=>rack_input(''), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '0'
  end

  it "handles arrays and other non-hash values using r.POST" do
    json_parser_app do |r|
      r.POST.inspect
    end
    body('rack.input'=>rack_input('[ 1 ]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '[1]'
  end

  it "supports :wrap=>:always option" do
    app(:bare) do
      plugin(:json_parser, :wrap=>:always, :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        r.post 'a' do r.params['_json']['a']['b'].to_s end
        r.params['_json'][1].to_s
      end
    end
    body('/a', 'rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
    body('rack.input'=>rack_input('[true, 2]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '2'
  end

  it "supports :wrap=>:unless_hash option" do
    app(:bare) do
      plugin(:json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        r.post 'a' do r.params['a']['b'].to_s end
        r.params['_json'][1].to_s
      end
    end
    body('/a', 'rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
    body('rack.input'=>rack_input('[true, 2]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '2'
  end

  it "raises for unsupported :wrap option" do
    proc do 
      app(:bare) do
        plugin(:json_parser, :wrap=>:foo, :content_type_regexp=>/\Aapplication\/json\b/i)
      end
    end.must_raise Roda::RodaError
  end

  it "supports :error_handler option" do
    app(:bare) do
      plugin(:json_parser, :error_handler=>proc{|r| r.halt [401, {}, ['bad']]}, :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        r.params['a']['b'].to_s
      end
    end
    req('rack.input'=>rack_input('{"a":{"b":1}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal [401, {}, ['bad']]
  end

  it "works with bare POST" do
    app(:bare) do
      plugin(:json_parser, :error_handler=>proc{|r| r.halt [401, {}, ['bad']]}, :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        (r.POST['a']['b'] + r.POST['a']['c']).to_s
      end
    end
    body('rack.input'=>rack_input('{"a":{"b":1,"c":2}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '3'
  end

  it "supports :parser option" do
    app(:bare) do
      plugin(:json_parser, :parser=>method(:eval), :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        r.params['a']['b'].to_s
      end
    end
    body('rack.input'=>rack_input("{'a'=>{'b'=>1}}"), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
  end

  it "supports :include_request option" do
    app(:bare) do
      plugin(:json_parser,
        :include_request => true,
        :parser => lambda{|s,r| {'a'=>s, 'b'=>r.path_info}},
        :content_type_regexp=>/\Aapplication\/json\b/i)
      route do |r|
        "#{r.params['a']}:#{r.params['b']}"
      end
    end
    body('rack.input'=>rack_input('{}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '{}:/'
  end

  it "supports resetting :include_request option to false" do
    app(:bare) do
      plugin :json_parser, :include_request => true, :content_type_regexp=>/\Aapplication\/json\b/i
      plugin :json_parser, :include_request => false
      route do |r|
        r.params['a']['b'].to_s
      end
    end
    body('rack.input'=>rack_input('{"a":{"b":1}}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').must_equal '1'
  end

  it "exposes the parsed array through r.json_body and the wrapped parameters through r.POST" do
    app(:bare) do
      plugin :json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        [
          r.POST['_json'].inspect,
          r.json_body.inspect,
          r.json_body?.inspect,
          r.json_body_wrapped?.inspect,
        ].join('|')
      end
    end
    body('rack.input'=>rack_input('[7]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal '[7]|[7]|true|true'
  end

  it "keeps the full object and does not treat an uploaded _json key as a wrapper" do
    app(:bare) do
      plugin :json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        [
          r.params['kind'],
          r.params['_json'].inspect,
          r.json_body['kind'],
          r.json_body['_json'].inspect,
          r.json_body_wrapped?.inspect,
        ].join('|')
      end
    end
    body('rack.input'=>rack_input('{"_json":[7],"kind":"draft"}'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal 'draft|[7]|draft|[7]|false'
  end

  it "distinguishes an explicit null body from a request without a body" do
    json_parser_app do |r|
      [r.json_body.inspect, r.json_body?.inspect, r.json_body_wrapped?.inspect].join('|')
    end

    body('rack.input'=>rack_input('null'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal 'nil|true|false'
    body('rack.input'=>rack_input(''), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal 'nil|false|false'
    body('rack.input'=>rack_input(''), 'QUERY_STRING'=>'a=1', 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'GET').
      must_equal 'nil|false|false'
  end

  it "reads the input once regardless of the order params and the raw view are accessed" do
    input = Class.new(StringIO) do
      attr_reader :read_count
      def initialize(*)
        super
        @read_count = 0
      end
      def read(*)
        @read_count += 1
        super
      end
    end

    app(:bare) do
      plugin :json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        response.write [r.params['_json'].inspect, r.json_body.inspect, r.json_body_wrapped?.inspect].join('|')
      end
    end
    io = input.new('[7]')
    body('rack.input'=>io, 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal '[7]|[7]|true'
    io.read_count.must_equal 1

    app(:bare) do
      plugin :json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        response.write [r.json_body.inspect, r.params['_json'].inspect, r.json_body_wrapped?.inspect].join('|')
      end
    end
    io = input.new('[7]')
    body('rack.input'=>io, 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal '[7]|[7]|true'
    io.read_count.must_equal 1
  end

  it "reuses the cached parse error instead of replacing it with an empty object" do
    app(:bare) do
      plugin :json_parser,
        :error_handler=>proc{},
        :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        begin
          r.json_body
        rescue JSON::ParserError
          begin
            r.params
          rescue JSON::ParserError => e
            "second:#{e.class.name}"
          end
        end
      end
    end
    body('rack.input'=>rack_input('{"a":'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal 'second:JSON::ParserError'
  end

  it "does not change the r.params merge priority or rewrite the raw view" do
    app(:bare) do
      plugin :json_parser, :wrap=>:unless_hash, :content_type_regexp=>/\Aapplication\/json\b/i
      route do |r|
        r.params['extra'] = 1
        r.params['_json'] = 'changed'
        [r.params['a'], r.json_body['kind'], r.json_body['_json'].inspect, r.json_body_wrapped?.inspect].join('|')
      end
    end
    body('/a=query', 'rack.input'=>rack_input('{"_json":[7],"kind":"draft","a":"body"}'),
      'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal 'body|draft|[7]|false'
  end

  it "leaves the raw shape untouched when no wrap option is configured" do
    json_parser_app do |r|
      [r.POST.inspect, r.json_body.inspect, r.json_body_wrapped?.inspect].join('|')
    end
    body('rack.input'=>rack_input('[7]'), 'CONTENT_TYPE'=>'application/json', 'REQUEST_METHOD'=>'POST').
      must_equal '[7]|[7]|false'
  end

  it "does not treat a non-json content type as a json body" do
    json_parser_app do |r|
      [r.json_body.inspect, r.json_body?.inspect, r.params.length.inspect].join('|')
    end
    body('rack.input'=>rack_input('a=1'), 'CONTENT_TYPE'=>'application/x-www-form-urlencoded', 'REQUEST_METHOD'=>'POST').
      must_equal 'nil|false|1'
  end
end
