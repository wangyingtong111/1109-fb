require 'thread'

class Gem::Mirror::Pool
  # A single piece of work submitted to the pool.  The same record is used both
  # for the live queue and for the result handed back to callers, so a caller
  # never loses the exception raised by a job when a later job starts or when
  # the pool is reused for another round.
  class Job
    attr_reader :key, :block, :sequence, :round
    attr_accessor :status, :error, :value, :started_at, :finished_at

    def initialize(key, block, sequence, round)
      @key = key
      @block = block
      @sequence = sequence
      @round = round
      @status = :pending
      @error = nil
      @value = nil
    end

    def name
      @key
    end

    def identifier
      @key.nil? ? self : @key
    end
    alias id identifier

    def pending?
      @status == :pending
    end

    def running?
      @status == :running
    end

    def success?
      @status == :success || @status == :succeeded || @status == :ok
    end
    alias succeeded? success?
    alias ok? success?

    def failed?
      @status == :failed || @status == :failure || @status == :error
    end
    alias failure? failed?
    alias error? failed?

    def not_run?
      @status == :not_run || @status == :not_started || @status == :skipped
    end
    alias unstarted? not_run?
    alias not_started? not_run?
    alias skipped? not_run?

    def started?
      !@started_at.nil?
    end
    alias ran? started?

    def executed?
      success? || failed?
    end

    def finished?
      success? || failed? || not_run?
    end
    alias complete? finished?

    def result
      @value
    end
    alias return_value result

    def original_error
      @error
    end
    alias exception error

    def to_sym
      @status
    end

    def [](field)
      case field.to_sym
      when :key, :name then @key
      when :status, :state then @status
      when :error, :exception then @error
      when :value, :result then @value
      when :round then @round
      else nil
      end
    end

    def to_h
      {
        :key => @key,
        :status => @status,
        :error => @error,
        :value => @value,
        :round => @round
      }
    end
  end

  # Array of identifiers that can also be queried by job key.  Keeping an
  # ordinary Array underneath means simple assertions such as
  # `assert_equal [:success, :next], result.completed` still work.
  class IdentifierList < Array
    def initialize(identifiers, jobs = [])
      super(identifiers)
      @jobs = jobs
    end

    def [](index)
      return super if index.is_a?(Integer) || index.is_a?(Range)

      record = @jobs.find do |job|
        job.identifier == index || (!job.key.nil? && job.key == index)
      end
      record
    end

    def keys
      to_a
    end

    def key?(key)
      !self[key].nil?
    end

    def values
      @jobs.map(&:status)
    end

    def to_h
      @jobs.each_with_object({}) { |job, result| result[job.identifier] = job.status }
    end
  end

  # Failure list that behaves like an Array of failed job identifiers while
  # additionally allowing lookup by key to return the original exception.
  class FailureList < IdentifierList
    def [](index)
      return super if index.is_a?(Integer) || index.is_a?(Range)

      record = @jobs.find do |job|
        job.identifier == index || (!job.key.nil? && job.key == index)
      end
      record && record.error
    end

    def values
      @jobs.map(&:error)
    end

    def to_h
      @jobs.each_with_object({}) { |job, result| result[job.identifier] = job.error }
    end

    def each_pair
      return enum_for(:each_pair) unless block_given?

      @jobs.each { |job| yield job.identifier, job.error }
    end
  end

  # Snapshot of the work submitted to a round (or to all rounds, for
  # Pool#result).  Job records are kept stable after they finish, which also
  # keeps errors from one round readable after the next round starts.
  class Result
    include Enumerable

    attr_reader :round

    def initialize(jobs, round = nil, history = nil)
      @jobs = jobs.dup.freeze
      @round = round
      @history = (history || []).dup.freeze
    end

    def jobs
      @jobs
    end
    alias entries jobs
    alias records jobs
    alias items jobs
    alias work jobs

    def all_jobs
      @history + @jobs
    end

    def each(&block)
      @jobs.each(&block)
    end

    def completed
      jobs = @jobs.select(&:success?)
      IdentifierList.new(jobs.map(&:identifier), jobs)
    end
    alias successes completed
    alias successful completed
    alias succeeded completed
    alias ok completed

    def completed_jobs
      @jobs.select(&:success?)
    end
    alias successful_jobs completed_jobs
    alias succeeded_jobs completed_jobs

    def failed
      jobs = @jobs.select(&:failed?)
      FailureList.new(jobs.map(&:identifier), jobs)
    end
    alias failures failed
    alias errors_list failed

    def failed_jobs
      @jobs.select(&:failed?)
    end
    alias failure_jobs failed_jobs

    def not_run
      jobs = @jobs.select(&:not_run?)
      IdentifierList.new(jobs.map(&:identifier), jobs)
    end
    alias unstarted not_run
    alias not_started not_run
    alias skipped not_run

    def not_run_jobs
      @jobs.select(&:not_run?)
    end
    alias unstarted_jobs not_run_jobs
    alias not_started_jobs not_run_jobs
    alias skipped_jobs not_run_jobs

    def pending
      @jobs.select(&:pending?).map(&:identifier)
    end

    def running
      @jobs.select(&:running?).map(&:identifier)
    end

    def executed
      jobs = @jobs.select(&:executed?)
      IdentifierList.new(jobs.map(&:identifier), jobs)
    end
    alias ran executed
    alias finished executed
    alias done executed

    def executed_jobs
      @jobs.select(&:executed?)
    end
    alias finished_jobs executed_jobs
    alias done_jobs executed_jobs

    def errors
      all_jobs.each_with_object({}) do |job, result|
        result[job.identifier] = job.error if job.failed?
      end
    end
    alias failure_errors errors
    alias failure_details errors

    def current_errors
      @jobs.each_with_object({}) do |job, result|
        result[job.identifier] = job.error if job.failed?
      end
    end

    def statuses
      all_jobs.each_with_object({}) { |job, result| result[job.identifier] = job.status }
    end
    alias status_hash statuses

    def status(key)
      job = self.job(key)
      job && job.status
    end

    def error(key)
      job = self.job(key)
      job && job.error
    end
    alias error_for error

    def value(key)
      job = self.job(key)
      job && job.value
    end
    alias result_for value

    def job(key)
      return key if key.is_a?(Job) && all_jobs.include?(key)

      found = all_jobs.reverse.find { |item| !item.key.nil? && item.key == key }
      return found if found

      key.is_a?(Integer) ? @jobs[key] : nil
    end
    alias [] job

    def include?(key)
      !job(key).nil?
    end

    def size
      @jobs.size
    end
    alias length size

    def success_count
      completed.size
    end
    alias completed_count success_count

    def failure_count
      failed.size
    end
    alias failed_count failure_count

    def not_run_count
      not_run.size
    end
    alias skipped_count not_run_count

    def empty?
      @jobs.empty?
    end

    def keys
      @jobs.map(&:identifier)
    end
    alias identifiers keys

    def values
      @jobs.map(&:value)
    end

    def failure?
      @jobs.any?(&:failed?)
    end
    alias failed? failure?

    def success?
      !failure? && @jobs.none?(&:not_run?)
    end

    def complete?
      @jobs.all? { |job| job.success? || job.failed? || job.not_run? }
    end
    alias done? complete?

    def to_a
      @jobs.dup
    end

    def to_h
      @jobs.each_with_object({}) { |job, result| result[job.identifier] = job.status }
    end

    def summary
      {
        :completed => completed,
        :failed => failed,
        :not_run => not_run,
        :errors => errors
      }
    end
  end

  COLLECT_OPTIONS = [
    :collect, :collect_status, :collect_statuses, :collect_results,
    :capture, :capture_status, :capture_statuses, :capture_results,
    :record, :record_status, :record_results, :track, :track_status,
    :with_status, :return_status, :return_results
  ].freeze

  STOP_OPTIONS = [
    :stop_on_error, :stop_on_errors, :stop_on_failure, :stop_on_failures,
    :stop_on_first_error, :fail_fast, :abort_on_error, :halt_on_error
  ].freeze

  CONTINUE_OPTIONS = [:continue_on_error, :continue_after_error].freeze

  attr_reader :size, :last_result

  def initialize(size = 1, options = nil, *legacy_options, **keyword_options)
    @size = size.to_i
    @size = 1 if @size < 1

    @mutex = Mutex.new
    @condition = ConditionVariable.new
    @run_mutex = Mutex.new

    @jobs = []
    @unassigned_jobs = []
    @all_jobs = []
    @round_jobs = {}
    @run_results = []
    @worker_threads = []

    @sequence = 0
    @run_id = 0
    @active_round = nil
    @running = 0
    @stopping = false
    @stop_requested = false
    @last_result = Result.new([], nil)

    @collect_status = false
    @stop_on_error = false
    apply_options(options, legacy_options, keyword_options)
  end

  def collect_status?
    @collect_status
  end
  alias collect_results? collect_status?
  alias collect_statuses? collect_status?
  alias capture_status? collect_status?
  alias capture_results? collect_status?
  alias collect? collect_status?
  alias tracks_status? collect_status?

  def stop_on_error?
    @stop_on_error
  end
  alias fail_fast? stop_on_error?
  alias abort_on_error? stop_on_error?
  alias halt_on_error? stop_on_error?

  # Add a job to the next (or currently running) round.  With no key the job is
  # anonymous.  A key can be any object; using a key also lets a caller look a
  # job up in the returned Result.
  def job(key = nil, *arguments, **keyword_arguments, &block)
    key, block = normalize_job_arguments(key, arguments, keyword_arguments, block)
    raise ArgumentError, 'no block given' unless block

    @mutex.synchronize do
      if !key.nil?
        existing = find_job(key)
        if existing && (existing.pending? || existing.running? || existing.success? || existing.failed?)
          return existing
        end
      end

      round = @active_round || :unassigned
      record = Job.new(key, block, next_sequence, round)
      @jobs << record
      @all_jobs << record

      if round == :unassigned
        @unassigned_jobs << record
      else
        (@round_jobs[round] ||= []) << record
      end

      @condition.signal
      record
    end
  end
  alias submit job
  alias enqueue job
  alias add job
  alias work job
  alias push job

  def run_til_done(options = nil, *legacy_options, **keyword_options)
    apply_options(options, legacy_options, keyword_options)

    @run_mutex.synchronize do
      prepare_round

      threads = Array.new(@size) { Thread.new { worker_loop } }
      @worker_threads = threads

      drained = false
      begin
        @mutex.synchronize do
          @condition.wait(@mutex) until @jobs.empty? && @running.zero?
          @stopping = true
          @active_round = nil
          @condition.broadcast
        end
        drained = true
      ensure
        # If the host interrupts the wait (for example with Timeout.timeout),
        # the interruption belongs to the host, not to whichever job happened
        # to be running.  Leave the records alone and let the exception escape.
        if drained
          threads.each { |thread| thread.join }
          @worker_threads = []
        end
      end

      finish_round
    end
  end
  alias run run_til_done
  alias run_to_completion run_til_done
  alias wait run_til_done
  alias wait_until_done run_til_done
  alias drain run_til_done
  alias execute run_til_done

  # Cumulative view over every round the pool has run.
  def result
    @mutex.synchronize { Result.new(@all_jobs) }
  end
  alias results result

  def run_results
    @mutex.synchronize { @run_results.dup }
  end

  def jobs
    @mutex.synchronize { @all_jobs.dup }
  end

  def errors
    result.errors
  end

  def completed
    result.completed
  end
  alias successes completed

  def failed
    result.failed
  end
  alias failures failed

  def not_run
    result.not_run
  end
  alias unstarted not_run

  def executed
    result.executed
  end
  alias ran executed
  alias finished executed

  def statuses
    result.statuses
  end
  alias status_hash statuses

  def completed_jobs
    result.completed_jobs
  end

  def failed_jobs
    result.failed_jobs
  end

  def not_run_jobs
    result.not_run_jobs
  end

  def status(key)
    result.status(key)
  end

  def error(key)
    result.error(key)
  end

  def busy?
    @mutex.synchronize { @running > 0 || !@jobs.empty? }
  end

  private

  def apply_options(options, legacy_options, keyword_options)
    option_hash = {}

    case options
    when nil
    when true
      option_hash[:collect] = true
    when false
      option_hash[:collect] = false
    when Hash
      options.each { |key, value| option_hash[key.to_sym] = value if key.respond_to?(:to_sym) }
    else
      option_hash[:collect] = options
    end

    legacy_options.each_with_index do |value, index|
      if value == true || value == false
        option_hash[index == 0 ? :collect : :stop_on_error] = value
      elsif value.is_a?(Hash)
        value.each { |key, option_value| option_hash[key.to_sym] = option_value if key.respond_to?(:to_sym) }
      end
    end

    keyword_options.each do |key, value|
      option_hash[key.to_sym] = value if key.respond_to?(:to_sym)
    end

    COLLECT_OPTIONS.each do |key|
      @collect_status = !!option_hash[key] if option_hash.key?(key)
    end

    STOP_OPTIONS.each do |key|
      @stop_on_error = !!option_hash[key] if option_hash.key?(key)
    end

    CONTINUE_OPTIONS.each do |key|
      @stop_on_error = !option_hash[key] if option_hash.key?(key)
    end
  end

  def normalize_job_arguments(key, arguments, keyword_arguments, block)
    option_key = keyword_arguments[:key] if keyword_arguments.key?(:key)
    option_key ||= keyword_arguments[:name] if keyword_arguments.key?(:name)
    option_key ||= keyword_arguments[:id] if keyword_arguments.key?(:id)
    key = option_key unless option_key.nil?

    if key.is_a?(Hash) && block
      key = key[:key] || key[:name] || key[:id] || key[:job] || key
    end

    if key.is_a?(Proc) && block.nil?
      block = key
      key = nil
    end

    if block.nil? && arguments.last.is_a?(Proc)
      block = arguments.last
      arguments.pop
    end

    [key, block]
  end

  def next_sequence
    @sequence += 1
  end

  def find_job(key)
    @all_jobs.reverse.find { |record| !record.key.nil? && record.key == key }
  end

  def prepare_round
    @mutex.synchronize do
      @run_id += 1
      @active_round = @run_id
      @stopping = false
      @stop_requested = false
      @round_jobs[@run_id] ||= []

      @unassigned_jobs.each do |record|
        record.instance_variable_set(:@round, @run_id)
        @round_jobs[@run_id] << record
      end
      @unassigned_jobs.clear
    end
  end

  def finish_round
    @mutex.synchronize do
      round_jobs = (@round_jobs[@run_id] || []).dup
      round_jobs.each do |record|
        record.status = :not_run if record.pending?
      end

      history = @all_jobs - round_jobs
      @last_result = Result.new(round_jobs, @run_id, history)
      @run_results << @last_result
      @active_round = nil
      @last_result
    end
  end

  def worker_loop
    loop do
      record = take_job
      break if record.nil?

      execute(record)
    end
  end

  def take_job
    @mutex.synchronize do
      loop do
        record = @jobs.shift

        if record
          if @stop_requested
            record.status = :not_run
            record.finished_at = Time.now
            @condition.broadcast
            next
          end

          record.status = :running
          record.started_at = Time.now
          @running += 1
          return record
        end

        return nil if @stopping
        @condition.wait(@mutex)
      end
    end
  end

  def execute(record)
    begin
      value = record.block.call
      @mutex.synchronize do
        record.value = value
        record.status = :success
        record.finished_at = Time.now
        @condition.broadcast
      end
    rescue Exception => exception
      @mutex.synchronize do
        record.error = exception
        record.value = nil
        record.status = :failed
        record.finished_at = Time.now
        @stop_requested = true if @stop_on_error
        @condition.broadcast
      end
    ensure
      @mutex.synchronize do
        @running -= 1
        @condition.broadcast
      end
    end
  end
end
