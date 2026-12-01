# frozen_string_literal: true

module Mail
  # Coordinates attachments that draw from the same one-shot stream.
  #
  # A one-shot stream can only be read once and cannot be rewound, reopened,
  # or deep copied. The registry records exactly which attachments consumed
  # that single read, so each of them can reuse the same frozen snapshot for
  # encoding and later retries without touching the exhausted stream again.
  class OneShotBodyRegistry
    def initialize
      @readings = {}
      @mutex = Mutex.new
    end

    # Returns the shared reading state for +source+. A block is only called
    # the first time this exact source object is requested.
    def reading_for(source)
      @mutex.synchronize do
        @readings[source.object_id] ||= {
          :source => source,
          :snapshot => nil,
          :consumers => [],
          :error => nil
        }
      end
    end

    # Materializes +source+ once and shares the result with every consumer.
    # A failed read is recorded without consuming any other attachment: the
    # untouched source remains available for the next retry.
    def materialize(source)
      reading = reading_for(source)
      return reading[:snapshot] if reading[:snapshot]

      @mutex.synchronize do
        return reading[:snapshot] if reading[:snapshot]

        begin
          reading[:snapshot] = read_source(source)
          reading[:error] = nil
          reading[:consumers].each { |consumer| consumer.mark_materialized }
        rescue => error
          reading[:error] = error
          raise
        end
      end

      reading[:snapshot]
    end

    def attach_consumer(source, attachment_body)
      reading = reading_for(source)
      @mutex.synchronize do
        reading[:consumers] << attachment_body unless reading[:consumers].any? { |c| c.equal?(attachment_body) }
      end
    end

    # Generates a message-unique token so attachments that share one source
    # remain individually identifiable across reading cycles and retries.
    def next_token(name)
      @mutex.synchronize do
        @token_sequence = (@token_sequence || 0) + 1
        "#{name}##{@token_sequence}"
      end
    end

    # Audit data describing the current reading cycle. +:read+ lists consumers
    # that already share a materialized snapshot, while +:unread+ lists those
    # still waiting on the same one-shot source.
    def audit(source)
      reading = reading_for(source)
      @mutex.synchronize do
        {
          :source => source,
          :snapshot => reading[:snapshot],
          :read => reading[:consumers].select { |c| c.materialized? }.map(&:token),
          :unread => reading[:consumers].reject { |c| c.materialized? }.map(&:token),
          :error => reading[:error]
        }
      end
    end

    private

    def read_source(source)
      if source.respond_to?(:read)
        source.read
      elsif source.respond_to?(:call)
        source.call
      else
        source.to_s
      end
    end
  end

  # Lazily resolves attachment content while leaving the caller's data alone.
  #
  # Strings are snapshot at assignment time, so a reused template can change
  # its string before another email is encoded without affecting already built
  # attachments. Streams and callables are only read when an attachment is
  # encoded; their bytes are then cached, which makes encoding idempotent and
  # keeps a failed attempt retryable instead of leaving an exhausted object
  # behind.
  class AttachmentBody
    attr_reader :token

    def initialize(source, registry = nil, token = nil)
      @registry = registry
      @token = token || "attachment-body-#{object_id}"
      @one_shot = one_shot?(source)

      if @one_shot
        @source = source
        @snapshot = nil
        registry.attach_consumer(source, self)
      elsif source.respond_to?(:read) || source.respond_to?(:call)
        @source = source
        @snapshot = nil
      else
        @source = nil
        @snapshot = normalize_snapshot(source.to_s.dup)
      end
    end

    # True once this attachment's bytes have been fixed for the current
    # reading cycle.
    def materialized?
      !@snapshot.nil? || @marked_materialized
    end

    def mark_materialized
      @marked_materialized = true
    end

    def to_s
      materialize
      @snapshot
    end

    alias to_str to_s

    def raw_source
      to_s
    end

    def decoded
      to_s
    end

    def encoded(transfer_encoding = nil)
      to_s
    end

    def length
      to_s.length
    end

    alias size length

    def bytesize
      to_s.bytesize
    end

    def ascii_only?
      to_s.ascii_only?
    end

    def empty?
      to_s.empty?
    end

    def valid_encoding?
      to_s.valid_encoding?
    end

    def force_encoding(encoding)
      to_s.force_encoding(encoding)
      self
    end

    def encoding
      to_s.encoding
    end

    def dup
      AttachmentBody.new(to_s.dup)
    end

    def ==(other)
      to_s == other
    end

    def match(regexp)
      to_s.match(regexp)
    end

    def =~(regexp)
      to_s =~ regexp
    end

    def include?(other)
      to_s.include?(other)
    end

    # Describes read versus unread consumers for a shared one-shot source.
    # Attachments backed by ordinary strings or reopenable streams report
    # themselves as independently readable.
    def audit
      if @one_shot
        @registry.audit(@source)
      else
        {
          :source => @source,
          :snapshot => @snapshot,
          :read => materialized? ? [@token] : [],
          :unread => materialized? ? [] : [@token],
          :error => nil
        }
      end
    end

    private

    def materialize
      return if @snapshot

      if @one_shot
        @snapshot = @registry.materialize(@source)
      else
        @snapshot = read_source
      end

      @snapshot = normalize_snapshot(@snapshot)
    end

    def read_source
      if @source.respond_to?(:read)
        read_stream(@source)
      elsif @source.respond_to?(:call)
        value = @source.call
        value.respond_to?(:read) ? read_stream(value) : value.to_s
      else
        @source.to_s
      end
    end

    # Reopenable streams (IO, File, StringIO with rewind) are positioned at
    # their start before the single read that fixes the snapshot. A one-shot
    # stream is handed to the registry without rewinding because it only
    # supports sequential reads. Later encoding or retries reuse the cached
    # snapshot and never touch the source again.
    def read_stream(stream)
      stream.rewind if stream.respond_to?(:rewind)
      stream.read
    end

    def normalize_snapshot(value)
      snapshot = (value || +'').to_s
      snapshot = snapshot.dup if snapshot.frozen?
      snapshot.force_encoding(Encoding::BINARY) unless snapshot.valid_encoding?
      snapshot
    end

    def one_shot?(source)
      source.respond_to?(:read) &&
        !source.respond_to?(:rewind) &&
        !(defined?(File) && source.is_a?(File))
    end
  end
end
