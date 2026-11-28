require "digest"
require "json"

module Interactor
  # Public: A saved, resumable position in an Interactor::Organizer.
  #
  # A checkpoint records the business context after one or more confirmed
  # organizer steps, the input values that produced it, and a digest of the
  # organizer definition. It can be kept in memory or serialized with
  # Checkpoint#dump, Marshal.dump or JSON.
  class Checkpoint
    attr_reader :organizer, :organizer_name, :input, :data, :step,
      :organized_names, :token, :label
    attr_accessor :version, :completed, :status, :input_keys

    # Public: Build a checkpoint for an organizer invocation.
    #
    # This is used by Interactor::Organizer and is not normally called
    # directly by application code.
    def initialize(organizer:, version:, completed:, status:, input:, data:,
      step: nil, organized_names: nil, input_keys: nil, label: nil,
      token: nil, called_instances: nil, organizer_name: nil)
      @organizer = organizer
      @organizer_name = organizer_name || (organizer.is_a?(Class) ? (organizer.name || organizer.to_s) : organizer.to_s)
      @version = version
      @completed = Integer(completed)
      @status = status.to_sym
      @input = Checkpoint.deep_copy(Checkpoint.symbolize_keys(input || {}))
      @data = Checkpoint.deep_copy(Checkpoint.symbolize_keys(data || {}))
      @step = step
      @organized_names = Array(organized_names).map(&:to_s)
      @input_keys = Array(input_keys).map(&:to_sym)
      @label = label
      @called_instances = called_instances || []
      @token = token || calculate_token
    end

    # Public: The number of confirmed steps represented by the checkpoint.
    def completed_count
      completed
    end
    alias completed_steps completed_count
    alias completed_index completed_count
    alias next_index completed_count

    # Public: Signature used to verify that the checkpoint was not modified.
    def signature
      token
    end
    alias digest signature
    alias checksum signature

    # Public: Whether the saved step was explicitly confirmed.
    def confirmed?
      status == :confirmed
    end
    alias confirmed confirmed?

    # Public: Whether a step was begun but not explicitly confirmed.
    def started?
      !confirmed?
    end

    # Public: The context restored from the checkpoint.
    def context
      Interactor::Context.new(Checkpoint.deep_copy(data))
    end

    # Public: The name of the next step to run, if any.
    def next_step
      step
    end

    # Public: Resume this checkpoint.
    #
    # context - Optional input overrides. Inputs that formed the checkpointed
    #           result are checked before any remaining step is run.
    #
    # Returns an Interactor::Context. Rejected checkpoints produce a failed
    # context with #checkpoint_error set.
    def resume(context = {}, **options)
      checkpoint_organizer.resume(self, context, **options)
    end
    alias restore resume
    alias resume_from resume

    # Public: Resume this checkpoint and raise on rejection or step failure.
    def resume!(context = {}, **options)
      checkpoint_organizer.resume!(self, context, **options)
    end
    alias restore! resume!

    # Public: Return a clear rejection reason, or nil when the checkpoint can
    # be resumed by organizer with input.
    def rejection_reason(organizer = checkpoint_organizer, input = {})
      if organizer.is_a?(Hash) && input == {}
        input = organizer
        organizer = checkpoint_organizer
      end

      candidate = organizer.is_a?(Class) ? organizer : checkpoint_organizer

      candidate_name = candidate.is_a?(Class) ? (candidate.name || candidate.to_s) : candidate.to_s
      return :organizer_mismatch unless organizer_name == candidate_name
      return :version_mismatch unless version == Organizer.version_of(candidate)
      return :version_mismatch unless organized_names == Organizer.organized_names_of(candidate)
      return :unconfirmed unless confirmed?
      return :invalid_checkpoint if completed.negative? || completed > candidate.organized.length
      return :tampered unless token == calculate_token
      return :input_mismatch if input_mismatch?(candidate, input)

      nil
    end

    # Public: Whether the checkpoint can be resumed with the given organizer
    # and input.
    def valid?(organizer = checkpoint_organizer, input = {})
      rejection_reason(organizer, input).nil?
    end

    # Public: Merge the checkpointed business state into context. Values that
    # the caller supplied on resume win, which keeps caller-owned collections
    # mutable.
    def restore_into(context)
      existing = context.to_h
      data.each do |key, value|
        context[key] = Checkpoint.deep_copy(value) unless existing.key?(key)
      end

      if context.respond_to?(:_called) && context._called.empty? && @called_instances.any?
        @called_instances.each { |instance| context.called!(instance) }
      end

      context
    end

    # Public: A plain Hash representation suitable for storage.
    def to_h
      {
        organizer: organizer_name,
        version: version,
        completed: completed,
        status: status,
        input: Checkpoint.deep_copy(input),
        data: Checkpoint.deep_copy(data),
        step: step,
        organized: organized_names,
        input_keys: input_keys,
        label: label,
        token: token
      }
    end

    # Public: Serialize the checkpoint.
    def dump
      Marshal.dump(self)
    end

    def marshal_dump
      to_h
    end

    def marshal_load(hash)
      hash = hash.each_with_object({}) { |(key, value), result| result[key.to_sym] = value }
      organizer = Checkpoint.constantize(hash[:organizer])
      initialize(
        organizer: organizer || hash[:organizer],
        organizer_name: hash[:organizer],
        version: hash[:version],
        completed: hash[:completed],
        status: hash[:status],
        input: hash[:input] || {},
        data: hash[:data] || {},
        step: hash[:step],
        organized_names: hash[:organized] || hash[:organized_names],
        input_keys: hash[:input_keys],
        label: hash[:label],
        token: hash[:token]
      )
    end

    def to_json(*args)
      JSON.generate(to_h, *args)
    end

    # Public: Build a checkpoint from a plain Hash.
    def self.from_h(hash, organizer = nil)
      hash = hash.each_with_object({}) { |(key, value), result| result[key.to_sym] = value }
      organizer ||= constantize(hash[:organizer])
      new(
        organizer: organizer,
        organizer_name: hash[:organizer],
        version: hash[:version],
        completed: hash[:completed],
        status: hash[:status],
        input: hash[:input] || {},
        data: hash[:data] || {},
        step: hash[:step],
        organized_names: hash[:organized] || hash[:organized_names],
        input_keys: hash[:input_keys],
        label: hash[:label],
        token: hash[:token]
      )
    end

    # Public: Restore a checkpoint previously produced by #dump or Marshal.
    def self.load(payload, organizer = nil)
      return payload if payload.is_a?(Checkpoint)

      value = if payload.is_a?(Hash)
        payload
      elsif payload.to_s.lstrip.start_with?("{")
        JSON.parse(payload.to_s)
      else
        Marshal.load(payload)
      end

      value.is_a?(Checkpoint) ? value : from_h(value, organizer)
    rescue StandardError => e
      raise InvalidCheckpoint, "cannot load checkpoint: #{e.message}"
    end

    def self.dump(checkpoint)
      checkpoint.dump
    end

    # Internal: Accept a Checkpoint, Hash or serialized checkpoint.
    def self.coerce(value, organizer = nil)
      return value if value.is_a?(Checkpoint)

      if value.is_a?(Hash) || value.is_a?(String)
        load(value, organizer)
      else
        raise InvalidCheckpoint, "not a checkpoint: #{value.inspect}"
      end
    end

    # Internal: Whether a value looks like a checkpoint rather than a business
    # context value.
    def self.checkpoint_like?(value)
      value.is_a?(Checkpoint) ||
        value.is_a?(Hash) && (value[:__checkpoint__] || value["__checkpoint__"] || value[:organizer] || value["organizer"])
    end

    # Internal: Deep copy common mutable values without requiring every
    # business object to be marshalable.
    def self.deep_copy(value)
      case value
      when Hash
        value.each_with_object({}) { |(key, item), copy| copy[key] = deep_copy(item) }
      when Array
        value.map { |item| deep_copy(item) }
      when String
        value.dup
      else
        Marshal.load(Marshal.dump(value))
      end
    rescue StandardError
      value
    end

    def self.symbolize_keys(hash)
      hash.each_with_object({}) do |(key, value), result|
        result[key.respond_to?(:to_sym) ? key.to_sym : key] = value
      end
    end

    # Internal: Snapshot caller-provided context values, excluding framework
    # checkpoint metadata.
    def self.snapshot_input(context)
      hash = context.respond_to?(:to_h) ? context.to_h : Hash(context)
      hash.each_with_object({}) do |(key, value), result|
        next if internal_key?(key)

        result[key.to_sym] = deep_copy(value)
      end
    end

    # Internal: Snapshot all business values for restoring later.
    def self.snapshot_data(context)
      hash = context.respond_to?(:to_h) ? context.to_h : Hash(context)
      hash.each_with_object({}) do |(key, value), result|
        next if internal_key?(key)

        result[key.to_sym] = deep_copy(value)
      end
    end

    def self.internal_key?(key)
      name = key.to_s
      name == "checkpoint" ||
        name == "checkpoint_status" ||
        name == "checkpoint_error" ||
        name == "checkpoint_reason" ||
        name.start_with?("_interactor")
    end

    def self.canonical(value)
      case value
      when Hash
        ["hash", value.map { |key, item| [key.to_s, canonical(item)] }.sort_by(&:first)]
      when Array
        ["array", value.map { |item| canonical(item) }]
      when Symbol
        ["symbol", value.to_s]
      when String, Numeric, TrueClass, FalseClass, NilClass
        [value.class.name, value]
      else
        if value.respond_to?(:to_h)
          ["hash", canonical(value.to_h)]
        else
          [value.class.name, value.to_s]
        end
      end
    end

    # Internal: Build the exception for a rejection reason.
    def self.error_for(reason, checkpoint = nil)
      exception = CHECKPOINT_ERRORS.fetch(reason, InvalidCheckpoint)
      exception.new(checkpoint, reason)
    end

    def self.message_for(reason)
      {
        organizer_mismatch: "checkpoint belongs to a different organizer",
        version_mismatch: "organizer version changed since the checkpoint",
        unconfirmed: "previous step was started but not confirmed",
        input_mismatch: "upstream input changed since the checkpoint",
        tampered: "checkpoint contents do not match its signature",
        invalid_checkpoint: "checkpoint is not valid for this organizer"
      }.fetch(reason, "checkpoint cannot be resumed")
    end

    def self.constantize(name)
      name.to_s.split("::").reject(&:empty?).inject(Object) do |namespace, part|
        namespace.const_get(part)
      end
    rescue NameError
      nil
    end

    private

    def checkpoint_organizer
      organizer || Checkpoint.constantize(organizer_name)
    end

    def input_mismatch?(candidate, given)
      given = given.to_h if given.respond_to?(:to_h)
      given ||= {}
      given = given.each_with_object({}) { |(key, value), result| result[key.to_sym] = value }

      keys = if input_keys.any?
        input_keys
      else
        Organizer.checkpoint_inputs_of(candidate).empty? ? input.keys.map(&:to_sym) : Organizer.checkpoint_inputs_of(candidate)
      end

      keys.any? do |key|
        next false unless given.key?(key)
        next false if !input_keys.any? && mutated_after_checkpoint?(key)

        Checkpoint.canonical(given[key]) != Checkpoint.canonical(input[key])
      end
    end

    def mutated_after_checkpoint?(key)
      return false unless input.key?(key)
      return false unless data.key?(key)

      Checkpoint.canonical(input[key]) != Checkpoint.canonical(data[key])
    end

    def calculate_token
      payload = [
        organizer_name,
        version,
        completed,
        status,
        organized_names,
        Checkpoint.canonical(input),
        Checkpoint.canonical(data),
        step
      ]
      Digest::SHA256.hexdigest(payload.inspect)
    end
  end

  class CheckpointError < StandardError
    attr_reader :checkpoint, :reason

    def initialize(checkpoint = nil, reason = nil)
      @checkpoint = checkpoint
      @reason = reason
      super(self.class.default_message)
    end

    def self.default_message
      "checkpoint cannot be resumed"
    end
  end

  class InvalidCheckpoint < CheckpointError
    def self.default_message
      "checkpoint is not valid"
    end
  end

  class CheckpointOrganizerMismatch < InvalidCheckpoint
    def self.default_message
      Checkpoint.message_for(:organizer_mismatch)
    end
  end

  class CheckpointVersionMismatch < InvalidCheckpoint
    def self.default_message
      Checkpoint.message_for(:version_mismatch)
    end
  end

  class CheckpointInputMismatch < InvalidCheckpoint
    def self.default_message
      Checkpoint.message_for(:input_mismatch)
    end
  end

  class CheckpointUnconfirmed < InvalidCheckpoint
    def self.default_message
      Checkpoint.message_for(:unconfirmed)
    end
  end

  class CheckpointTampered < InvalidCheckpoint
    def self.default_message
      Checkpoint.message_for(:tampered)
    end
  end

  Checkpoint::CHECKPOINT_ERRORS = {
    organizer_mismatch: CheckpointOrganizerMismatch,
    version_mismatch: CheckpointVersionMismatch,
    input_mismatch: CheckpointInputMismatch,
    unconfirmed: CheckpointUnconfirmed,
    tampered: CheckpointTampered,
    invalid_checkpoint: InvalidCheckpoint
  }.freeze

  # Convenience aliases for callers that prefer the nested names.
  CheckpointVersionError = CheckpointVersionMismatch
  CheckpointInputError = CheckpointInputMismatch
  CheckpointUnconfirmedError = CheckpointUnconfirmed
end
