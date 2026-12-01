module Noticed
  class BulkDeliveryMethod < Noticed.parent_class.constantize
    include ApiClient
    include RequiredOptions

    extend ActiveModel::Callbacks

    define_model_callbacks :deliver

    class_attribute :logger, default: Rails.logger

    attr_reader :config, :event
    attr_accessor :prepared_conditions
    alias_method :condition_receipt, :prepared_conditions
    alias_method :condition_receipt=, :prepared_conditions=

    def perform(delivery_method_name, event, recipient: nil, params: {}, overrides: {})
      # Ephemeral notifications
      @event = event.is_a?(String) ? event.constantize.new_with_params(recipient, params).event : event

      # Look up config from Notifier and merge overrides
      @config = @event.bulk_delivery_methods.fetch(delivery_method_name).config.merge(overrides)
      @condition_plan = Deliverable::DeliveryConditionPlan.new(@config, name: delivery_method_name)

      snapshot = prepared_conditions
      snapshot = snapshot["conditions"] || snapshot[:conditions] if snapshot.is_a?(Hash)
      prepared = Array(snapshot).map { |condition| condition.deep_stringify_keys }
      if prepared.any?
        return false if prepared.any? { |condition| condition["rejected"] }
      else
        return false unless @condition_plan.evaluate_enqueue(event, evaluator: Deliverable::DeliveryConditionEvaluator.new(event)).allowed?
      end

      exception_slots = prepared.map { |condition| condition["slot"] }
      exception_keys = prepared.map { |condition| condition["key"] }
      return false unless @condition_plan.evaluate_delivery(event, except_slots: exception_slots, except_keys: exception_keys).allowed?

      run_callbacks :deliver do
        deliver
      end
    end

    def deliver
      raise NotImplementedError, "Bulk delivery methods must implement the `deliver` method"
    end

    def fetch_constant(name)
      option = evaluate_option(name)
      option.is_a?(String) ? option.constantize : option
    end

    def evaluate_option(name)
      option = config[name]

      # Evaluate Proc within the context of the notifier
      if option.respond_to?(:call)
        event.instance_exec(&option)

      # Call method if symbol and matching method
      elsif option.is_a?(Symbol) && event.respond_to?(option, true)
        event.send(option)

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
  end
end
