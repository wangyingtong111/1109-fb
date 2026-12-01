# frozen_string_literal: true

module ActiveInteraction
  class Base # rubocop:disable Lint/EmptyClass
    # @!method self.array(*attributes, options = {}, &block)
    #   Creates accessors for the attributes and ensures that values passed to
    #     the attributes are Arrays.
    #
    #   @!macro filter_method_params
    #   @param block [Proc] filter method to apply to each element
    #   @option options [Boolean] :index_errors (ActiveRecord.index_nested_attribute_errors) returns errors with an
    #     index
    #   @option options [Boolean, Array<ActiveInteraction::Candidate>] :candidates
    #     Enables candidate dispatch. `true` treats each block filter (in
    #     declaration order) as a candidate whose role is its filter slug; an
    #     array supplies explicit {ActiveInteraction::Candidate} rules.
    #   @option options [Symbol, String] :default_role Role used for rows without
    #     an explicit marker. Scoped to this array (the local group).
    #   @option options [Symbol, String] :marker Hash key holding a row's explicit
    #     candidate role. Defaults to `role`, `marker`, `kind` or `type`.
    #   @option options [Symbol, String] :value Hash key holding the row payload
    #     when marked rows are Hashes. Defaults to `value` when present.
    #
    #   @example
    #     array :ids
    #   @example
    #     array :ids do
    #       integer
    #     end
    #   @example
    #     array :ids do
    #       integer default: nil
    #     end
    #   @example Candidate dispatch with business markers
    #     array :refs, marker: :kind, value: :code do
    #       candidate :numeric, tags: [:new] do
    #         integer
    #       end
    #       candidate :text, tags: [:old] do
    #         string
    #       end
    #     end
    #     # Row { kind: :numeric, code: 7 }      -> Integer 7
    #     # Row { code: '007' } (no marker)     -> ambiguous between both rules
    #     # Row { kind: :text, code: '007' }    -> String '007'
  end

  # @private
  class ArrayFilter < Filter
    include Missable

    # The array starts with the class override key and then contains any
    # additional options which halt explicit setting of the class.
    FILTER_NAME_OR_OPTION = {
      'ActiveInteraction::ObjectFilter' => [:class].freeze,
      'ActiveInteraction::RecordFilter' => [:class].freeze,
      'ActiveInteraction::InterfaceFilter' => %i[from methods].freeze
    }.freeze
    private_constant :FILTER_NAME_OR_OPTION

    register :array

    def process(value, context)
      input = super

      return ArrayInput.new(self, value: input.value, error: input.errors.first) if input.errors.any?
      return ArrayInput.new(self, value: default(context), error: input.errors.first) if input.value.nil?

      if candidate_dispatch?
        process_candidates(input, context)
      else
        process_single(input, context)
      end
    end

    # Declares one named candidate interpretation for every array element.
    #
    # @example Explicit roles with business markers
    #   array :refs, marker: :kind do
    #     candidate :numeric, tags: [:new] do
    #       integer
    #     end
    #     candidate :text, tags: [:old] do
    #       string
    #     end
    #   end
    #
    # @param role [Symbol, String] Stable rule/role name used by markers/reports.
    # @param tags [Array<Symbol, String>] Extra business marker aliases.
    # @param filter [Filter, nil] An existing filter instance instead of a block.
    #
    # @return [Candidate]
    def candidate(role, tags: [], filter: nil, &block)
      raise InvalidFilterError, 'cannot combine a single array filter with candidate rules' if filters.any?

      rule = Candidate.new(role, filter: filter, tags: tags, &block)
      rule.define! if block_given? || filter

      @candidate_rules ||= []
      @candidate_rules << rule
      rule
    end

    private

    def process_single(input, context)
      value = input.value
      error = nil
      children = []

      unless filters.empty?
        value = value.map do |item|
          result = filters[:'0'].process(item, context)
          children.push(result)
          result.value
        end
      end

      ArrayInput.new(self, value: value, error: error, children: children, index_errors: index_errors?)
    end

    def process_candidates(input, context)
      review = dispatch_review(input.value, context)
      committed = CandidateArray.new(review.values, review)
      children = review.decisions.map { |decision| CandidateRowInput.new(self, decision) }

      result = ArrayInput.new(
        self,
        value: committed,
        children: children,
        index_errors: candidate_index_errors?
      )
      result.review = review
      result
    end

    def dispatch_review(array, context)
      return array.dispatch_review if reusable_review?(array)

      if array.is_a?(CandidateArray) && array.dispatch_review
        return candidate_set.review(tagged_items_from(array.dispatch_review), context: context)
      end

      candidate_set.review(array, context: context)
    end

    def reusable_review?(array)
      array.is_a?(CandidateArray) &&
        array.dispatch_review &&
        array.dispatch_review.set.equal?(candidate_set)
    end

    # A parent's CandidateArray has already selected a role for each row.
    # When a different group/child owns the next filter, keep that role so the
    # child validates it instead of guessing from the converted value again.
    def tagged_items_from(review)
      review.decisions.map do |decision|
        decision.selected? ? decision.tagged : decision.value
      end
    end

    def candidate_dispatch?
      return true if @candidate_rules&.any?

      options[:candidates] ? true : false
    end

    def candidate_index_errors?
      options.fetch(:index_errors, true)
    end

    def candidate_set
      marker_keys = options[:marker_keys] || (options[:marker] ? Array(options[:marker]) : nil)
      @candidate_set ||= CandidateSet.new(
        candidate_rules,
        default_role: options[:default_role],
        marker_keys: marker_keys,
        value_key: options[:value]
      )
    end

    def candidate_rules
      return @candidate_rules if @candidate_rules&.any?

      provided = options[:candidates]
      return Array(provided).map { |rule| Candidate.coerce(rule) } if provided.is_a?(Array)

      filters.values.map { |child| Candidate.new(child.class.slug, filter: child) }
    end

    def index_errors?
      klass = 'ActiveRecord'.safe_constantize

      default =
        if !klass
          false
        elsif klass.respond_to?(:index_nested_attribute_errors)
          klass.index_nested_attribute_errors # Moved to here in Rails 7.0
        else
          klass::Base.index_nested_attribute_errors
        end
      options.fetch(:index_errors, default)
    end

    def klasses
      %w[
        ActiveRecord::Relation
        ActiveRecord::Associations::CollectionProxy
      ].each_with_object([Array]) do |name, result|
        next unless (klass = name.safe_constantize)

        result.push(klass)
      end
    end

    def matches?(value)
      klasses.any? { |klass| value.is_a?(klass) }
    rescue NoMethodError # BasicObject
      false
    end

    def adjust_output(value, _context)
      value.to_a
    end

    def convert(value)
      if value.respond_to?(:to_ary)
        [value.to_ary, nil]
      else
        super
      end
    rescue NoMethodError # BasicObject
      super
    end

    def add_option_in_place_of_name(klass, options)
      if (keys = FILTER_NAME_OR_OPTION[klass.to_s]) && (keys & options.keys).empty?
        options.merge(
          "#{keys.first}": name.to_s.singularize.camelize.to_sym
        )
      else
        options
      end
    end

    # rubocop:disable Style/MissingRespondToMissing
    def method_missing(*, &block)
      super do |klass, names, options|
        options = add_option_in_place_of_name(klass, options)

        filter = klass.new(names.first || '', options, &block)

        filters[filters.size.to_s.to_sym] = filter

        validate!(names)
      end
    end
    # rubocop:enable Style/MissingRespondToMissing

    # @param filter [Filter]
    # @param names [Array<Symbol>]
    #
    # @raise [InvalidFilterError]
    def validate!(names)
      if filters.size > 1 && !candidate_block_dispatch?
        raise InvalidFilterError, 'multiple filters in array block'
      end

      if @candidate_rules&.any? && filters.any?
        raise InvalidFilterError, 'cannot combine candidate rules with a single array filter'
      end

      if options[:candidates].is_a?(Array) && filters.any?
        raise InvalidFilterError, 'cannot combine candidate rules with a single array filter'
      end

      raise InvalidFilterError, 'attribute names in array block' unless names.empty?

      nil
    end

    def candidate_block_dispatch?
      @options[:candidates] == true || @options[:candidate_dispatch] == true
    end
  end
end
