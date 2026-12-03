require_relative "../spec_helper"

describe "not_allowed plugin" do 
  it "skips the current block if pass is called" do
    app(:not_allowed) do |r|
      r.root do
        'a'
      end

      r.is "c" do
        r.get do
          "cg"
        end

        r.post do
          "cp"
        end
      end

      r.on "q" do
        r.is do
          r.get do
            "q"
          end
        end
      end

      r.is "n" do
        r.is "b" do
        end

        r.get do
          "ng"
        end

        r.post do
          "np"
        end
      end

      r.get do
        r.is 'b' do
          'b'
        end
        r.is(/(d)/) do |s|
          s
        end
        r.get(/(e)/) do |s|
          s
        end
      end
    end

    body.must_equal 'a'
    s, h, b = req('REQUEST_METHOD'=>'POST')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'GET'
    b.must_be_empty

    body('/b').must_equal 'b'
    status('/b', 'REQUEST_METHOD'=>'POST').must_equal 404

    body('/d').must_equal 'd'
    status('/d', 'REQUEST_METHOD'=>'POST').must_equal 404

    body('/e').must_equal 'e'
    status('/e', 'REQUEST_METHOD'=>'POST').must_equal 404

    body('/q').must_equal 'q'
    s, _, b = req('/q', 'REQUEST_METHOD'=>'POST')
    s.must_equal 405
    b.must_be_empty

    body('/c').must_equal 'cg'
    body('/c', 'REQUEST_METHOD'=>'POST').must_equal 'cp'
    s, h, b = req('/c', 'REQUEST_METHOD'=>'PATCH')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'GET, POST'
    b.must_be_empty

    body("/n").must_equal 'ng'
    body("/n", 'REQUEST_METHOD'=>'POST').must_equal 'np'
    s, h, b = req('/n', 'REQUEST_METHOD'=>'PATCH')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'GET, POST'
    b.must_be_empty

    @app.plugin :head
    header(RodaResponseHeaders::ALLOW, 'REQUEST_METHOD'=>'POST').must_equal 'HEAD, GET'
    header(RodaResponseHeaders::ALLOW, '/c', 'REQUEST_METHOD'=>'PATCH').must_equal 'HEAD, GET, POST'
    
    @app.plugin :status_handler
    @app.status_handler(405, :keep_headers=>[RodaResponseHeaders::ALLOW]){'a'}

    s, h, b = req('REQUEST_METHOD'=>'POST')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'HEAD, GET'
    b.must_equal ['a']

    s, h, b = req('/c', 'REQUEST_METHOD'=>'PATCH')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'HEAD, GET, POST'
    b.must_equal ['a']
  end

  it "aggregates declarations registered by separate modules" do
    patch_enabled = false
    calls = []
    read_module = lambda do |r|
      r.get 'bundle' do
        calls << :read
        'read'
      end
    end
    rebuild_module = lambda do |r|
      r.post 'bundle' do
        calls << :rebuild
        'new'
      end
    end
    patch_module = lambda do |r|
      r.patch 'bundle' do
        calls << :patch
        'revise'
      end if patch_enabled
    end

    app(:not_allowed) do |r|
      read_module.call(r)
      rebuild_module.call(r)
      patch_module.call(r)
    end

    body('/bundle').must_equal 'read'
    body('/bundle', 'REQUEST_METHOD'=>'POST').must_equal 'new'

    calls.clear
    s, h, b = req('/bundle', 'REQUEST_METHOD'=>'PUT')
    s.must_equal 405
    h[RodaResponseHeaders::ALLOW].must_equal 'GET, POST'
    b.must_be_empty
    calls.must_equal []

    status('/missing').must_equal 404

    patch_enabled = true
    body('/bundle', 'REQUEST_METHOD'=>'PATCH').must_equal 'revise'
    header(RodaResponseHeaders::ALLOW, '/bundle', 'REQUEST_METHOD'=>'PUT').must_equal 'GET, POST, PATCH'
  end

  it "aggregates methods declared after a top-level is block" do
    app(:not_allowed) do |r|
      r.is 'bundle' do
        r.get do
          'read'
        end
        r.post do
          'new'
        end
      end

      r.patch 'bundle' do
        'revise'
      end
    end

    body('/bundle', 'REQUEST_METHOD'=>'POST').must_equal 'new'
    body('/bundle', 'REQUEST_METHOD'=>'PATCH').must_equal 'revise'
    header(RodaResponseHeaders::ALLOW, '/bundle', 'REQUEST_METHOD'=>'PUT').must_equal 'GET, POST, PATCH'
  end

  it "does not include methods from a disabled module" do
    app(:not_allowed) do |r|
      r.get 'bundle' do
        'read'
      end
    end

    body('/bundle').must_equal 'read'
    header(RodaResponseHeaders::ALLOW, '/bundle', 'REQUEST_METHOD'=>'PUT').must_equal 'GET'
    header(RodaResponseHeaders::ALLOW, '/bundle', 'REQUEST_METHOD'=>'POST').must_equal 'GET'
  end

  it "only contributes parameterized methods when their arguments match" do
    app(:not_allowed) do |r|
      r.get 'bundles', :id do |id|
        "download-#{id}"
      end
      r.post 'bundles', :id, 'rebuild' do |id|
        "rebuild-#{id}"
      end
    end

    body('/bundles/123').must_equal 'download-123'
    body('/bundles/123/rebuild', 'REQUEST_METHOD'=>'POST').must_equal 'rebuild-123'
    header(RodaResponseHeaders::ALLOW, '/bundles/123', 'REQUEST_METHOD'=>'PUT').must_equal 'GET'
    header(RodaResponseHeaders::ALLOW, '/bundles/123/rebuild', 'REQUEST_METHOD'=>'PUT').must_equal 'POST'
    status('/bundles/123/other', 'REQUEST_METHOD'=>'PUT').must_equal 404
  end

  it "preserves declaration order when the same method is declared twice" do
    calls = []
    app(:not_allowed) do |r|
      r.get 'dup' do
        calls << :first_get
        'first'
      end
      r.get 'dup' do
        calls << :second_get
        'second'
      end
      r.post 'dup' do
        calls << :post
        'post'
      end
    end

    body('/dup').must_equal 'first'
    calls.must_equal [:first_get]
    header(RodaResponseHeaders::ALLOW, '/dup', 'REQUEST_METHOD'=>'PUT').must_equal 'GET, GET, POST'
    body('/dup', 'REQUEST_METHOD'=>'POST').must_equal 'post'
    calls.last.must_equal :post
  end

  it "preserves explicit terminal responses when candidates were collected" do
    app(:not_allowed) do |r|
      r.get 'bundle' do
        'read'
      end
      r.post 'bundle' do
        'new'
      end
      r.put 'bundle' do
        r.halt([202, { 'X-Terminal' => 'yes' }, ['explicit']])
      end
    end

    s, h, b = req('/bundle', 'REQUEST_METHOD'=>'PUT')
    s.must_equal 202
    h['X-Terminal'].must_equal 'yes'
    b.must_equal ['explicit']
  end
end
