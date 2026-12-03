require "active_job/arguments"

module Noticed
  class Coder
    # Rails 8.2+ (globalid 1.4+) raises GlobalID::Locator::RecordNotFound for missing records
    # instead of ActiveRecord::RecordNotFound
    RECORD_NOT_FOUND_ERRORS = [ActiveRecord::RecordNotFound].tap do |errors|
      errors << GlobalID::Locator::RecordNotFound if defined?(GlobalID::Locator::RecordNotFound)
    end.freeze

    # Errors captured individually when partially deserializing params. Each
    # unreadable value keeps its own error, so a record that is truly gone
    # stays distinguishable from an invalid serialized type.
    PARTIAL_DESERIALIZATION_ERRORS = [
      *RECORD_NOT_FOUND_ERRORS,
      ActiveJob::DeserializationError,
      ArgumentError, # Unknown serializer or undecodable argument
      NameError # GlobalID referencing a class that no longer exists
    ].tap do |errors|
      errors << GlobalID::Locator::RecordUnavailable if defined?(GlobalID::Locator::RecordUnavailable)
    end.freeze

    # Placeholder for a single param value that could not be deserialized.
    # Retains the error and the original serialized value so the reference
    # can be inspected or retried later (for example, after a missing record
    # is restored from a backup) without rewriting the archived params.
    class UnreadableValue
      attr_reader :error, :original_value

      def initialize(error, original_value)
        @error = error
        @original_value = original_value
      end

      # Safe display text, matching the message exposed by the whole-params fallback
      def to_s
        error.message
      end

      # Re-attempts deserialization of the original value. Returns the
      # deserialized object when it succeeds, otherwise returns itself.
      def resolve
        Coder.send(:deserialize_argument, original_value)
      rescue *Coder::PARTIAL_DESERIALIZATION_ERRORS
        self
      end
    end

    # Opt-in coder that deserializes each top-level param independently, so a
    # single missing record no longer hides the rest of the params. Use in
    # place of Coder for notification instances that want partial decoding:
    #
    #   serialize :params, coder: Noticed::Coder::Partial
    class Partial
      def self.load(data)
        Coder.load_partial(data)
      end

      def self.dump(data)
        Coder.dump(data)
      end
    end

    def self.load(data)
      return if data.nil?
      deserialize_argument(data)
    rescue *RECORD_NOT_FOUND_ERRORS => error
      {noticed_error: error.message, original_params: data}
    end

    def self.load_partial(data)
      return if data.nil?
      deserialize_argument(data)
    rescue *PARTIAL_DESERIALIZATION_ERRORS => error
      if data.is_a?(Hash)
        deserialize_each(data)
      else
        UnreadableValue.new(error, data)
      end
    end

    def self.dump(data)
      return if data.nil?
      if ActiveJob::Arguments.respond_to?(:serialize_argument, true)
        ActiveJob::Arguments.send(:serialize_argument, data)
      else
        ActiveJob::Arguments.serialize(data)
      end
    end

    def self.deserialize_argument(data)
      ActiveJob::Arguments.send(:deserialize_argument, data)
    end
    private_class_method :deserialize_argument

    def self.deserialize_each(data)
      symbol_keys = data["_aj_symbol_keys"] || data["_aj_ruby2_keywords"] || []
      params = data.each_with_object({}) do |(key, value), result|
        next if key.to_s.start_with?("_aj_")
        deserialized_key = symbol_keys.include?(key.to_s) ? key.to_sym : key
        result[deserialized_key] = begin
          deserialize_argument(value)
        rescue *PARTIAL_DESERIALIZATION_ERRORS => error
          UnreadableValue.new(error, value)
        end
      end
      data["_aj_hash_with_indifferent_access"] ? params.with_indifferent_access : params
    end
    private_class_method :deserialize_each
  end
end
