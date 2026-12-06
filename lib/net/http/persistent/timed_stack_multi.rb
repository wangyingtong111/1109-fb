class Net::HTTP::Persistent::TimedStackMulti < ConnectionPool::TimedStack # :nodoc:

  ##
  # Detects if ConnectionPool 3.0+ is being used (needed for TimedStack subclass compatibility)

  CP_USES_KEYWORD_ARGS = Gem::Version.new(ConnectionPool::VERSION) >= Gem::Version.new('3.0.0') # :nodoc:

  ##
  # Returns a new hash that has arrays for keys
  #
  # Using a class method to limit the bindings referenced by the hash's
  # default_proc

  def self.hash_of_arrays # :nodoc:
    Hash.new { |h,k| h[k] = [] }
  end

  def initialize(size = 0, &block)
    if CP_USES_KEYWORD_ARGS
      super(size: size, &block)
    else
      super(size, &block)
    end

    @enqueued = 0
    @ques = self.class.hash_of_arrays
    @lru = {}
    @key = :"connection_args-#{object_id}"
  end

  def empty?
    (@created - @enqueued) >= @max
  end

  def length
    @max - @created + @enqueued
  end

  private

  def connection_stored? options = {} # :nodoc:
    connection_args = options[:connection_args]
    generation      = options[:generation]

    @ques[connection_args].any? do |connection|
      connection_for_generation? connection, generation
    end
  end

  def fetch_connection options = {} # :nodoc:
    connection_args = options[:connection_args]
    generation      = options[:generation]
    connections     = @ques[connection_args]
    index           = connections.rindex do |connection|
      connection_for_generation? connection, generation
    end

    return unless index

    @enqueued -= 1
    lru_update connection_args
    connections.delete_at index
  end

  def connection_for_generation? connection, generation # :nodoc:
    return true if generation.nil?
    return true unless connection.respond_to? :pool_generation

    connection.pool_generation.nil? || connection.pool_generation == generation
  end

  def lru_update connection_args # :nodoc:
    @lru.delete connection_args
    @lru[connection_args] = true
  end

  public

  def discard # :nodoc:
    @mutex.synchronize do
      @created -= 1 unless @created.zero?
      @resource.broadcast
    end
  end

  def retire_generation generation, &block # :nodoc:
    @mutex.synchronize do
      @ques.each do |connection_args, connections|
        connections.delete_if do |connection|
          next false unless connection_for_generation? connection, generation

          @created -= 1 unless @created.zero?
          @enqueued -= 1 unless @enqueued.zero?
          block.call connection
          true
        end

        unless connections.empty?
          lru_update connection_args
          next
        end

        @ques.delete connection_args
        @lru.delete connection_args
      end

      @resource.broadcast
    end
  end

  private

  def shutdown_connections # :nodoc:
    @ques.each_key do |key|
      super connection_args: key
    end
  end

  def store_connection obj, options = {} # :nodoc:
    @ques[options[:connection_args]].push obj
    @enqueued += 1
  end

  def try_create options = {} # :nodoc:
    connection_args = options[:connection_args]

    if @created >= @max && @enqueued >= 1
      oldest, = @lru.first
      @lru.delete oldest
      connection = @ques[oldest].pop
      connection.close if connection.respond_to?(:close)

      @created -= 1
    end

    if @created < @max
      @created += 1
      lru_update connection_args
      return @create_block.call(connection_args)
    end
  end

end

