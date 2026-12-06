# frozen_string_literal: true

module Dry
  module AutoInject
    # Captures a single container view for the duration of an object construction.
    #
    # Registries that expose versioned views are looked up through the captured
    # view. Containers that only implement subscript lookup keep working exactly
    # as before.
    class ResolutionContext
      THREAD_KEY = :__dry_auto_inject_resolution_contexts__
      NOT_FOUND = Object.new.freeze

      VIEW_METHODS = %i[
        versioned_view
        version_view
        current_view
        registry_view
        generation_view
        release_view
        published_view
        read_view
        with_view
        with_snapshot
        with_versioned_view
        using_view
        versioned
        at
        at_version
        for_version
        view_for
        snapshot_for
        view_at
        snapshot_at
        at_generation
        for_generation
        versioned_snapshot
        current_snapshot
        current
        published
        view
        snapshot
      ].freeze

      VERSION_METHODS = %i[
        version
        current_version
        version_id
        generation
        current_generation
        generation_id
        registry_version
        release
        current_release
        release_id
        published
        current_revision
        current_epoch
        revision_id
        current
        revision
        epoch
      ].freeze

      INDEX_METHODS = %i[[] resolve fetch lookup].freeze
      VERSION_KEYWORDS = %i[version generation release revision epoch].freeze

      class << self
        def with(container)
          contexts = current_contexts
          context = contexts.reverse.find { |item| item.same_container?(container) }
          owned = context.nil?
          context ||= Context.new(container).tap { |new_context| contexts << new_context }

          context.enter
          yield context
        ensure
          if context
            context.leave

            if owned
              contexts.delete(context)
              Thread.current.thread_variable_set(THREAD_KEY, nil) if contexts.empty?
            end
          end
        end

        def resolve(container, identifier)
          context = current_contexts.reverse.find { |item| item.same_container?(container) }
          return context.resolve(identifier) if context

          Lookup.new(container).resolve(identifier)
        end

        private

        def current_contexts
          contexts = Thread.current.thread_variable_get(THREAD_KEY)
          return contexts if contexts

          Thread.current.thread_variable_set(THREAD_KEY, [])
        end
      end

      class Context
        attr_reader :container

        def initialize(container)
          @container = container
          @depth = 0
        end

        def enter = @depth += 1

        def leave = @depth -= 1

        def resolve(identifier) = lookup.resolve(identifier)

        def same_container?(other) = @container.equal?(other)

        private

        def lookup = @lookup ||= Lookup.new(@container)
      end

      class Lookup
        def initialize(container)
          @container = container
          @mode = nil
          @factory_version = NOT_FOUND
        end

        def resolve(identifier)
          initialize_lookup if @mode.nil?

          case @mode
          when :view
            view_value(identifier)
          when :positional_version
            @container.public_send(@index_method, identifier, @version)
          when :keyword_version
            @container.public_send(@index_method, identifier, @version_keyword => @version)
          when :hash_version
            @container.public_send(@index_method, identifier, {@version_keyword => @version})
          when :block_view
            resolve_block_view(identifier)
          else
            @container[identifier]
          end
        end

        private

        def initialize_lookup
          view = find_view
          if view != NOT_FOUND
            @view = view
            @mode = :view
            return
          end

          if @block_view_method
            @mode = :block_view
            return
          end

          version = find_version
          if indexable?(version)
            @view = version
            @mode = :view
            return
          end

          lookup = version && version_index_lookup(version)

          if lookup
            @mode, @index_method, @version_keyword = lookup.values_at(:mode, :method, :keyword)
            @version = version
          else
            @mode = :plain
          end
        end

        def find_view
          view_factory_names.each do |name|
            next unless @container.respond_to?(name)

            view = call_view_factory(name)
            next if view == NOT_FOUND

            if indexable?(view)
              return view
            elsif !view.nil? && @factory_version == NOT_FOUND
              @factory_version = view
            end
          end

          NOT_FOUND
        end

        def find_version
          unless @factory_version == NOT_FOUND || @factory_version.nil? || [true, false].include?(@factory_version)
            return @factory_version
          end

          version_method_names.each do |name|
            next unless @container.respond_to?(name)

            version = call_no_args(name)
            next if version == NOT_FOUND || version.nil? || [true, false].include?(version)

            return version
          end

          NOT_FOUND
        end

        def view_factory_names
          VIEW_METHODS
        end

        def version_method_names
          VERSION_METHODS
        end

        def call_view_factory(name)
          method = @container.method(name)
          parameters = method.parameters

          if parameters.any? { |type, _| type == :block }
            @block_view_method ||= name
            @block_view_parameters ||= parameters
            NOT_FOUND
          elsif accepts_zero_arguments?(parameters)
            call_method(method)
          elsif (version = find_version) != NOT_FOUND
            call_method_with_version(method, parameters, version)
          else
            NOT_FOUND
          end
        rescue LocalJumpError
          @block_view_method ||= name
          @block_view_parameters = parameters
          NOT_FOUND
        rescue ArgumentError, TypeError
          NOT_FOUND
        end

        def call_no_args(name)
          method = @container.method(name)
          return NOT_FOUND unless accepts_zero_arguments?(method.parameters)

          call_method(method)
        rescue ArgumentError, TypeError, LocalJumpError
          NOT_FOUND
        end

        def call_method(method)
          method.call
        rescue ArgumentError, TypeError
          NOT_FOUND
        end

        def call_method_with_version(method, parameters, version)
          keyword = VERSION_KEYWORDS.find do |name|
            parameters.any? { |type, parameter_name| [:keyreq, :key].include?(type) && parameter_name == name }
          end

          if keyword
            method.call(keyword => version)
          elsif parameters.any? { |type, _| type == :keyrest }
            method.call(version: version)
          else
            method.call(version)
          end
        end

        def version_index_lookup(version)
          INDEX_METHODS.each do |name|
            next unless @container.respond_to?(name)

            parameters = @container.method(name).parameters
            positional = positional_capacity(parameters)

            keyword = VERSION_KEYWORDS.find do |candidate|
              parameters.any? { |type, parameter_name| [:keyreq, :key].include?(type) && parameter_name == candidate }
            end

            if keyword
              return {mode: :keyword_version, method: name, keyword: keyword}
            end

            next unless positional >= 2

            parameter_name = parameters.select { |type, _| [:req, :opt].include?(type) }[1]&.last
            if parameter_name&.to_s&.match?(/opts|options|params|config/)
              return {mode: :hash_version, method: name, keyword: :version}
            end

            return {mode: :positional_version, method: name}
          end

          nil
        end

        def resolve_block_view(identifier)
          return view_value(identifier) if @view

          outcome = NOT_FOUND
          yielded = false
          returned = call_block_view do |view|
            yielded = true
            @view = view
            outcome = view_value(identifier)
          end

          unless yielded
            @view = returned if indexable?(returned)
            return view_value(identifier) if @view
          end

          outcome
        end

        def call_block_view(&block)
          method = @container.method(@block_view_method)
          parameters = @block_view_parameters
          version = find_version

          if version != NOT_FOUND
            keyword = VERSION_KEYWORDS.find do |name|
              parameters.any? { |type, parameter_name| [:keyreq, :key].include?(type) && parameter_name == name }
            end

            if keyword
              return method.call(keyword => version, &block)
            elsif parameters.any? { |type, _| [:req, :opt, :rest].include?(type) }
              return method.call(version, &block)
            end
          end

          method.call(&block)
        end

        def view_value(identifier)
          value = @view.respond_to?(:[]) ? @view[identifier] : @view.call(identifier)
          return value unless @view.is_a?(Hash) && value.respond_to?(:call)

          arity = value.respond_to?(:arity) ? value.arity : value.method(:call).arity
          arity.zero? ? value.call : value
        end

        def positional_capacity(parameters)
          return Float::INFINITY if parameters.any? { |type, _| type == :rest }

          parameters.count { |type, _| [:req, :opt].include?(type) }
        end

        def accepts_zero_arguments?(parameters)
          required = parameters.count { |type, _| type == :req }
          keywords = parameters.count { |type, _| type == :keyreq }
          required.zero? && keywords.zero?
        end

        def indexable?(value)
          return false if value.is_a?(Numeric) || value.is_a?(String) || value.is_a?(Symbol)
          return false if value.is_a?(Array) || value == true || value == false

          value.respond_to?(:[]) || value.respond_to?(:call)
        end
      end
    end
  end
end
