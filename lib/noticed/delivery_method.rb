module Noticed
  class DeliveryMethod < Noticed.parent_class.constantize
    include ApiClient
    include RequiredOptions

    extend ActiveModel::Callbacks

    define_model_callbacks :deliver

    class_attribute :logger, default: Rails.logger

    attr_reader :config, :event, :notification
    attr_accessor :prepared_conditions
    alias_method :condition_receipt, :prepared_conditions
    alias_method :condition_receipt=, :prepared_conditions=
    delegate :recipient, to: :notification
    delegate :record, :params, to: :event

    def perform(delivery_method_name, notification, recipient: nil, params: {}, overrides: {})
      # Ephemeral notifications
      if notification.is_a? String
        @notification = notification.constantize.new_with_params(recipient, params)
        @event = @notification.event
      else
        @notification = notification
        @event = notification.event
      end

      # Look up config from Notifier and merge overrides
      @config = event.delivery_methods.fetch(delivery_method_name).config.merge(overrides)
      @delivery_method_name = delivery_method_name
      @condition_plan = Deliverable::DeliveryConditionPlan.new(@config, name: delivery_method_name)
      @condition_decisions = []

      prepared = prepared_condition_decisions
      if prepared.any?
        @condition_decisions.concat(prepared)
      else
        enqueue_result = @condition_plan.evaluate_enqueue(notification, evaluator: Deliverable::DeliveryConditionEvaluator.new(notification))
        @condition_decisions.concat(enqueue_result.decisions.map(&:to_h))
      end

      delivery_result = @condition_plan.evaluate_delivery(
        notification,
        except_slots: prepared.map { |condition| condition["slot"] },
        except_keys: prepared.map { |condition| condition["key"] }
      )
      @condition_decisions.concat(delivery_result.decisions.map(&:to_h))

      rejected = @condition_decisions.find { |condition| condition["rejected"] }
      if rejected
        status = rejection_status(rejected)
        record_delivery_receipt(status, rejected["phase"])
        return false
      end

      result = run_callbacks :deliver do
        deliver
      end
      record_delivery_receipt("delivered")
      result
    rescue => error
      record_delivery_receipt("failed", error: error) if defined?(@condition_decisions) && @condition_decisions.any?
      raise
    end

    def deliver
      raise NotImplementedError, "Delivery methods must implement the `deliver` method"
    end

    def fetch_constant(name)
      option = evaluate_option(name)
      option.is_a?(String) ? option.constantize : option
    end

    def evaluate_option(name)
      if config[name].is_a?(Hash)
        condition_value = condition_value_for(name)
        return condition_value unless condition_value == :__noticed_condition_not_found__
      end

      option = config[name]

      # Evaluate Proc within the context of the Notification
      if option&.respond_to?(:call)
        notification.instance_exec(&option)

      # Call method if symbol and matching method on Notifier
      elsif option.is_a?(Symbol) && event.respond_to?(option, true)
        event.send(option, notification)

      # Return the value
      else
        option
      end
    end

    def serialize
      super.merge("noticed_prepared_conditions" => prepared_conditions)
    end

    def deserialize(job_data)
      super
      self.prepared_conditions = job_data["noticed_prepared_conditions"]
    end

    private

    def condition_value_for(name)
      decision = Array(@condition_decisions).reverse.find do |condition|
        !condition["pending"] && (condition["name"] == name.to_s || condition["option"] == name.to_s)
      end
      decision ? decision["result"] : :__noticed_condition_not_found__
    end

    def prepared_condition_decisions
      conditions = prepared_conditions
      conditions = conditions["conditions"] || conditions[:conditions] if conditions.is_a?(Hash)
      if conditions.blank? && notification.respond_to?(:delivery_receipt)
        receipt = DeliveryReceipt.read(notification)
        conditions = receipt.dig("delivery_methods", @delivery_method_name.to_s, "prepared_conditions")
      end

      Array(conditions).map { |condition| condition.deep_stringify_keys }
    end

    def rejection_status(condition)
      if condition["phase"] == "delivery" &&
          (condition["option"] == "unless" || condition["name"].to_s.match?(/withdraw|cancel/))
        "withdrawn"
      else
        "skipped"
      end
    end

    def record_delivery_receipt(status, rejected_phase = nil, error: nil)
      return unless @condition_decisions.any?

      DeliveryReceipt.record_delivery(
        notification,
        delivery_method: @delivery_method_name,
        status: status,
        rejected_phase: rejected_phase,
        conditions: @condition_decisions,
        error: error
      )
    end
  end
end
