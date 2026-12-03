# frozen_string_literal: true

module Representable
  class EnvelopeError < RuntimeError
    attr_reader :path, :reason

    def initialize(message = nil, path: nil, reason: nil)
      super(message)
      @path = path
      @reason = reason
    end
  end

  module Hash
    class Envelope
      DEFAULT_KEY = 'record'
      DEFAULT_VERSION_KEY = 'version'

      Context = Struct.new(:protocol, :key, :version_key, :version, :content, :source, :shape, keyword_init: true) do
        def versioned?
          protocol == :versioned
        end

        def legacy?
          protocol == :legacy
        end

        def content_path
          "$.#{key}"
        end

        def metadata
          {
            protocol: protocol,
            key: key,
            version_key: version_key,
            version: version,
            content_path: content_path,
            shape: shape
          }
        end

        def document(business_hash)
          {version_key => version, key => business_hash}
        end
      end

      attr_reader :key, :version_key, :version, :mode, :require_version

      def initialize(config = nil)
        config = normalize_config(config)
        @key = string_key(config[:key] || config[:wrap] || DEFAULT_KEY)
        @version_key = string_key(config[:version_key] || config[:version_name] || DEFAULT_VERSION_KEY)
        @version = config[:version]
        @mode = (config[:mode] || (config[:legacy] ? :legacy : :auto)).to_sym
        @require_version = config.fetch(:require_version, true)
      end

      def read(data)
        return legacy_context(data) if mode == :legacy
        return read_versioned(data) if envelope?(data)

        legacy_context(data)
      end

      def render(business_hash, context = nil)
        rendered_version = version || context&.version
        if rendered_version.nil?
          raise EnvelopeError.new(
            "Missing envelope version at $.#{version_key}; set version: or read a versioned envelope first",
            path: "$.#{version_key}",
            reason: :missing_version
          )
        end

        Context.new(
          protocol: :versioned,
          key: key,
          version_key: version_key,
          version: rendered_version,
          content: business_hash,
          shape: self.class.shape_of(business_hash)
        ).document(business_hash)
      end

      def self.detect(data, definitions = nil)
        return unless data.is_a?(::Hash)

        version_key = find_version_key(data)
        return unless version_key
        return if definitions && definitions.key?(version_key.to_s)

        envelope_key = find_envelope_key(data, definitions)
        return unless envelope_key

        version = data[version_key]
        content = data[envelope_key]
        return if version.nil? || !content.is_a?(::Hash)

        Context.new(
          protocol: :versioned,
          key: envelope_key.to_s,
          version_key: version_key.to_s,
          version: version,
          content: content,
          source: data,
          shape: shape_of(data)
        )
      end

      def self.shape_of(value)
        case value
        when ::Hash
          value.each_with_object({}) { |(item_key, item_value), result| result[item_key.to_s] = shape_of(item_value) }
        when ::Array
          [value.first ? shape_of(value.first) : nil]
        else
          value.class.name
        end
      end

      private

      def normalize_config(config)
        case config
        when nil, true
          {}
        when false
          {mode: :legacy}
        when String, Symbol
          {key: config}
        when Envelope
          {
            key: config.key,
            version_key: config.version_key,
            version: config.version,
            mode: config.mode,
            require_version: config.require_version
          }
        when ::Hash
          config.dup
        else
          raise ArgumentError, "Invalid envelope configuration: #{config.inspect}"
        end
      end

      def to_h
        {
          key: key,
          version_key: version_key,
          version: version,
          mode: mode,
          require_version: require_version
        }
      end

      def string_key(value)
        value.to_s
      end

      def envelope?(data)
        data.is_a?(::Hash) && data.key?(key) && data[key].is_a?(::Hash)
      end

      def read_versioned(data)
        version_present = data.key?(version_key)
        version = data[version_key]
        if require_version && (!version_present || version.nil?)
          raise EnvelopeError.new(
            "Missing envelope version at $.#{version_key} for envelope key #{key.inspect}",
            path: "$.#{version_key}",
            reason: :missing_version
          )
        end

        if version && @version && version != @version
          raise EnvelopeError.new(
            "Envelope version mismatch at $.#{version_key}: expected #{@version.inspect}, got #{version.inspect}",
            path: "$.#{version_key}",
            reason: :version_mismatch
          )
        end

        context(protocol: :versioned, version: version, content: data[key], source: data)
      end

      def legacy_context(data)
        context(protocol: :legacy, version: nil, content: data, source: data)
      end

      def context(attributes)
        Context.new(
          {
            key: key,
            version_key: version_key,
            shape: self.class.shape_of(attributes[:source] || attributes[:content])
          }.merge(attributes)
        )
      end

      def self.find_version_key(data)
        return 'version' if data.key?('version')
        return :version if data.key?(:version)
        nil
      end

      def self.find_envelope_key(data, definitions)
        if data['record'].is_a?(::Hash)
          return 'record'
        end
        if data[:record].is_a?(::Hash)
          return :record
        end

        version_key = find_version_key(data)
        hash_keys = data.keys.select do |item_key|
          data[item_key].is_a?(::Hash) && item_key != version_key
        end
        matching = hash_keys.find do |item_key|
          definitions && definitions.key?(item_key.to_s) && maps_to_definition?(data[item_key], definitions)
        end
        matching || hash_keys.first
      end

      def self.maps_to_definition?(content, definitions)
        content.keys.any? { |item_key| definitions.key?(item_key.to_s) }
      end
    end

    class EnvelopeBatch
      Result = Struct.new(:index, :ok, :representer, :hash, :envelope, :error, :path, :reason, keyword_init: true)

      def self.preview(document, items_key: 'revisions', &block)
        new(document, items_key: items_key).preview(&block)
      end

      def initialize(document, items_key: 'revisions')
        @document = document
        @items_key = items_key.to_s
      end

      def preview
        items.each_with_index.map do |fragment, index|
          begin
            representer = yield(fragment, index)
            Result.new(
              index: index,
              ok: true,
              representer: representer,
              hash: representer.to_hash,
              envelope: representer.respond_to?(:envelope_context) ? representer.envelope_context&.metadata : nil
            )
          rescue StandardError => error
            Result.new(
              index: index,
              ok: false,
              error: error,
              path: error.respond_to?(:path) && error.path ? error.path : "#{@items_key}[#{index}]",
              reason: error.respond_to?(:reason) && error.reason ? error.reason : :inner_field_error
            )
          end
        end
      end

      private

      def items
        value = @document[@items_key] || @document[@items_key.to_sym]
        unless value.is_a?(::Array)
          raise EnvelopeError.new(
            "Batch revisions must be an array at $.#{@items_key}",
            path: "$.#{@items_key}",
            reason: :missing_revisions
          )
        end

        value
      end
    end
  end
end
