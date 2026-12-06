require 'rubygems/mirror'
require 'fileutils'
require 'thread'
require 'time'
require 'yaml'

class Gem::Mirror::ValidatorStore
  # Raised when a publication was based on a validator record that another
  # publication has since replaced. The caller may retry the request.
  class Conflict < StandardError; end

  SIDECAR_SUFFIX = '.validators'.freeze

  attr_reader :source

  # Persists the conditional-request validators (ETag and Last-Modified) that
  # a source actually confirmed. Records live next to each mirrored file so
  # they are independent of the file's modification time and survive
  # restores, directory moves and rewrites of identical content.
  def initialize(source)
    @source = source.to_s
    @locks = {}
    @locks_mutex = Mutex.new
  end

  # Serializes every read and publication that touches the given destination
  # path, including its sidecar record.
  def synchronize(path, &block)
    lock_for(path).synchronize(&block)
  end

  # Returns the confirmed validators for +path+ as a hash containing the
  # :etag and :last_modified keys. A nil result and a human readable reason
  # describe why no previously published record could be reused.
  def load(path)
    sidecar = sidecar_path(path)

    unless File.file?(sidecar)
      return nil, "no validator record at #{sidecar}"
    end

    record =
      begin
        YAML.safe_load(File.binread(sidecar))
      rescue Psych::Exception, ArgumentError => error
        return nil, "unreadable validator record at #{sidecar}: #{error.message}"
      end

    unless record.is_a?(Hash)
      return nil, "invalid validator record at #{sidecar}"
    end

    if record['source'] != @source
      return nil, "validator record at #{sidecar} belongs to another source"
    end

    validators = record['validators']

    unless validators.is_a?(Hash) && (validators['etag'] || validators['last_modified'])
      return nil, "validator record at #{sidecar} contains no validators"
    end

    {
      :etag => validators['etag'],
      :last_modified => validators['last_modified']
    }
  end

  # Atomically replaces the sidecar for +path+ with the confirmed
  # validators. Must be called while holding the lock for +path+.
  def save(path, validators)
    record = {
      'source' => @source,
      'updated_at' => Time.now.utc.iso8601,
      'validators' => {
        'etag' => validators[:etag],
        'last_modified' => validators[:last_modified]
      }
    }

    replace_file(sidecar_path(path), YAML.dump(record))
  end

  # Removes a record that no longer applies, for instance when a source stops
  # returning validators. Missing sidecars are ignored.
  def delete(path)
    File.delete(sidecar_path(path)) if File.file?(sidecar_path(path))
  end

  def sidecar_path(path)
    "#{path}#{SIDECAR_SUFFIX}"
  end

  # Stages +content+ beside +path+ and returns the temporary path. The caller
  # later commits it with commit, ensuring readers never observe a partial
  # file.
  def stage(path, content)
    FileUtils.mkdir_p(File.dirname(path))
    temporary = "#{path}.staging.#{Process.pid}.#{Thread.current.object_id}"
    File.binwrite(temporary, content)
    temporary
  end

  # Publishes a staged file and its validators together. +expected_validators+
  # is the record the request was based on; a different published record
  # means another request won the race and raises Conflict so the stale
  # request can be retried.
  def commit(path, staged_path, validators, expected_validators)
    synchronize(path) do
      current, = load(path)

      unless same_generation?(current, expected_validators)
        raise Conflict, "validator record for #{path} changed during fetch"
      end

      replace_file(path, File.binread(staged_path))

      if validators.empty?
        delete(path)
      else
        save(path, validators)
      end

      true
    end
  end

  # Moves the previously published file back into place when publication
  # fails after the content was staged.
  def rollback(path, backup_path)
    synchronize(path) do
      if backup_path && File.file?(backup_path)
        replace_file(path, File.binread(backup_path))
      elsif File.file?(path)
        File.delete(path)
      end
    end
  end

  private

  def lock_for(path)
    @locks_mutex.synchronize { @locks[path] ||= Mutex.new }
  end

  def same_generation?(current, expected)
    current_generation = current && current.values_at(:etag, :last_modified)
    expected_generation = expected && expected.values_at(:etag, :last_modified)

    current_generation == expected_generation
  end

  def replace_file(path, content)
    temporary = "#{path}.tmp.#{Process.pid}.#{Thread.current.object_id}"
    File.binwrite(temporary, content)
    FileUtils.mv(temporary, path, :force => true)
  rescue
    File.delete(temporary) if temporary && File.file?(temporary)
    raise
  end
end
