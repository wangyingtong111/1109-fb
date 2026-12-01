module Noticed
  class Ephemeral
    include ActiveModel::Model
    include ActiveModel::Attributes
    include Noticed::Deliverable
    include Noticed::Translation
    include Rails.application.routes.url_helpers

    attribute :params, default: {}

    class Notification
      include ActiveModel::Model
      include ActiveModel::Attributes
      include Noticed::Translation
      include Rails.application.routes.url_helpers

      attr_accessor :delivery_receipt
      attribute :recipient
      attribute :event

      delegate :params, :record, to: :event

      def self.new_with_params(recipient, params)
        instance = new(recipient: recipient)
        instance.event = module_parent.new(params: params)
        instance
      end

      def receipt
        delivery_receipt || {}
      end

      def delivery_conditions
        receipt["conditions"]
      end

      def initial_decisions
        receipt["initial_decisions"]
      end

      def delivery_decisions
        receipt["delivery_decisions"]
      end

      def delivery_rejection
        receipt["rejection"]
      end

      def decision_phases
        receipt["decision_phases"]
      end
      alias_method :condition_phases, :decision_phases
      alias_method :evaluation_phases, :decision_phases

      def delivery_status
        receipt["status"]
      end
      alias_method :delivery_receipt_status, :delivery_status

      def rejected_phase
        receipt["rejected_phase"]
      end
      alias_method :delivery_rejection_phase, :rejected_phase
      alias_method :delivery_rejection_stage, :rejected_phase
    end

    # Dynamically define Notification on each Ephemeral Notifier, inheriting from the parent Notifier's Notification
    def self.inherited(notifier)
      super
      notifier.const_set :Notification, Class.new(const_defined?(:Notification, false) ? const_get(:Notification, false) : Noticed::Ephemeral::Notification)
    end

    def self.notification_methods(&block)
      const_get(:Notification, false).class_eval(&block)
    end

    # EphemeralNotifier.with(message: "test").deliver(User.all, wait: 5.minutes)
    def deliver(recipients = nil, **options)
      recipients ||= evaluate_recipients
      recipients = Array.wrap(recipients)

      validate!

      bulk_evaluator = Deliverable::DeliveryConditionEvaluator.new(self)
      bulk_delivery_methods.each_value do |deliver_by|
        plan = deliver_by.condition_plan
        result = plan.evaluate_enqueue(self, evaluator: bulk_evaluator)
        if result.allowed?
          deliver_by.ephemeral_perform_later(
            self.class.name,
            recipients,
            params,
            options,
            context: self,
            condition_receipt: plan.snapshot_for(bulk_evaluator)
          )
        end
      end

      recipients.each do |recipient|
        notification = self.class::Notification.new(recipient: recipient, event: self)
        plans = delivery_methods.values.map { |deliver_by| [deliver_by, deliver_by.condition_plan] }
        evaluator = Deliverable::DeliveryConditionEvaluator.new(notification)
        results = plans.map { |deliver_by, plan| [deliver_by, plan, plan.evaluate_enqueue(notification, evaluator: evaluator)] }

        results.each do |deliver_by, plan, result|
          next unless result.allowed?

          deliver_by.ephemeral_perform_later(
            self.class.name,
            recipient,
            params,
            options,
            context: notification,
            condition_receipt: plan.snapshot_for(evaluator)
          )
        end
      end

      self
    end

    def record
      params[:record]
    end
  end
end

ActiveSupport.run_load_hooks :noticed_ephemeral, Noticed::Ephemeral
