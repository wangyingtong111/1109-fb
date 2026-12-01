module Noticed
  module Deliverable
    class DeliveryConditionPlan
      Result = Struct.new(:allowed?, :decisions, keyword_init: true)
      BUILT_IN_OPTIONS = [
        :class, :wait, :wait_until, :queue, :priority, :conditions,
        :before_enqueue, :if, :unless, :delivery, :before_delivery
      ].freeze

      attr_reader :name, :conditions

      def initialize(config, name:)
        @name = name
        @conditions = build_conditions(config)
      end

      def enqueue_conditions
        conditions.select(&:enqueue?)
      end

      def delivery_conditions
        conditions.select(&:delivery?)
      end

      def any?
        conditions.any?
      end

      def evaluate_enqueue(context, evaluator:)
        decisions = enqueue_conditions.map { |condition| evaluator.evaluate(condition) }
        Result.new(allowed?: decisions.none?(&:rejected), decisions: decisions)
      end

      def evaluate_delivery(context, except_slots: [], except_keys: [])
        evaluator = DeliveryConditionEvaluator.new(context)
        decisions = delivery_conditions
          .reject { |condition| except_slots.include?(condition.slot) || except_keys.include?(condition.key) }
          .map { |condition| evaluator.evaluate(condition, cache: false) }
        Result.new(allowed?: decisions.none?(&:rejected), decisions: decisions)
      end

      def snapshot_for(evaluator)
        decisions = enqueue_conditions.filter_map { |condition| evaluator.decision_for(condition) }
        return if decisions.empty?

        {
          "delivery_method" => name.to_s,
          "phase" => "enqueue",
          "conditions" => decisions.map(&:to_h)
        }
      end

      private

      def build_conditions(config)
        result = []
        result.concat(conditions_from(config[:conditions])) if config.key?(:conditions)

        [:before_enqueue, :if, :unless].each do |option|
          next unless config.key?(option)

          phase = config[:"#{option}_phase"] ||
            config[:"#{option}_at"] ||
            config[:"#{option}_stage"] ||
            config[:"#{option}_when"] ||
            config[:condition_phase] ||
            (option == :before_enqueue ? nil : config[:phase])
          expand_condition(option, config[option], phase: phase).each_with_index do |condition, index|
            result << DeliveryCondition.new(
              condition.fetch(:option, option),
              condition[:raw],
              phase: condition[:phase] || phase,
              name: condition[:name],
              index: index
            )
          end
        end

        [:delivery, :before_delivery].each do |option|
          next unless config.key?(option)

          raw = config[option]
          phase = config[:"#{option}_phase"] || :delivery
          expand_condition(:if, raw, phase: phase, name: option).each_with_index do |condition, index|
            result << DeliveryCondition.new(
              condition.fetch(:option, :if),
              condition[:raw],
              phase: condition[:phase] || phase,
              name: condition[:name],
              index: index
            )
          end
        end

        config.each do |option, raw|
          next if BUILT_IN_OPTIONS.include?(option.to_sym)
          next unless raw.is_a?(Hash) && DeliveryCondition::PHASE_KEYS.any? { |key| raw.key?(key) }

          phase = raw[DeliveryCondition::PHASE_KEYS.find { |key| raw.key?(key) }]
          expand_condition(option, raw, phase: phase, name: option).each_with_index do |condition, index|
            result << DeliveryCondition.new(
              condition.fetch(:option, option),
              condition[:raw],
              phase: condition[:phase] || phase,
              name: condition[:name],
              index: index
            )
          end
        end

        result
      end

      def conditions_from(raw)
        case raw
        when Array
          raw.each_with_index.flat_map do |item, index|
            expand_condition(:conditions, item, phase: nil, index: index)
          end
        when Hash
          if condition_hash?(raw)
            expand_condition(:conditions, raw, phase: nil)
          else
            raw.each_with_index.flat_map do |(name, item), index|
              expand_condition(:conditions, item, phase: nil, name: name, index: index)
            end
          end
        else
          expand_condition(:conditions, raw, phase: nil)
        end
      end

      def condition_hash?(raw)
        raw.is_a?(Hash) &&
          (DeliveryCondition::PHASE_KEYS + DeliveryCondition::NAME_KEYS +
            (DeliveryCondition::VALUE_KEYS - [:template, :withdrawal]) + [:if, :unless]).any? { |key| raw.key?(key) }
      end

      def expand_condition(option, raw, phase: nil, name: nil, index: 0)
        if raw.is_a?(Array) && raw.all? { |item| condition_hash?(item) }
          raw.each_with_index.flat_map do |item, item_index|
            expand_condition(option, item, phase: phase, name: name, index: item_index)
          end
        elsif raw.is_a?(Hash) && (raw.keys & [:before_enqueue, :enqueue, :delivery]).size > 1
          raw.filter_map do |key, value|
            next unless [:before_enqueue, :enqueue, :delivery].include?(key)

            {raw: value, option: option, phase: key, name: name || raw[:name], index: index}
          end
        elsif raw.is_a?(Hash) && raw.key?(:if) && condition_hash?(raw)
          [{raw: raw[:if], option: :if, phase: raw[:phase] || phase, name: name || raw[:name], index: index}]
        elsif raw.is_a?(Hash) && raw.key?(:unless) && condition_hash?(raw)
          [{raw: raw[:unless], option: :unless, phase: raw[:phase] || phase, name: name || raw[:name], index: index}]
        else
          condition_option = option
          if option == :conditions
            condition_option = name.to_s.match?(/withdraw|cancel/) ? :unless : :if
          end
          [{raw: raw, option: condition_option, phase: phase, name: name, index: index}]
        end
      end
    end
  end
end
