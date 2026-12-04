# frozen_string_literal: true

module Dry
  module Events
    # Event filter
    #
    # A filter cherry-picks probes payload of events.
    # Events not matching the predicates don't fire callbacks.
    #
    # @api private
    class Filter
      NO_MATCH = ::Object.new.freeze

      SOURCE_PAYLOAD = :payload
      SOURCE_PARAMS = :params

      # @!attribute [r] events
      #   @return [Array] A list of lambdas checking payloads
      attr_reader :checks

      # @!attribute [r] source
      #   @return [Symbol] Which payload a filter should check
      attr_reader :source

      # Create a new filter
      #
      # @param [Hash] filter Source filter
      # @param [Symbol] source Filter against the resolved payload or raw params
      #
      # @api private
      def initialize(filter = EMPTY_HASH, source: nil, **options)
        options = options.merge(source: source) unless source.nil?
        query, detected_source = self.class.extract_options(filter, options)

        @source = detected_source
        @checks = build_checks(query)
      end

      # Build a filter from a query and optional subscription options
      #
      # @api private
      def self.build(filter = EMPTY_HASH, options = EMPTY_HASH, keywords = EMPTY_HASH)
        query, source = extract_options(filter, options, keywords)
        new(query, source: source)
      end

      # Return whether this filter checks the resolved event payload
      #
      # @api private
      def payload?
        source == SOURCE_PAYLOAD
      end

      # Test event payload against the checks
      #
      # @param [Hash] payload Event payload
      #
      # @api private
      def call(payload = EMPTY_HASH)
        checks.all? { |check| check.(payload) }
      end

      # Recursively build checks
      #
      # @api private
      def build_checks(filter, checks = EMPTY_ARRAY, keys = EMPTY_ARRAY)
        if filter.is_a?(::Hash)
          filter.reduce(checks) do |cs, (key, value)|
            build_checks(value, cs, [*keys, key])
          end
        else
          [*checks, method(:compare).curry.(keys, predicate(filter))]
        end
      end

      # @api private
      def compare(path, predicate, payload)
        value = path.reduce(payload) do |acc, key|
          if acc.is_a?(::Hash) && acc.key?(key)
            acc[key]
          else
            break NO_MATCH
          end
        end

        predicate.(value)
      end

      # @api private
      def predicate(value)
        case value
        when ::Proc then value
        when ::Array then value.method(:include?)
        else value.method(:==)
        end
      end

      # Extract filtering options while leaving query keys untouched
      #
      # @api private
      def self.extract_options(filter = EMPTY_HASH, options = EMPTY_HASH, keywords = EMPTY_HASH)
        query = filter.is_a?(::Hash) ? filter.dup : filter
        extra_keys = {}
        source = option_source_from(options)
        options = EMPTY_HASH unless options.is_a?(::Hash)

        [options, keywords].each do |hash|
          next unless hash.is_a?(::Hash)

          hash.each do |key, value|
            detected = option_source(key, value)

            if detected
              source = detected
            else
              extra_keys[key] = value
            end
          end
        end

        if query.is_a?(::Hash)
          query.each_key do |key|
            detected = option_source(key, query[key])

            if detected
              source = detected
              query.delete(key)
            end
          end

          query.merge!(extra_keys)
        elsif extra_keys.any?
          raise ::ArgumentError, "filter options cannot be combined with a non-hash filter"
        end

        [query, source || SOURCE_PAYLOAD]
      end

      # @api private
      def self.option_source(key, value)
        key = key.to_sym if key.is_a?(::String)

        case key
        when :filter_by, :filter_on, :filter_source, :filter_mode, :mode, :source,
             :filter_target, :payload_source
          normalize_source(value)
        when :payload, :payload_filter, :filter_payload, :use_payload, :with_payload,
             :resolved, :resolve, :include_defaults, :merge_defaults, :with_defaults, :use_defaults,
             :defaults, :by_payload, :filter_by_payload, :on_payload, :use_resolved_payload
          normalize_boolean(value)
        when :raw, :raw_filter, :filter_raw, :use_raw, :by_params, :filter_by_params,
             :on_params, :use_raw_params
          value == true ? SOURCE_PARAMS : normalize_source(value)
        when :on, :by, :using, :filter
          normalize_source(value)
        end
      end

      # @api private
      def self.option_source_from(value)
        case value
        when ::Symbol, ::String then normalize_source(value)
        when true then SOURCE_PAYLOAD
        when false then SOURCE_PARAMS
        end
      end

      # @api private
      def self.normalize_boolean(value)
        case value
        when true then SOURCE_PAYLOAD
        when false then SOURCE_PARAMS
        else normalize_source(value)
        end
      end

      # @api private
      def self.normalize_source(value)
        case value
        when SOURCE_PAYLOAD, :event, :events, :resolved, :effective, :merged, :defaults,
             :with_defaults, :event_payload, :resolved_payload, :effective_payload,
             :payload_with_defaults
          SOURCE_PAYLOAD
        when SOURCE_PARAMS, :raw, :arguments, :args, :input, :given, :published,
             :publish_payload, :raw_params, :raw_arguments, :publish_params,
             :publish_arguments, :payload_params
          SOURCE_PARAMS
        when true then SOURCE_PAYLOAD
        when false then SOURCE_PARAMS
        when ::String then normalize_source(value.to_sym)
        end
      end
    end
  end
end
