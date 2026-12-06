require 'rubygems/mirror'
require 'net/http/persistent'
require 'time'
require 'rubygems/mirror/validator_store'

class Gem::Mirror::Fetcher
  # TODO  beef
  class Error < StandardError; end

  # :http allows injecting a request transport, and :before_publish a
  # callback invoked after a response body was staged but before its content
  # and validator record are published. Both are primarily used by tests.
  def initialize(source = nil, opts = {})
    if source.is_a?(Hash)
      # Backwards compatible form: Fetcher.new(:retries => 1, ...)
      opts = source
      source = nil
    end

    @source = source
    @validators = source && Gem::Mirror::ValidatorStore.new(source)
    @before_publish = opts.delete(:before_publish)
    @http = opts.delete(:http) ||
      if defined?(Net::HTTP::Persistent::DEFAULT_POOL_SIZE)
        Net::HTTP::Persistent.new(name: self.class.name, proxy: :ENV)
      else
        # net-http-persistent < 3.0
        Net::HTTP::Persistent.new(self.class.name, :ENV)
      end

    @opts = opts

    # default opts
    @opts[:retries] ||= 1
    @opts[:skiperror] = true if @opts[:skiperror].nil?
  end

  attr_reader :validators, :last_skip_reason

  # Fetch a source path under the base uri, and put it in the same or given
  # destination path under the base path.
  def fetch(uri, path)
    retries = @opts[:retries]

    begin
      expected_validators, modified_time = conditional_headers(path)

      req = Net::HTTP::Get.new URI.parse(uri).path
      apply_conditional_headers(req, expected_validators, modified_time)

      # Net::HTTP will throw an exception on things like http timeouts.
      # Therefore some generic error handling is needed in case no response
      # is returned so the whole mirror operation doesn't abort prematurely.
      begin
        response = request(uri, req)
        handle_response(response, path, expected_validators)
      rescue Exception => e
        # Transport failures are generic and retryable below; publication and
        # response errors must propagate instead of being reported as warns.
        raise unless e.is_a?(SystemCallError) || e.is_a?(IOError) ||
                     e.is_a?(Timeout::Error) || e.is_a?(SocketError)
        warn "Error connecting to #{uri.to_s}: #{e.message}"
      end
    rescue Error, Gem::Mirror::ValidatorStore::Conflict
      retries -= 1
      retry if retries > 0
      raise if not @opts[:skiperror]
    end
  end

  # Returns the validators the next request may confirm against, plus the
  # file modification time used as a fallback when a source never confirmed
  # any validators.
  def conditional_headers(path)
    if @validators
      validators, reason = @validators.load(path)
      @last_skip_reason = reason unless validators
      return [validators, nil] if validators
    end

    [nil, File.exist?(path) && File.stat(path).mtime.rfc822]
  end

  def apply_conditional_headers(req, validators, modified_time)
    if validators
      req.add_field 'If-None-Match', validators[:etag] if validators[:etag]
      req.add_field 'If-Modified-Since', validators[:last_modified] if validators[:last_modified]
    elsif modified_time
      req.add_field 'If-Modified-Since', modified_time
    end
  end

  def request(uri, req)
    response = nil
    @http.request(uri, req) { |resp| response = resp }
    response
  end

  # Handle an http response, follow redirects, etc. returns true if a file was
  # downloaded, false if a 304. Raise Error on unknown responses.
  def handle_response(resp, path, expected_validators)
    case resp.code.to_i
    when 304
      false
    when 301, 302
      follow_redirect(resp, path)
    when 200
      publish(resp, path, expected_validators)
    when 403, 404
      raise Error,"#{resp.code} on #{File.basename(path)}"
    else
      raise Error, "unexpected response #{resp.inspect}"
    end
    # TODO rescue http errors and reraise cleanly
  end

  def follow_redirect(resp, path)
    expected_validators, = conditional_headers(path)
    req = Net::HTTP::Get.new(URI.parse(resp['location']).path)
    apply_conditional_headers(req, expected_validators, nil)
    handle_response(request(resp['location'], req), path, expected_validators)
  end

  # Stages the downloaded body before the content and its validator record
  # are published together, so readers never observe one without the other.
  def publish(resp, path, expected_validators)
    validators = response_validators(resp)

    if @validators
      staged = stage_response(resp, path)
      backup = backup_existing(path)

      begin
        @before_publish.call(resp, path) if @before_publish
        @validators.commit(path, staged, validators, expected_validators)
      rescue Exception
        @validators.rollback(path, backup)
        raise
      ensure
        File.delete(staged) if staged && File.file?(staged)
        File.delete(backup) if backup && File.file?(backup)
      end
    else
      write_file(resp, path)
    end

    true
  end

  def stage_response(resp, path)
    body = +''
    resp.read_body { |chunk| body << chunk }
    @validators.stage(path, body)
  end

  def backup_existing(path)
    return unless File.file?(path)

    backup = "#{path}.backup.#{Process.pid}.#{Thread.current.object_id}"
    FileUtils.mv(path, backup)
    backup
  end

  def response_validators(resp)
    validators = {}
    validators[:etag] = resp['ETag'] if resp['ETag']
    validators[:last_modified] = resp['Last-Modified'] if resp['Last-Modified']
    validators
  end

  # Writes an http response object directly to a path when no validator store
  # is configured. On error the target file is removed.
  def write_file(resp, path)
    FileUtils.mkdir_p File.dirname(path)
    File.open(path, 'wb') do |output|
      resp.read_body { |chunk| output << chunk }
    end
    true
  ensure
    # cleanup incomplete files, rescue perm errors etc, they're being
    # raised already.
    File.delete(path) rescue nil if $!
  end

end
