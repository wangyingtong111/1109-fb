module Noticed
  module Deliverable
    class DeliveryCondition
      PHASE_KEYS = [:phase, :at, :stage, :when, :run, :timing].freeze
      NAME_KEYS = [:name, :key, :label, :id].freeze
      VALUE_KEYS = [
        :condition, :callable, :call, :proc, :block, :with, :value, :source, :handler,
        :predicate, :check, :provider, :resolver, :callback, :function, :evaluator,
        :template, :withdrawal,
        :before_enqueue, :enqueue, :delivery
      ].freeze

      ENQUEUE_PHASES = %w[before_enqueue enqueue queue on_enqueue at_enqueue prepare preparation].freeze
      DELIVERY_PHASES = %w[before_delivery before_deliver delivery deliver on_delivery at_delivery perform performance processing dispatch].freeze

      attr_reader :option, :source, :phase, :name, :index

      class Decision
        attr_reader :condition, :value, :aborted, :rejected, :cached

        def initialize(condition:, value:, aborted:, rejected:, cached: false)
          @condition = condition
          @value = value
          @aborted = aborted
          @rejected = rejected
          @cached = cached
        end

        def phase
          condition.phase
        end

        def to_h
          {
            "slot" => condition.slot,
            "key" => condition.key,
            "option" => condition.option.to_s,
            "name" => condition.name&.to_s,
            "phase" => phase.to_s,
            "result" => condition.receipt_value(value),
            "aborted" => aborted,
            "rejected" => rejected,
            "cached" => cached
          }
        end
      end

      def initialize(option, raw, phase: nil, name: nil, index: 0)
        @option = option.to_sym
        @index = index
        @declarative = declarative?(raw)

        phase = explicit_phase(raw) || inferred_phase(raw) || phase
        @name = (raw.is_a?(Hash) ? fetch(raw, NAME_KEYS) : nil) || name
        @source = extract_source(raw)
        @name ||= inferred_name(raw)
        @phase = normalize_phase(phase) || default_phase
      end

      def enqueue?
        phase == :enqueue
      end

      def delivery?
        phase == :delivery
      end

      def explicit_phase?
        !@declared_phase.nil?
      end

      def legacy?
        !@declarative
      end

      def slot
        if name
          "#{phase}:#{name}"
        else
          "#{phase}:#{option}:#{index}"
        end
      end

      def key
        name ? name.to_s : "#{option}:#{index}"
      end

      def cache_token(context)
        if name
          [phase, :name, name, context.object_id]
        else
          [phase, source_token, context.object_id]
        end
      end

      def evaluate(context)
        event = context.respond_to?(:event) ? context.event : context
        completed = false
        value = catch(:abort) do
          result = evaluate_source(context, event)
          completed = true
          result
        end

        build_decision(value, aborted: !completed, cached: false)
      end

      def build_decision(value, aborted:, cached:)
        Decision.new(
          condition: self,
          value: value,
          aborted: aborted,
          rejected: rejected?(value, aborted: aborted),
          cached: cached
        )
      end

      def pending_decision_hash
        {
          "slot" => slot,
          "key" => key,
          "option" => option.to_s,
          "name" => name&.to_s,
          "phase" => phase.to_s,
          "result" => nil,
          "aborted" => false,
          "rejected" => false,
          "cached" => false,
          "pending" => true
        }
      end

      def receipt_value(value)
        case value
        when NilClass, TrueClass, FalseClass, String, Symbol, Numeric
          value
        when Array
          value.map { |item| receipt_value(item) }
        when Hash
          value.to_h { |key, item| [key.to_s, receipt_value(item)] }
        else
          if value.respond_to?(:to_global_id)
            value.to_global_id.to_s
          else
            value.inspect
          end
        end
      rescue
        value.class.name
      end

      private

      def declarative?(raw)
        raw.is_a?(Hash) && (PHASE_KEYS + NAME_KEYS + VALUE_KEYS + [:if, :unless]).any? { |key| raw.key?(key) }
      end

      def explicit_phase(raw)
        return unless raw.is_a?(Hash)

        @declared_phase = fetch(raw, PHASE_KEYS)
      end

      def extract_source(raw)
        return raw unless raw.is_a?(Hash)

        if raw.key?(:if)
          raw[:if]
        elsif raw.key?(:unless)
          raw[:unless]
        else
          key = VALUE_KEYS.find { |candidate| raw.key?(candidate) }
          key ? fetch(raw, [key]) : raw
        end
      end

      def inferred_name(raw)
        return unless raw.is_a?(Hash)

        if raw.key?(:template)
          :template
        elsif raw.key?(:withdrawal)
          :withdrawal
        end
      end

      def inferred_phase(raw)
        return unless raw.is_a?(Hash)

        if raw.key?(:before_enqueue) || raw.key?(:enqueue)
          :enqueue
        elsif raw.key?(:delivery)
          :delivery
        end
      end

      def default_phase
        return :enqueue if option == :before_enqueue
        return :enqueue if name.to_s.match?(/template/)

        :delivery
      end

      def normalize_phase(value)
        return unless value

        phase = value.to_s
        if ENQUEUE_PHASES.include?(phase)
          :enqueue
        elsif DELIVERY_PHASES.include?(phase)
          :delivery
        end
      end

      def rejected?(value, aborted:)
        return aborted if option == :before_enqueue && legacy?
        return true if aborted

        if option == :unless || name.to_s.match?(/withdraw|cancel/)
          !!value
        else
          !value
        end
      end

      def evaluate_source(context, event)
        if source.respond_to?(:call)
          arity = source.respond_to?(:arity) ? source.arity : 0
          arity == 0 ? context.instance_exec(&source) : context.instance_exec(context, &source)
        elsif source.is_a?(Symbol) && context.respond_to?(source, true)
          call_method(context, source)
        elsif source.is_a?(Symbol) && event&.respond_to?(source, true)
          call_method(event, source, context)
        else
          source
        end
      end

      def call_method(receiver, method_name, argument = :__noticed_no_argument__)
        arity = receiver.method(method_name).arity
        if argument == :__noticed_no_argument__ || arity == 0
          receiver.send(method_name)
        else
          receiver.send(method_name, argument)
        end
      end

      def fetch(hash, keys)
        keys.each do |key|
          return hash[key] if hash.key?(key)
        end
        nil
      end

      def source_token
        if source.respond_to?(:call)
          [:callable, source.object_id]
        else
          [:value, source]
        end
      end
    end
  end
end
