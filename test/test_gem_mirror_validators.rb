require "rubygems/mirror"
require "rubygems/mirror/fetcher"
require "rubygems/mirror/validator_store"

require "minitest/autorun"
require "tempfile"
require "fileutils"
require "stringio"
require "zlib"
require "thread"

# A minimal response double that can block inside read_body until a test
# releases it, modelling headers arriving before the body is consumed.
class FakeResponse
  attr_reader :code, :headers, :body

  def initialize(code:, body: "", headers: {}, gate: nil)
    @code = code.to_s
    @body = body
    @headers = headers
    @gate = gate
  end

  def [](name)
    @headers.each { |key, value| return value if key.downcase == name.downcase }
    nil
  end

  def read_body
    @gate.wait if @gate
    yield @body
  end
end

# A controllable, in-process substitute for Net::HTTP::Persistent. Routes are
# keyed by request path and receive the request and invocation count.
class FakePersistent
  attr_reader :requests

  def initialize
    @routes = {}
    @requests = []
    @mutex = Mutex.new
  end

  def route(path, &block)
    @routes[path] = block
  end

  def request(uri, req)
    path = URI(uri.to_s).path
    count = @mutex.synchronize do
      @requests << [path, req]
      @requests.count { |requested_path, _| requested_path == path }
    end

    response = @routes.fetch(path).call(req, count)
    yield response if block_given?
    response
  end
end

class TestGemMirrorValidators < Minitest::Test
  SOURCE = "http://source.example/"
  OTHER_SOURCE = "http://other.example/"

  def setup
    @mirror_path = Dir.mktmpdir("gem_mirror_validators_#{Process.pid}")
  end

  def teardown
    FileUtils.rm_rf(@mirror_path)
  end

  def fetcher(source = SOURCE, **opts)
    @http = FakePersistent.new
    Gem::Mirror::Fetcher.new(source, **opts.merge(:http => @http,
                                                  :retries => 2,
                                                  :skiperror => false))
  end

  def destination(name = "specs.4.8.gz")
    File.join(@mirror_path, name)
  end

  def gzip(content)
    io = StringIO.new
    Zlib::GzipWriter.wrap(io) { |writer| writer.write(content) }
    io.string
  end

  def gunzip(content)
    Zlib::GzipReader.new(StringIO.new(content)).read
  end

  def request_for(path = "/specs.4.8.gz", index = 0)
    matches = @http.requests.select { |requested_path, _| requested_path == path }
    matches.fetch(index).last
  end

  # Blocks the first response until the test releases it, while signalling as
  # soon as the blocked request has reached the point just before writing.
  def blocking_gate
    mutex = Mutex.new
    condition = ConditionVariable.new
    entered = false
    release = false

    gate = Object.new
    gate.define_singleton_method(:wait) do
      mutex.synchronize do
        entered = true
        condition.signal
        condition.wait(mutex) until release
      end
    end
    gate.define_singleton_method(:await_entered) do
      mutex.synchronize { condition.wait(mutex) until entered }
    end
    gate.define_singleton_method(:release!) do
      mutex.synchronize do
        release = true
        condition.broadcast
      end
    end
    gate
  end

  def test_confirmed_etag_is_reused_on_the_next_request
    path = destination
    @http = FakePersistent.new
    @http.route("/specs.4.8.gz") do |_req, count|
      if count == 1
        FakeResponse.new(:code => 200, :body => "one",
                         :headers => { "ETag" => "v1" })
      else
        FakeResponse.new(:code => 304)
      end
    end
    mirror = Gem::Mirror.new(SOURCE, @mirror_path, 1, 2, false, false,
                             :http => @http, :skiperror => false)

    result = mirror.fetcher.fetch(File.join(SOURCE, "specs.4.8.gz"), path)

    assert result
    assert_equal "one", File.binread(path)

    # Rewriting an identical file changes its mtime, but not the record.
    future = Time.now + 3600
    File.utime(future, future, path)

    result = mirror.fetcher.fetch(File.join(SOURCE, "specs.4.8.gz"), path)

    refute result
    assert_equal "one", File.binread(path)
    assert_equal "v1", request_for("/specs.4.8.gz", 1)["If-None-Match"]
    assert_nil request_for("/specs.4.8.gz", 1)["If-Modified-Since"]
  end

  def test_sources_without_validators_keep_using_file_mtime
    path = destination
    @http = FakePersistent.new
    @http.route("/old.gz") do |req, count|
      if count == 1
        FakeResponse.new(:code => 200, :body => "old")
      else
        assert req["If-Modified-Since"]
        FakeResponse.new(:code => 304)
      end
    end
    mirror = Gem::Mirror.new(SOURCE, @mirror_path, 1, 2, false, false,
                             :http => @http, :skiperror => false)

    mirror.fetcher.fetch(File.join(SOURCE, "old.gz"), path)
    past = Time.now - 3600
    File.utime(past, past, path)
    result = mirror.fetcher.fetch(File.join(SOURCE, "old.gz"), path)

    refute result
    assert_equal "old", File.binread(path)
    refute File.file?("#{path}#{Gem::Mirror::ValidatorStore::SIDECAR_SUFFIX}")
  end

  def test_records_from_another_source_are_not_reused
    path = destination
    store = Gem::Mirror::ValidatorStore.new(SOURCE)
    store.synchronize(path) do
      store.save(path, :etag => "stale", :last_modified => nil)
    end

    other = fetcher(OTHER_SOURCE)
    @http.route("/specs.4.8.gz") do |req, count|
      assert_nil req["If-None-Match"] if count == 1
      FakeResponse.new(:code => 200, :body => "fresh",
                       :headers => { "ETag" => "fresh" })
    end

    other.fetch(File.join(OTHER_SOURCE, "specs.4.8.gz"), path)

    assert_equal "fresh", File.binread(path)
    assert_match(/another source/, other.last_skip_reason)
    current, reason = other.validators.load(path)
    assert_equal "fresh", current[:etag]
    assert_nil reason
  end

  def test_first_access_reports_why_no_record_was_reused
    path = destination
    mirror = fetcher
    @http.route("/specs.4.8.gz") do
      FakeResponse.new(:code => 200, :body => "first",
                       :headers => { "ETag" => "first" })
    end

    mirror.fetch(File.join(SOURCE, "specs.4.8.gz"), path)

    assert_match(/no validator record/, mirror.last_skip_reason)
  end

  def test_failed_partial_download_does_not_advance_the_record
    path = destination
    mirror = fetcher
    gate = blocking_gate
    @http.route("/gem.gem") do |_req, count|
      if count == 1
        FakeResponse.new(:code => 200, :body => "known",
                         :headers => { "ETag" => "known" })
      elsif count == 2
        FakeResponse.new(:code => 200, :body => "partial",
                         :headers => { "ETag" => "broken" },
                         :gate => gate)
      else
        FakeResponse.new(:code => 304)
      end
    end
    uri = File.join(SOURCE, "gem.gem")

    mirror.fetch(uri, path)

    thread = Thread.new { mirror.fetch(uri, path) }
    gate.await_entered
    thread.kill
    thread.join

    assert_empty Dir.glob(File.join(@mirror_path, "*.staging.*"))
    assert_empty Dir.glob(File.join(@mirror_path, "*.backup.*"))
    assert_equal "known", File.binread(path)
    current, = mirror.validators.load(path)
    assert_equal "known", current[:etag]

    mirror.fetch(uri, path)

    assert_equal "known", File.binread(path)
    assert_equal "known", request_for("/gem.gem", 2)["If-None-Match"]
  end

  def test_records_are_maintained_per_file
    first = destination("first.gz")
    second = destination("second.gz")
    mirror = fetcher
    @http.route("/first.gz") do
      FakeResponse.new(:code => 200, :body => "one",
                       :headers => { "ETag" => "one" })
    end
    @http.route("/second.gz") do
      FakeResponse.new(:code => 200, :body => "two",
                       :headers => { "ETag" => "two" })
    end

    mirror.fetch(File.join(SOURCE, "first.gz"), first)
    mirror.fetch(File.join(SOURCE, "second.gz"), second)

    first_record, = mirror.validators.load(first)
    second_record, = mirror.validators.load(second)
    assert_equal "one", first_record[:etag]
    assert_equal "two", second_record[:etag]

    mirror.fetch(File.join(SOURCE, "first.gz"), first)

    assert_equal "one", request_for("/first.gz", 1)["If-None-Match"]
    assert_equal 2, @http.requests.count { |path, _| path == "/first.gz" }
    assert_equal 1, @http.requests.count { |path, _| path == "/second.gz" }
  end

  def test_conflicting_publication_is_retried_with_a_consistent_pair
    path = destination
    gate = blocking_gate
    mirror = fetcher
    @http.route("/specs.4.8.gz") do |_req, count|
      case count
      when 1
        FakeResponse.new(:code => 200, :body => "one",
                         :headers => { "ETag" => "one" }, :gate => gate)
      when 2
        FakeResponse.new(:code => 200, :body => "two",
                         :headers => { "ETag" => "two" })
      else
        FakeResponse.new(:code => 304)
      end
    end
    uri = File.join(SOURCE, "specs.4.8.gz")

    first = Thread.new { mirror.fetch(uri, path) }
    gate.await_entered

    mirror.fetch(uri, path)
    assert_equal "two", File.binread(path)
    current, = mirror.validators.load(path)
    assert_equal "two", current[:etag]

    gate.release!
    first.join

    assert_equal "two", File.binread(path)
    current, = mirror.validators.load(path)
    assert_equal "two", current[:etag]
    assert_equal 3, @http.requests.size
    assert_equal "two", request_for("/specs.4.8.gz", 2)["If-None-Match"]
  end

  def test_failed_publication_leaves_other_indexes_independent
    failing = destination("failing.gz")
    healthy = destination("healthy.gz")
    mirror = fetcher(:before_publish => lambda do |_resp, path|
      raise "publication stopped" if path == failing
    end)
    @http.route("/failing.gz") do
      FakeResponse.new(:code => 200, :body => "new",
                       :headers => { "ETag" => "new" })
    end
    @http.route("/healthy.gz") do
      FakeResponse.new(:code => 200, :body => "ok",
                       :headers => { "ETag" => "ok" })
    end

    assert_raises(RuntimeError) do
      mirror.fetch(File.join(SOURCE, "failing.gz"), failing)
    end
    mirror.fetch(File.join(SOURCE, "healthy.gz"), healthy)

    refute File.file?(failing)
    refute File.file?(mirror.validators.sidecar_path(failing))
    assert_empty Dir.glob(File.join(@mirror_path, "*.staging.*"))
    assert_empty Dir.glob(File.join(@mirror_path, "*.backup.*"))
    assert_equal "ok", File.binread(healthy)
    healthy_record, = mirror.validators.load(healthy)
    assert_equal "ok", healthy_record[:etag]
  end

  def test_records_survive_restart_through_the_mirror_entry_point
    path = destination
    @http = FakePersistent.new
    @http.route("/specs.4.8.gz") do |_req, count|
      if count == 1
        FakeResponse.new(:code => 200, :body => gzip("index"),
                         :headers => { "ETag" => "persisted",
                                       "Last-Modified" => "Mon, 07 Dec 2026 00:00:00 GMT" })
      else
        FakeResponse.new(:code => 304)
      end
    end

    first = Gem::Mirror.new(SOURCE, @mirror_path, 1, 2, false, false,
                            :http => @http, :skiperror => false)
    first.fetcher.fetch(File.join(SOURCE, "specs.4.8.gz"), path)

    restarted = Gem::Mirror.new(SOURCE, @mirror_path, 1, 2, false, false,
                                :http => @http, :skiperror => false)
    result = restarted.fetcher.fetch(File.join(SOURCE, "specs.4.8.gz"), path)

    refute result
    assert_equal "index", gunzip(File.binread(path))
    assert_equal "persisted", request_for("/specs.4.8.gz", 1)["If-None-Match"]
    assert_equal "Mon, 07 Dec 2026 00:00:00 GMT",
                 request_for("/specs.4.8.gz", 1)["If-Modified-Since"]
  end
end


