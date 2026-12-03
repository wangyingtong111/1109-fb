# frozen_string_literal: true

module ActiveInteraction
  # @abstract Subclass and override {#execute} to implement a custom
  #   ActiveInteraction::Base class.
  #
  # Provides interaction functionality. Subclass this to create an interaction.
  #
  # @example
  #   class ExampleInteraction < ActiveInteraction::Base
  #     # Required
  #     boolean :a
  #
  #     # Optional
  #     boolean :b, default: false
  #
  #     def execute
  #       a && b
  #     end
  #   end
  #
  #   outcome = ExampleInteraction.run(a: true)
  #   if outcome.valid?
  #     outcome.result
  #   else
  #     outcome.errors
  #   end
  class Base
    include ActiveModelable
    include ActiveRecordable
    include Runnable

    define_callbacks :filter

    class << self
      include Hashable
      include Missable

      # @!method run(inputs = {})
      #   @note If the interaction inputs are valid and there are no runtime
      #     errors and execution completed successfully, {#valid?} will always
      #     return true.
      #
      #   Runs validations and if there are no errors it will call {#execute}.
      #
      #   @param input [Hash, ActionController::Parameters]
      #
      #   @return [Base]

      # @!method run!(inputs = {})
      #   Like {.run} except that it returns the value of {#execute} or raises
      #     an exception if there were any validation errors.
      #
      #   @param (see ActiveInteraction::Base.run)
      #
      #   @return (see ActiveInteraction::Runnable::ClassMethods#run!)
      #
      #   @raise (see ActiveInteraction::Runnable::ClassMethods#run!)

      # Get or set the description.
      #
      # @example
      #   core.desc
      #   # => nil
      #   core.desc('Description!')
      #   core.desc
      #   # => "Description!"
      #
      # @param desc [String, nil] What to set the description to.
      #
      # @return [String, nil] The description.
      def desc(desc = nil)
        if desc.nil?
          @_interaction_desc = nil unless instance_variable_defined?(:@_interaction_desc)
        else
          @_interaction_desc = desc
        end

        @_interaction_desc
      end

      # Get all the filters defined on this interaction.
      #
      # @return [Hash{Symbol => Filter}]
      def filters
        # rubocop:disable Naming/MemoizedInstanceVariableName
        @_interaction_filters ||= {}
        # rubocop:enable Naming/MemoizedInstanceVariableName
      end

      # Apply targeted sub-path patches to this interaction's filter tree.
      #
      # Unlike re-declaring a whole nested filter group, a patch only
      # replaces the addressed sub-path; every sibling rule (and its
      # description) is retained. The tree is deep-copied before patching, so
      # the superclass or source interaction is never mutated.
      #
      # @example Tighten one nested field to be required
      #   class TightAction < SharedBillingAction
      #     patch_filters('groups.count' => { required: true })
      #   end
      #
      # @example Patch several sub-paths at once
      #   patch_filters(
      #     'groups.count' => { required: true },
      #     'summary.tone' => { default: 'formal' }
      #   )
      #
      # @param patches [Hash{String, Symbol => Hash, Proc}] Paths mapped to
      #   option overrides (use `required: true` to drop a default) or DSL
      #   redeclarations.
      #
      # @return [Hash{Symbol => Filter}] The patched filters.
      #
      # @raise [FilterPatchError] If a path cannot be found.
      def patch_filters(patches)
        tree = Filter::Patch.apply!(Filter::Patch.copy_tree(filters), patches)
        @_interaction_filters = tree
        filters
      end

      # Apply a patch to a single filter sub-path.
      #
      # @example Change an optional nested integer into a required one
      #   class TightAction < SharedBillingAction
      #     patch_filter 'groups.count', required: true
      #   end
      #
      # @example Re-declare the sub-path with the normal filter DSL
      #   class TightAction < SharedBillingAction
      #     patch_filter 'groups.count' do
      #       integer :count
      #     end
      #   end
      #
      # @param path [String, Symbol] Dot-separated sub-path (for array
      #   element templates use `lines.0.count`, `lines.*.count`, or
      #   `lines[].count`).
      # @param spec [Hash] Option overrides applied to the existing filter.
      # @param block [Proc] DSL redeclaration evaluated at the path's parent.
      #
      # @return [Hash{Symbol => Filter}] The patched filters.
      #
      # @raise [FilterPatchError] If the path cannot be found.
      def patch_filter(path, spec = nil, &block)
        patch_filters(path => block || spec)
      end

      private

      # rubocop:disable Style/MissingRespondToMissing
      def method_missing(*args, &block)
        super do |klass, names, options|
          raise InvalidFilterError, 'missing attribute name' if names.empty?

          names.each { |name| add_filter(klass, name, options, &block) }
        end
      end
      # rubocop:enable Style/MissingRespondToMissing

      # @param klass [Class]
      # @param name [Symbol]
      # @param options [Hash]
      def add_filter(klass, name, options, &block)
        raise InvalidFilterError, %("#{name}" is a reserved name) if Inputs.reserved?(name)

        initialize_filter(klass.new(name, options, &block))
      end

      # Import filters from another interaction.
      #
      # @param klass [Class] The other interaction.
      # @param options [Hash]
      #
      # @option options [Array<Symbol>, nil] :only Import only these filters.
      # @option options [Array<Symbol>, nil] :except Import all filters except
      #   for these.
      # @option options [Hash{String, Symbol => Hash, Proc}, nil] :patches
      #   Apply targeted sub-path patches to the imported tree. Paths are
      #   dot-separated (for example `'groups.count'`); option hashes may use
      #   `required: true` to remove a default. Patched filters are deep
      #   copied, so the source interaction is left unchanged.
      #
      # @return (see .filters)
      #
      # @!visibility public
      def import_filters(klass, options = {})
        only = options[:only]
        except = options[:except]
        patches = options[:patches]

        other_filters = klass.filters.dup
        other_filters.select! { |k, _| [*only].include?(k) } if only
        other_filters.reject! { |k, _| [*except].include?(k) } if except

        if patches.nil? || patches.empty?
          other_filters.each_value { |filter| initialize_filter(filter) }
        else
          patched = Filter::Patch.apply!(
            Filter::Patch.copy_tree(other_filters),
            patches
          )
          patched.each_value { |filter| initialize_filter(filter) }
        end
      end

      # @param klass [Class]
      def inherited(klass)
        klass.instance_variable_set(:@_interaction_filters, filters.dup)

        super
      end

      # @param filter [Filter]
      def initialize_filter(filter)
        attribute = filter.name
        warn "WARNING: Redefining #{name}##{attribute} filter" if filters.key?(attribute)
        filters[attribute] = filter

        attr_accessor attribute

        alias_method "#{attribute}?", attribute if filter.is_a?(BooleanFilter)

        eagerly_evaluate_default(filter)
      end

      # @param filter [Filter]
      def eagerly_evaluate_default(filter)
        default = filter.options[:default]
        filter.default if default && !default.is_a?(Proc)
      end
    end

    # @private
    def initialize(inputs = {})
      @_interaction_raw_inputs = inputs

      @_interaction_inputs = Inputs.new(inputs, self) do |name, input|
        public_send("#{name}=", input.value)
      end
    end

    # @!method compose(other, inputs = {})
    #   Run another interaction and return its result. If the other interaction
    #     fails, halt execution.
    #
    #   @param other (see ActiveInteraction::Runnable#compose)
    #   @param inputs (see ActiveInteraction::Base#initialize)
    #
    #   @return (see ActiveInteraction::Base.run!)

    # @!method execute
    #   @abstract
    #
    #   Runs the business logic associated with the interaction. This method is
    #   only run when there are no validation errors. The return value is
    #   placed into {#result}.
    #
    #   @raise (see ActiveInteraction::Runnable#execute)

    # Returns the inputs provided to {.run} or {.run!} after being cast based
    #   on the filters in the class.
    #
    # @return [Inputs] All expected inputs passed to {.run} or {.run!}.
    def inputs
      @_interaction_inputs
    end

    # @private
    def read_attribute_for_validation(attribute)
      super(errors.local_attribute(attribute))
    end

    protected

    def run_validations!
      filter

      super if errors.empty?
    end

    private

    def filter
      run_callbacks(:filter) do
        Validation.validate(self, self.class.filters, inputs).each do |attr, type, kwargs = {}|
          errors.add(attr, type, **kwargs)
        end
      end
    end
  end
end
