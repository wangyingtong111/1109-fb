# frozen_string_literal: true

module ActiveInteraction
  # @abstract
  #
  # Common logic for filters that handle `Date`, `DateTime`, and `Time`
  #   objects.
  #
  # @private
  class AbstractDateTimeFilter < Filter
    # Indexes that make up the date portion of a grouped input.
    DATE_FRAGMENTS = %w[1 2 3].freeze

    # Indexes that make up the time portion of a grouped input.
    TIME_FRAGMENTS = %w[4 5 6].freeze

    # Human readable names of the grouped fragments, used when reporting which
    # piece of an input is missing, invalid, or contradictory.
    FRAGMENT_NAMES = {
      '1' => :year,
      '2' => :month,
      '3' => :day,
      '4' => :hour,
      '5' => :minute,
      '6' => :second
    }.freeze

    def database_column_type
      self.class.slug
    end

    def accepts_grouped_inputs?
      true
    end

    private

    def klasses
      [klass]
    end

    def matches?(value)
      klasses.any? { |klass| value.is_a?(klass) }
    rescue NoMethodError # BasicObject
      false
    end

    def convert(value)
      if value.respond_to?(:to_str)
        value = value.to_str
        if value.blank?
          send(__method__, nil)
        else
          [convert_string(value), nil]
        end
      elsif value.is_a?(DualInput)
        convert_dual_input(value)
      elsif value.is_a?(GroupedInput)
        convert_grouped_input(value)
      else
        super
      end
    rescue NoMethodError # BasicObject
      super
    end

    def convert_string(value)
      if format?
        klass.strptime(value, format)
      else
        klass.parse(value) || value
      end
    rescue ArgumentError
      value
    end

    # A whole value and one or more fragments were submitted for the same
    # attribute. The whole value is kept only when every fragment agrees with
    # the value they compose (using the `base` option to fill gaps in partial
    # mode). Otherwise the contradictory fragments are reported.
    def convert_dual_input(value)
      whole, whole_error = convert(value.value)
      return [whole, whole_error] if whole_error && whole

      resolution = resolve_grouped_input(value.grouped_input)
      return [value, resolution.error] if resolution.error?

      # An explicitly blank whole value defers to the fragments.
      return [resolution.value, nil] if whole.nil?

      if whole == resolution.value
        [whole, nil]
      else
        [value, conflict_error(whole, resolution)]
      end
    end

    def convert_grouped_input(value)
      resolution = resolve_grouped_input(value)

      if resolution.error?
        [resolution.original, resolution.error]
      else
        [resolution.value, nil]
      end
    end

    # Produces a {Resolution} describing the value a grouped input composes and
    # every fragment together with the source it came from.
    def resolve_grouped_input(grouped_input)
      base = resolve_base if partial?
      return Resolution.failure(grouped_input, base_error) if partial? && base.nil?

      components = build_components(grouped_input, base)
      missing = components.select { |component| component.source == :missing }
      return missing_resolution(grouped_input, missing) if missing.any?

      value, components = compose(components)
      return Resolution.success(value, components) if matches?(value)

      Resolution.failure(
        grouped_input,
        grouped_input_error(:invalid_fragment, components)
      )
    end

    def missing_resolution(grouped_input, missing)
      Resolution.failure(
        grouped_input,
        grouped_input_error(:missing_fragment, missing)
      )
    end

    # Grouped inputs without a `base` keep the historical `invalid_type`
    # error. Partial inputs opt in to the more descriptive fragment errors.
    def grouped_input_error(type, components)
      type = :invalid_type unless partial?

      filter_error(type, fragments: components)
    end

    def build_components(grouped_input, base)
      fragments.map do |key|
        if grouped_input.data.key?(key)
          build_provided_component(key, grouped_input[key])
        elsif partial?
          component(key, base_fragment(base, key), :base)
        else
          component(key, nil, :missing)
        end
      end
    end

    def build_provided_component(key, raw)
      source = blank_fragment?(raw) ? :missing : :input

      component(key, raw, source)
    end

    def compose(components)
      values = components.each_with_object({}) do |component, result|
        result[component_key(component)] = component.value
      end

      date = DATE_FRAGMENTS.map { |key| values[key] }.join('-')
      time_keys = TIME_FRAGMENTS.select { |key| fragments.include?(key) }
      time = time_keys.map { |key| values[key] }.join(':')

      [convert_string(time.empty? ? date : "#{date} #{time}"), components]
    end

    def component(key, value, source)
      Fragment.new(FRAGMENT_NAMES[key], value, source)
    end

    def component_key(component)
      FRAGMENT_NAMES.key(component.name)
    end

    def fragments
      if self.class.slug == :date
        DATE_FRAGMENTS
      else
        DATE_FRAGMENTS + TIME_FRAGMENTS
      end
    end

    def blank_fragment?(value)
      value.nil? || (value.respond_to?(:to_str) && value.to_str.blank?)
    end

    def base_fragment(base, key)
      case FRAGMENT_NAMES[key]
      when :year then base.year
      when :month then base.month
      when :day then base.day
      when :hour then base.respond_to?(:hour) ? base.hour : 0
      when :minute then base.respond_to?(:min) ? base.min : 0
      when :second then base.respond_to?(:sec) ? base.sec : 0
      end
    end

    def resolve_base
      base = raw_base
      return nil if base.nil?
      return base if matches?(base)

      converted, = convert(base)
      matches?(converted) ? converted : nil
    end

    def raw_base
      value = options.fetch(:base, nil)
      return nil if value.nil?
      return value unless value.is_a?(Proc)

      if value.arity == 1
        value.call(self)
      else
        value.call
      end
    end

    def partial?
      options.key?(:base)
    end

    def base_error
      filter_error(:invalid_base)
    end

    def conflict_error(whole, resolution)
      differing = resolution.components.select do |component|
        base_fragment(whole, component_key(component)).to_s != component.value.to_s
      end

      filter_error(
        :conflict,
        fragments: differing,
        whole: describe(whole)
      )
    end

    def filter_error(type, **options)
      Filter::Error.new(self, type, **options)
    end

    def describe(value)
      value.respond_to?(:iso8601) ? value.iso8601 : value.inspect
    end

    def format
      options.fetch(:format)
    end

    def format?
      options.key?(:format)
    end

    # Internal value object holding the outcome of resolving a grouped input.
    class Resolution
      attr_reader :value, :components, :error, :original

      def self.success(value, components)
        new(value: value, components: components)
      end

      def self.failure(original, error)
        new(original: original, error: error)
      end

      def initialize(value: nil, components: [], original: nil, error: nil)
        @value = value
        @components = components
        @original = original
        @error = error
      end

      def error?
        !@error.nil?
      end
    end
  end
end
