class Net::HTTP::Persistent::Pool < ConnectionPool # :nodoc:

  ##
  # Tracks the lifecycle of one generation of connections in the pool.

  class Generation # :nodoc:

    attr_reader :id

    def initialize id
      @id            = id
      @retired       = false
      @shutdown      = false
      @release_block = nil
    end

    def active?
      not @retired
    end

    def generation
      @id
    end
    alias_method :number, :generation

    def retire(&block)
      @release_block = block if block
      @retired       = true

      self
    end

    def retired?
      @retired
    end

    def shutdown(&block)
      @shutdown = true
      retire(&block)
    end

    def shutdown?
      @shutdown
    end

    def release connection
      return if connection.respond_to?(:closed?) and connection.closed?

      if @release_block then
        @release_block.call connection
      elsif connection.respond_to? :finish then
        connection.finish
      elsif connection.respond_to? :close then
        connection.close
      end
    end

    def to_i
      @id
    end

  end

  attr_reader :available # :nodoc:
  attr_reader :current_generation # :nodoc:
  attr_reader :generations # :nodoc:
  attr_reader :key # :nodoc:

  def initialize(options = {}, &block)
    super(**options, &block)

    @available = Net::HTTP::Persistent::TimedStackMulti.new(@size, &block)
    @key = "current-#{@available.object_id}"

    @mutex              = Thread::Mutex.new
    @generations        = [Generation.new(0)]
    @current_generation = @generations.first
    @next_generation    = 0
    @shutdown           = false
  end

  ##
  # The numeric identifier of the current generation.

  def generation
    @current_generation.id
  end

  ##
  # All generations that have begun retiring.

  def retired_generations
    @mutex.synchronize do
      @generations.select(&:retired?)
    end
  end

  def shutdown?
    @mutex.synchronize { @shutdown }
  end

  def checkin net_http_args
    if net_http_args.is_a?(Hash) && net_http_args.size == 1 && net_http_args[:force]
      # ConnectionPool 2.4+ calls `checkin(force: true)` after fork.
      # When this happens, we should remove all connections from Thread.current
      return checkin_force
    end

    @mutex.synchronize do
      stacks = Thread.current[@key]
      stack  = stacks && stacks[net_http_args]

      raise ConnectionPool::Error, 'no connections are checked out' if
        stack.nil? or stack.empty?

      connection, generation = stack.pop

      if stack.empty?
        stacks.delete net_http_args
        Thread.current[@key] = nil if stacks.empty?
      end

      # A nested checkout returns the same connection.  Only the outermost
      # checkin may release it.
      nested = stack.any? { |entry| entry[0].equal? connection }

      unless nested
        if @shutdown or (generation and generation.retired?)
          discard connection, generation
        else
          @available.push connection, connection_args: net_http_args
        end
      end
    end
    nil
  end

  def checkout net_http_args
    loop do
      generation = nil
      connection = nil
      nested     = false

      @mutex.synchronize do
        raise ConnectionPool::PoolShuttingDownError if @shutdown

        stacks = Thread.current[@key] ||= {}
        stack  = stacks[net_http_args] ||= []
        generation = @current_generation

        if (entry = stack.last) and
           (entry[1].nil? or not entry[1].retired?) then
          connection = entry[0]
          generation = entry[1] || generation
          nested     = true
        end

        if nested
          stack.push [connection, generation]
          return connection
        end
      end

      connection = @available.pop connection_args: net_http_args,
                                   generation: generation

      discard = false

      @mutex.synchronize do
        if @shutdown
          discard = true
        elsif generation.retired?
          discard = true
        else
          connection.pool_generation = generation if
            connection.respond_to? :pool_generation=

          stacks = Thread.current[@key] ||= {}
          stack  = stacks[net_http_args] ||= []
          stack.push [connection, generation]
          return connection
        end
      end

      if discard
        @available.discard
        generation.release connection
        raise ConnectionPool::PoolShuttingDownError if @shutdown
      end
    end
  end

  ##
  # Retires the current generation and makes subsequent checkouts use a new
  # generation.  Idle connections from the retired generation are released
  # immediately.  Borrowed connections remain usable until they are checked
  # in, then they are released instead of entering the new generation.

  def reload *args, &block
    @mutex.synchronize do
      raise ConnectionPool::PoolShuttingDownError if @shutdown

      retired             = @current_generation
      @next_generation   += 1
      @current_generation = Generation.new(@next_generation)
      @generations       << @current_generation

      retired.retire(&block)

      @available.retire_generation(retired) do |connection|
        retired.release connection
      end
    end
    nil
  end
  alias_method :rotate, :reload

  def shutdown &block
    @mutex.synchronize do
      return nil if @shutdown

      @shutdown = true

      @generations.each do |generation|
        generation.shutdown(&block)
      end

      @available.shutdown do |connection|
        generation = connection.pool_generation if
          connection.respond_to? :pool_generation
        generation ||= @current_generation

        generation.release connection
      end
    end
    nil
  end

  private

  def checkin_force
    @mutex.synchronize do
      stacks = Thread.current[@key]

      if stacks then
        stacks.each do |net_http_args, stack|
          seen = {}

          stack.each do |connection, generation|
            next if seen[connection.object_id]

            seen[connection.object_id] = true

            if @shutdown or (generation and generation.retired?)
              discard connection, generation
            else
              @available.push connection, connection_args: net_http_args
            end
          end
        end
      end

      Thread.current[@key] = nil
    end
    nil
  end

  def discard connection, generation
    @available.discard
    generation.release connection if generation
  end

end

require_relative 'timed_stack_multi'
