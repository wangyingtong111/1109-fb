# frozen_string_literal: true

module ActiveInteraction
  # Raised when a filter sub-path patch cannot be applied because one or
  # more addressed paths are missing from the filter tree.
  class FilterPatchError < InvalidFilterError
    # @return [Array<String>] The raw patch paths that could not be resolved.
    attr_reader :missing_paths

    # @param missing_paths [Array<String>]
    # @param details [Array<String>] Human-readable diagnostics.
    def initialize(missing_paths, details = [])
      @missing_paths = Array(missing_paths)
      @details = Array(details)

      message = +"Unable to patch filter sub-path(s): #{@missing_paths.join(', ')}"
      @details.each { |detail| message << "\n  #{detail}" }
      super(message)
    end
  end

  class Filter
    # Applies targeted patches to nested filter trees.
    #
    # A patch addresses a child filter with a dot-separated sub-path such as
    # `groups.count`. Hash filters use their child names as segments. Array
    # filters keep a single element template under the `:'0'` key; the
    # template can be addressed with `0`, `*`, or an empty bracket
    # (`lines[].count`).
    #
    # Trees are deep-copied before patches are applied, so patching an
    # imported or inherited tree never mutates the source interaction or
    # filter objects that were already constructed. Callable defaults are
    # copied by reference and are never invoked while patching.
    #
    # @private
    module Patch
      ARRAY_TEMPLATE_KEY = :'0'
      private_constant :ARRAY_TEMPLATE_KEY

      # A resolved patch path.
      Resolution = Struct.new(:container, :key, :target, :tokens, keyword_init: true)

      # Deep-copy a class-level filters hash and every nested filter.
      #
      # @param filters [Hash{Symbol => Filter}]
      #
      # @return [Hash{Symbol => Filter}]
      def self.copy_tree(filters)
        filters.transform_values { |filter| copy_filter(filter) }
      end

      # Deep-copy a filter and its nested children. Option values (including
      # callable defaults) are duplicated at the hash level but never called.
      #
      # @param filter [Filter]
      #
      # @return [Filter]
      def self.copy_filter(filter)
        copy = filter.dup
        copy.instance_variable_set(:@options, filter.options.dup)
        copy.instance_variable_set(
          :@filters,
          filter.filters.transform_values { |child| copy_filter(child) }
        )
        copy
      end

      # Validate and apply `patches` to `tree` in place. The tree should be a
      # private copy created with {.copy_tree}.
      #
      # @param tree [Hash{Symbol => Filter}]
      # @param patches [Hash{String, Symbol => Hash, Proc}] Paths mapped to
      #   option hashes or DSL redeclarations.
      #
      # @return [Hash{Symbol => Filter}]
      #
      # @raise [FilterPatchError] If any path cannot be resolved or a patch
      #   specification is invalid.
      def self.apply!(tree, patches)
        normalized = normalize_patches(patches)

        missing_paths = []
        details = []
        planned = normalized.map do |path, spec|
          tokens = tokenize(path)
          resolution = resolve(tree, tokens)

          if resolution.nil?
            missing_paths << path.to_s
            details << diagnose(tree, tokens)
            nil
          else
            [path, spec, resolution]
          end
        end

        raise FilterPatchError.new(missing_paths, details) if missing_paths.any?

        planned.each do |path, spec, resolution|
          apply_spec!(path, spec, resolution)
        end

        tree
      end

      # Split a path into lookup segments, accepting dot notation and
      # bracket indices such as `lines[0].count`.
      #
      # @param path [String, Symbol]
      #
      # @return [Array<String>]
      def self.tokenize(path)
        path.to_s.scan(/([^.\[\]]+)(?:\[([^\]]*)\])?/).flat_map do |name, index|
          tokens = [name]
          tokens << index unless index.to_s.empty?
          tokens
        end
      end

      def self.normalize_patches(patches)
        unless patches.is_a?(Hash)
          raise FilterPatchError.new(
            [],
            ['patches must be a Hash mapping sub-paths to option Hashes or blocks']
          )
        end

        patches.each_with_object({}) do |(path, spec), result|
          unless spec.is_a?(Hash) || spec.is_a?(Proc)
            raise FilterPatchError.new(
              [path.to_s],
              ["patch for #{path.inspect} must be an options Hash or a block/Proc"]
            )
          end

          result[path] = spec
        end
      end

      def self.resolve(root, tokens)
        node = root

        tokens.each_with_index do |token, index|
          last = index == tokens.length - 1

          if node.is_a?(Hash)
            key, child = lookup_root_child(node, token)
            return nil if child.nil?

            return Resolution.new(container: node, key: key, target: child, tokens: tokens) if last

            node = child
          elsif node.is_a?(ArrayFilter)
            template = node.filters[ARRAY_TEMPLATE_KEY]
            return nil if template.nil?

            if array_marker?(token)
              return Resolution.new(
                container: node,
                key: ARRAY_TEMPLATE_KEY,
                target: template,
                tokens: tokens
              ) if last

              node = template
            else
              key, child = lookup_filter_child(template, token)
              return nil if child.nil?

              return Resolution.new(container: template, key: key, target: child, tokens: tokens) if last

              node = child
            end
          else
            key, child = lookup_filter_child(node, token)
            return nil if child.nil?

            return Resolution.new(container: node, key: key, target: child, tokens: tokens) if last

            node = child
          end
        end

        nil
      end

      def self.lookup_root_child(filters, token)
        key = token.to_sym
        child = filters[key]
        return [key, child] if child

        child = filters[token]
        return [token, child] if child

        [nil, nil]
      end

      def self.lookup_filter_child(filter, token)
        filters = filter.filters

        key = token.to_sym
        child = filters[key]
        return [key, child] if child

        child = filters[token]
        return [token, child] if child

        [nil, nil]
      end

      def self.array_marker?(token)
        token == ARRAY_TEMPLATE_KEY.to_s || token == '*' || token.match?(/\A\d+\z/)
      end

      def self.diagnose(root, tokens)
        node = root
        walked = []

        tokens.each do |token|
          descended = descend(node, token)
          break if descended.nil?

          walked << token
          node = descended
        end

        missing = tokens[walked.length]
        location = walked.empty? ? 'root filters' : walked.join('.')
        available = available_children(node)

        if missing.nil?
          "path #{tokens.join('.')} resolved but could not be patched"
        else
          "segment #{missing.inspect} not found under #{location}; " \
            "available child filters: #{available.inspect}"
        end
      end

      def self.descend(node, token)
        if node.is_a?(Hash)
          _, child = lookup_root_child(node, token)
          child
        elsif node.is_a?(ArrayFilter)
          template = node.filters[ARRAY_TEMPLATE_KEY]
          return nil if template.nil?

          return template if array_marker?(token)

          _, child = lookup_filter_child(template, token)
          child
        else
          _, child = lookup_filter_child(node, token)
          child
        end
      end

      def self.available_children(node)
        if node.is_a?(Hash)
          node.keys
        elsif node.is_a?(ArrayFilter)
          template = node.filters[ARRAY_TEMPLATE_KEY]
          template ? template.filters.keys : node.filters.keys
        elsif node.respond_to?(:filters)
          node.filters.keys
        else
          []
        end
      end

      def self.apply_spec!(path, spec, resolution)
        case spec
        when Hash
          apply_options!(resolution.target, spec)
        when Proc
          apply_block!(path, resolution, spec)
        else
          raise FilterPatchError.new([path.to_s], ['unsupported patch specification'])
        end
      end

      def self.apply_options!(filter, options)
        options.each do |key, value|
          key = key.to_sym

          if key == :required
            if value
              # Required filters are exactly those without a :default option.
              filter.options.delete(:default)
            elsif !filter.options.key?(:default)
              filter.options[:default] = nil
            end
          else
            filter.options[key] = value
          end
        end
      end

      def self.apply_block!(path, resolution, block)
        container = resolution.container
        old_target = resolution.target

        if container.is_a?(Hash)
          raise FilterPatchError.new(
            [path.to_s],
            ['block patches target a nested sub-path (for example "groups.count"); ' \
             'to replace a top-level filter, declare it with the normal filter DSL']
          )
        end

        container.instance_eval(&block)

        new_target = container.filters[resolution.key]
        if new_target.equal?(old_target)
          raise FilterPatchError.new(
            [path.to_s],
            "block patch must redeclare the leaf at #{path} (for example `#{leaf_name(path)}`)"
          )
        end

        # A targeted redeclaration should not silently drop documentation
        # written for the field being tightened. Sibling descriptions are
        # untouched because only the resolved slot was replaced.
        if new_target.is_a?(Filter) && new_target.options[:desc].nil? && old_target.options[:desc]
          new_target.options[:desc] = old_target.options[:desc]
        end
      end

      def self.leaf_name(path)
        tokenize(path).last
      end
    end
  end
end
