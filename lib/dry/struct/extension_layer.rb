# frozen_string_literal: true

module Dry
  class Struct
    # Keeps the input segments that a contract schema does not declare as
    # versioned extensions.
    #
    # Declared attributes are always validated and coerced through the regular
    # schema path and remain the only values exposed through struct accessors
    # and {Struct#attributes}. Unknown segments are preserved as deep copies so
    # the delivery never shares a mutable container with the caller's input.
    #
    # Hash views are assembled by recursive layering: the canonical (validated)
    # tree is the base and extension fragments only fill paths that the
    # current contract did not declare. A raw extension value can therefore
    # never overwrite an already converted business value (for example
    # `units: '7'` stays `units: 7`).
    #
    # @api public
    module ExtensionLayer
      EMPTY_FRAGMENT = {}.freeze

      module_function

      # Deep-copy plain data so the struct and the original payload never
      # share nested Hash/Array containers. Scalar values are returned as-is.
      def deep_copy(value)
        case value
        when Hash
          value.each_with_object({}) { |(key, item), copy| copy[deep_copy(key)] = deep_copy(item) }
        when Array
          value.map { |item| deep_copy(item) }
        when String
          value.dup
        else
          value
        end
      end

      # @param schema [Dry::Types::Hash::Schema]
      # @return [Hash{Symbol => true}] declared public key names
      def declared_key_index(schema)
        schema.each_with_object({}) do |key, index|
          index[public_key_name(key.name)] = true
          index[key.name.to_sym] = true
        end
      end

      # The key name used in hash output and accessor methods. Optional
      # attributes are declared with a trailing `?` which is not part of the
      # public field name.
      def public_key_name(name)
        name.to_s.chomp("?").to_sym
      end

      def normalize_key(key)
        key.is_a?(String) ? key.to_sym : key
      end

      # Extract the unknown top-level fragment of a raw constructor input.
      #
      # @param input [Hash, Object]
      # @param schema [Dry::Types::Hash::Schema]
      # @return [Hash] deep-copied unknown keys, preserving original key types
      def fragment_for(input, schema)
        return EMPTY_FRAGMENT unless input.is_a?(Hash)

        declared = declared_key_index(schema)
        fragment = {}
        input.each do |key, value|
          next if declared.key?(normalize_key(key))
          fragment[key] = deep_copy(value)
        end
        fragment
      end

      # Attach a freshly extracted fragment to a loaded struct.
      def attach(struct, raw_input:, schema:)
        fragment = fragment_for(raw_input, schema)
        struct.instance_variable_set(:@extension_fragment, fragment)
        struct
      end

      # Attach a fragment that was supplied directly (for example an archived
      # extension tree during replay).
      def attach_fragment(struct, fragment)
        struct.instance_variable_set(:@extension_fragment, deep_copy(fragment || EMPTY_FRAGMENT))
        struct
      end

      # Carry extensions from a source struct onto a copy produced by
      # {Struct#new(changeset)}, additionally preserving unknown keys present
      # in the changeset.
      def attach_copy(struct, source:, changeset:, schema:)
        fragment = deep_copy(source.extension_fragment || EMPTY_FRAGMENT)
        fragment.merge!(fragment_for(changeset, schema)) if changeset.is_a?(Hash)
        struct.instance_variable_set(:@extension_fragment, fragment)
        struct
      end

      # Recursively layer extension data under the canonical validated hash.
      # Canonical values win whenever a path is already declared; extension
      # hashes are merged only into absent or hash-shaped canonical nodes.
      def layer(canonical, extensions)
        return canonical if extensions.nil? || extensions.empty?

        layered = canonical.dup
        extensions.each do |key, extension_value|
          canonical_key = layered.keys.find { |existing| normalize_key(existing) == normalize_key(key) }
          if canonical_key
            canonical_value = layered[canonical_key]
            if canonical_value.is_a?(Hash) && extension_value.is_a?(Hash)
              layered[canonical_key] = layer(canonical_value, extension_value)
            end
          else
            layered[key] = deep_copy(extension_value)
          end
        end
        layered
      end

      # Return a copy of `struct` whose local extension fragment has
      # `local_path` (relative to this struct) replaced with `value`.
      def with_updated_fragment(struct, local_path, value)
        fragment = deep_copy(struct.extension_fragment || EMPTY_FRAGMENT)
        set_path(fragment, local_path, deep_copy(value))
        replacement = struct.class.load(struct.attributes.dup)
        attach_fragment(replacement, fragment)
        replacement
      end

      # Set a value at a path inside a nested hash/array tree, creating
      # intermediate hashes as needed. Path segments may be strings or symbols.
      def set_path(container, path, value)
        segments = path.map { |segment| normalize_key(segment) }
        current = container
        segments[0...-1].each do |segment|
          current[segment] ||= {}
          current = current[segment]
        end
        current[segments.last] = value
        container
      end

      # Dig a value out of a nested hash/array using a path of string/symbol
      # keys and integer indexes.
      def dig(container, path)
        path.reduce(container) do |current, segment|
          case current
          when Hash
            key = normalize_key(segment)
            return nil unless current.key?(key)
            current[key]
          when Array
            index = segment.is_a?(Integer) ? segment : Integer(segment, exception: false)
            return nil if index.nil? || index.negative? || index >= current.length
            current[index]
          else
            return nil
          end
        end
      end
    end
  end
end
