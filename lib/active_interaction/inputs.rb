# frozen_string_literal: true

require 'forwardable'

module ActiveInteraction
  # Holds inputs passed to the interaction.
  class Inputs
    include Enumerable
    extend Forwardable

    # matches inputs like "key(1i)"
    GROUPED_INPUT_PATTERN = /
      \A
      (?<key>.+)         # extracts "key"
      \((?<index>\d+)i\) # extracts "1"
      \z
    /x.freeze
    private_constant :GROUPED_INPUT_PATTERN

    # Carries values that have already been resolved by a producer interaction
    # together with a parallel provenance tree describing how each value was
    # obtained.
    #
    # `values` is keyed by the receiving interaction's filter names and holds
    # processed values (including defaults resolved by the producer). `sources`
    # mirrors the shape of `values`; a leaf set to `true` marks a path that was
    # actually present in the original operator submission. Paths absent from
    # `sources` came from a producer default or a mapping and must not be treated
    # as an explicit edit by the receiver.
    #
    # A plain `Hash` passed to an interaction keeps the historical behavior:
    # every key actually passed is considered a direct input.
    #
    # @private
    class Contract
      # @return [Hash{Symbol => Object}] Resolved values keyed by input name.
      attr_reader :values

      # @return [Hash, Array, true] Provenance tree parallel to {#values}.
      attr_reader :sources

      # @param values [Hash{Symbol => Object}]
      # @param sources [Hash, Array, true]
      def initialize(values = {}, sources = {})
        @values = values.dup
        @sources = sources
      end
    end

    class << self
      # Checking `syscall` is the result of what appears to be a bug in Ruby.
      # https://bugs.ruby-lang.org/issues/15597
      # @private
      def reserved?(name)
        name.to_s.start_with?('_interaction_') ||
          name == :syscall ||
          (
            Base.method_defined?(name) &&
            !Object.method_defined?(name)
          ) ||
          (
            Base.private_method_defined?(name) &&
            !Object.private_method_defined?(name)
          )
      end
    end

    # @private
    def initialize(raw_inputs, base)
      @base = base
      @contract = raw_inputs.is_a?(Contract)
      @normalized_inputs, @sources = normalize(raw_inputs)
      @inputs = base.class.filters.each_with_object({}) do |(name, filter), inputs|
        inputs[name] = process_input(name, filter)

        yield name, inputs[name] if block_given?
      end
    end

    # @private
    def normalized
      @normalized_inputs
    end

    # Provenance tree used by {#given?}. For ordinary hashes every supplied
    # path is marked `true`; for {Contract} inputs only the paths the producer
    # recorded as actually submitted remain marked.
    #
    # @return [Hash, Array, true]
    #
    # @private
    attr_reader :sources

    # Build a {Contract} from the processed values held by these inputs.
    #
    # With no `path` and no `mapping` the whole processed input set is copied
    # into the contract. A `path` (for example `:rows, 0`) descends into a
    # nested hash or array row. A `mapping` renames source paths onto the
    # receiving interaction's field names:
    #
    #   inputs.contract(:rows, 0, mapping: { units: :quantity })
    #   inputs.remap(units: :quantity)
    #
    # Mapped values are the already processed values. Only source paths that
    # were actually present are propagated as given; producer defaults stay
    # computable but are not reported as explicit edits.
    #
    # @param path [Array<Symbol, String, Integer>] Path into the values tree.
    # @param mapping [Hash{Symbol => Symbol, String, Array<Symbol, String, Integer>}, nil]
    #   Target name to source path mappings.
    #
    # @return [Contract] A fresh contract; this object is never mutated.
    def contract(*path, mapping: nil)
      values = @inputs.transform_values(&:value)

      value_node, source_node, value_found, = descend(values, @sources, path)
      return Contract.new({}, {}) unless value_found

      return map_contract(value_node, source_node, mapping) if mapping

      Contract.new(
        value_node.is_a?(Hash) ? value_node.dup : { value: value_node },
        source_node
      )
    end

    # Build a root-level {Contract} with renamed fields.
    #
    # @param mapping [Hash{Symbol => Symbol, String, Array}] Target names to
    #   source field paths.
    #
    # @return [Contract]
    def remap(mapping)
      contract(mapping: mapping)
    end
    alias rename remap

    # Build a {Contract} for composing `other` with no explicit inputs.
    # Same-named fields transfer directly. When the field names differ, a
    # uniquely matching pair of filters (for example a parent `quantity`
    # integer and a child `units` integer) is renamed. Fields the child does
    # not receive are left to its own defaults and validations.
    #
    # @param other [Class] The interaction class that will consume the contract.
    #
    # @return [Contract]
    #
    # @private
    def contract_for(other)
      values = {}
      sources = {}
      parent_filters = @base.class.filters
      child_filters = other.filters

      matched_parent = {}
      matched_child = {}

      child_filters.each_key do |child_name|
        next unless @inputs.key?(child_name)

        carry(values, sources, child_name, child_name)
        matched_parent[child_name] = true
        matched_child[child_name] = true
      end

      parent_name, child_name = unique_rename_pair(
        parent_filters, child_filters, matched_parent, matched_child
      )
      carry(values, sources, parent_name, child_name) if parent_name

      Contract.new(values, sources)
    end

    # Turn the inputs into a Hash.
    #
    # @return [Hash]
    def to_h
      @to_h ||= @inputs.transform_values(&:value).freeze
    end

    def_delegators :to_h,
      :[],
      :dig,
      :each,
      :each_key,
      :each_pair,
      :each_value,
      :empty?,
      :except,
      :fetch,
      :fetch_values,
      :filter,
      :flatten,
      :has_key?,
      :has_value?,
      :include?,
      :inspect,
      :key,
      :key?,
      :keys,
      :length,
      :member?,
      :merge,
      :rassoc,
      :reject,
      :select,
      :size,
      :slice,
      :store,
      :to_a,
      :to_s,
      :value?,
      :values,
      :values_at

    # Returns `true` if the given key was in the hash passed to {.run}.
    # Otherwise returns `false`. Use this to figure out if an input was given,
    # even if it was `nil`. Keys within nested hash filter can also be checked
    # by passing them in series. Arrays can be checked in the same manor as
    # hashes by passing an index.
    #
    # @example
    #   class Example < ActiveInteraction::Base
    #     integer :x, default: nil
    #     def execute; given?(:x) end
    #   end
    #   Example.run!()        # => false
    #   Example.run!(x: nil)  # => true
    #   Example.run!(x: rand) # => true
    #
    # @example Nested checks
    #   class Example < ActiveInteraction::Base
    #     hash :x, default: {} do
    #       integer :y, default: nil
    #     end
    #     array :a, default: [] do
    #       integer
    #     end
    #     def execute; given?(:x, :y) || given?(:a, 2) end
    #   end
    #   Example.run!()               # => false
    #   Example.run!(x: nil)         # => false
    #   Example.run!(x: {})          # => false
    #   Example.run!(x: { y: nil })  # => true
    #   Example.run!(x: { y: rand }) # => true
    #   Example.run!(a: [1, 2])      # => false
    #   Example.run!(a: [1, 2, 3])   # => true
    #
    # @param input [#to_sym]
    #
    # @return [Boolean]
    #
    # rubocop:disable all
    def given?(input, *rest)
      filter_level = @base.class
      source_level = @sources

      [input, *rest].each do |key_or_index|
        if key_or_index.is_a?(Symbol) || key_or_index.is_a?(String)
          key = key_or_index.to_sym
          filter_level = filter_level.filters[key]

          break false if filter_level.nil? || !source_level.is_a?(Hash)
          break false unless source_hash_key?(source_level, key)

          source_level = source_hash_fetch(source_level, key)
        else
          index = key_or_index
          filter_level = filter_level.filters.first&.last

          break false if filter_level.nil? || !source_level.is_a?(Array)
          break false unless index.between?(-source_level.size, source_level.size - 1)

          source_level = source_level[index]
        end
      end && true
    end
    # rubocop:enable all

    private

    # Process a filter from a {Contract} without re-applying the receiving
    # filter's default to a value the producer already resolved. Non-nil
    # values still go through normal casting and error handling.
    def process_input(name, filter)
      value = @normalized_inputs[name]
      if @contract && @normalized_inputs.key?(name) && value.nil?
        Input.new(filter, value: nil)
      else
        filter.process(value, @base)
      end
    end

    def source_hash_key?(source, key)
      source.key?(key) || source.key?(key.to_s)
    end

    def source_hash_fetch(source, key)
      return source[key] if source.key?(key)

      source[key.to_s]
    end

    def carry(values, sources, parent_name, child_name)
      values[child_name] = @inputs[parent_name].value
      sources[child_name] = @sources[parent_name] if source_hash_key?(@sources, parent_name)
    end

    # Finds a single unambiguous rename pair between unmatched parent and child
    # filters with the same filter class. Returns `[parent_name, child_name]` or
    # `nil` when no unique mapping exists.
    def unique_rename_pair(parent_filters, child_filters, matched_parent, matched_child)
      remaining_parent = parent_filters.keys.reject { |name| matched_parent.key?(name) }
      remaining_child = child_filters.keys.reject { |name| matched_child.key?(name) }

      if remaining_parent.size == 1
        parent_name = remaining_parent.first
        matches = remaining_child.select do |child_name|
          child_filters[child_name].class == parent_filters[parent_name].class
        end
        return [parent_name, matches.first] if matches.size == 1
      elsif remaining_child.size == 1
        child_name = remaining_child.first
        matches = remaining_parent.select do |parent_name|
          parent_filters[parent_name].class == child_filters[child_name].class
        end
        return [matches.first, child_name] if matches.size == 1
      end

      nil
    end

    # Descends through `path` in parallel over a values tree and a sources
    # tree. Returns `[value_node, source_node, value_found, source_found]`.
    def descend(values, sources, path)
      value_node = values
      source_node = sources
      value_found = true
      source_found = true

      path.each do |segment|
        value_node, value_segment_found = fetch_tree_node(value_node, segment)
        source_node, source_segment_found = fetch_tree_node(source_node, segment)
        value_found &&= value_segment_found
        source_found &&= source_segment_found

        break unless value_found
      end

      [value_node, source_node, value_found, source_found]
    end

    def fetch_tree_node(node, segment)
      if segment.is_a?(Integer)
        return [nil, false] unless node.is_a?(Array)

        index = segment.negative? ? node.size + segment : segment
        return [nil, false] unless index.between?(0, node.size - 1)

        [node[index], true]
      elsif node.is_a?(Hash)
        key = segment.to_sym
        if node.key?(key)
          [node[key], true]
        elsif node.key?(segment.to_s)
          [node[segment.to_s], true]
        else
          [nil, false]
        end
      else
        [nil, false]
      end
    end

    def map_contract(values, sources, mapping)
      mapped_values = {}
      mapped_sources = {}

      mapping.each do |target, source_path|
        path = source_path.is_a?(Array) ? source_path : [source_path]
        value, source, value_found, source_found = descend(values, sources, path)
        next unless value_found

        target_name = target.to_sym
        mapped_values[target_name] = value
        mapped_sources[target_name] = source if source_found && source
      end

      Contract.new(mapped_values, mapped_sources)
    end

    def normalize(inputs)
      values, source_tree = convert(inputs)

      normalized = values
        .sort
        .each_with_object({}) do |(k, v), h|
          next if self.class.reserved?(k)

          if (group = GROUPED_INPUT_PATTERN.match(k.to_s))
            assign_to_grouped_input!(h, group[:key], group[:index], v)
          else
            h[k.to_sym] = v
          end
        end

      [normalized, normalize_sources(source_tree)]
    end

    def convert(inputs)
      return [inputs.values, inputs.sources] if inputs.is_a?(Contract)
      return [inputs.to_h, inputs.sources] if inputs.is_a?(self.class)

      if inputs.is_a?(Hash)
        stringified = inputs.stringify_keys
        return [stringified, presence_tree(stringified)]
      end

      parameters = 'ActionController::Parameters'
      klass = parameters.safe_constantize
      if klass && inputs.is_a?(klass)
        stringified = inputs.to_unsafe_h.stringify_keys
        return [stringified, presence_tree(stringified)]
      end

      raise ArgumentError, 'inputs must be a hash, ActiveInteraction::Inputs, or ActionController::Parameters'
    end

    # Converts a raw input tree into a provenance tree where every supplied
    # leaf is marked `true`.
    def presence_tree(value)
      case value
      when Hash
        value.each_with_object({}) do |(key, item), tree|
          tree[key.to_s.to_sym] = presence_tree(item)
        end
      when Array
        value.map { |item| presence_tree(item) }
      when GroupedInput
        presence_tree(value.data)
      else
        true
      end
    end

    # Canonicalizes a provenance tree at the top level (reserved and grouped
    # keys) while leaving nested marker trees intact.
    def normalize_sources(tree)
      case tree
      when Hash
        tree.each_with_object({}) do |(key, subtree), normalized|
          key_string = key.to_s
          next if self.class.reserved?(key_string)

          if (group = GROUPED_INPUT_PATTERN.match(key_string))
            normalized[group[:key].to_sym] = true
          else
            normalized[key_string.to_sym] = normalize_sources(subtree)
          end
        end
      when Array
        tree.map { |item| normalize_sources(item) }
      else
        tree
      end
    end

    def assign_to_grouped_input!(inputs, key, index, value)
      key = key.to_sym

      inputs[key] = GroupedInput.new unless inputs[key].is_a?(GroupedInput)
      inputs[key][index] = value
    end
  end

  # A provenance-aware input contract used when composing interactions.
  #
  # @see ActiveInteraction::Inputs::Contract
  Contract = Inputs::Contract
end
