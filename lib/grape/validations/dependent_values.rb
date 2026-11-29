# frozen_string_literal: true

module Grape
  module Validations
    # A +values:+ rule selected from the record the validated param belongs to.
    # The dependency is read from the same converted item, so every element of
    # an Array can choose its own rule.
    class DependentValues
      DEPENDENCY_KEYS = %i[depends_on depending_on by field].freeze
      RULE_KEYS = %i[rules ranges values].freeze
      NON_RULE_KEYS = (DEPENDENCY_KEYS + RULE_KEYS + %i[value message]).freeze

      attr_reader :dependency, :rules

      class << self
        # The param the rule is selected by, or nil when +option+ is an
        # ordinary collection or predicate.
        def dependency_for(option)
          return unless option.is_a?(Hash)

          declared_dependency(option) || inferred_dependency(option)
        end

        # The rules of a dependent declaration, without its dependency and
        # message options.
        def rules_for(option, dependency)
          return option[:rules] if option.key?(:rules)
          return option[:ranges] if option.key?(:ranges)
          return option[:values] if option.key?(:values)
          return option[:value] if option.key?(:value)
          return option[dependency] if option.key?(dependency) && option[dependency].is_a?(Hash)

          option.except(*NON_RULE_KEYS)
        end

        def build(option)
          dependency = dependency_for(option)
          return unless dependency

          new(dependency, rules_for(option, dependency), selector: selector_rules?(option))
        end

        def with_dependency(option, dependency)
          return option.merge(depends_on:) if option.is_a?(Hash)

          { value: option, depends_on: }
        end

        private

        def selector_rules?(option)
          (option.key?(:rules) && option[:rules].is_a?(Proc)) || (option.key?(:ranges) && option[:ranges].is_a?(Proc))
        end

        def declared_dependency(option)
          DEPENDENCY_KEYS.each do |key|
            return option[key] if option.key?(key) && !option[key].nil?
          end
          nil
        end

        # <tt>values: { unit: { day: 1..3, visit: 1..5 } }</tt> names the
        # dependency as its only key. The value has to look like a rule map so
        # an ordinary Hash of allowed values keeps its old meaning.
        def inferred_dependency(option)
          return if option.keys.any? { |key| NON_RULE_KEYS.include?(key) }
          return unless option.size == 1

          dependency, rules = option.first
          dependency if rule_map?(rules)
        end

        def rule_map?(value)
          return false unless value.is_a?(Hash) && !value.empty?

          value.each_value.all? do |rule|
            rule.nil? || rule.is_a?(Proc) || (rule.respond_to?(:include?) && !rule.is_a?(Hash))
          end
        end
      end

      def initialize(dependency, rules, selector: false)
        @dependency = dependency
        @rules = Grape::Util::DeepFreeze.deep_freeze(rules)
        @selector = selector
        freeze
      end

      # +[state, rule, dependency_value]+, where state is +:rule+, +:missing+
      # or +:not_found+. A found rule may itself be +nil+, which accepts every
      # value as an ordinary +values: nil+ does.
      def selection(record)
        dependency_value = value_from(record)
        return [:missing, nil, nil] if dependency_value.nil?

        rules = resolved_rules(dependency_value)
        return [:rule, rules, dependency_value] unless rules.is_a?(Hash)

        found, rule = rule_from(rules, dependency_value)
        [found ? :rule : :not_found, rule, dependency_value]
      end

      private

      def value_from(record)
        return unless record.respond_to?(:key?)

        key = record_key(record)
        return unless key

        value = record[key]
        return if value.nil? || Grape::Util::Scrub.blank?(value)

        value
      end

      def record_key(record)
        return @dependency if record.key?(@dependency)
        return @dependency.to_s if @dependency.is_a?(Symbol) && record.key?(@dependency.to_s)

        @dependency.to_sym if @dependency.is_a?(String) && record.key?(@dependency.to_sym)
      end

      def resolved_rules(dependency_value)
        return @rules unless @selector

        @rules.arity.zero? ? @rules.call : @rules.call(dependency_value)
      end

      def rule_from(rules, dependency_value)
        return [true, rules[dependency_value]] if rules.key?(dependency_value)

        alternate = alternate_key(dependency_value)
        return [true, rules[alternate]] if alternate && rules.key?(alternate)

        rules.each do |key, rule|
          if key.respond_to?(:call)
            return [true, rule] if key.call(dependency_value)

            next
          end
          next unless key.to_s == dependency_value.to_s

          return [true, rule]
        end
        [false, nil]
      end

      def alternate_key(value)
        return value.to_sym if value.is_a?(String)

        value.to_s if value.is_a?(Symbol)
      end
    end
  end
end
