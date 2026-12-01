module Noticed
  class Notification < ApplicationRecord
    include Rails.application.routes.url_helpers
    include Readable
    include Translation

    belongs_to :event, counter_cache: true
    belongs_to :recipient, polymorphic: true

    scope :newest_first, -> { order(created_at: :desc) }

    delegate :params, :record, to: :event

    def delivery_receipt
      if persisted? && has_attribute?(:delivery_receipt)
        raw = self.class.unscoped.where(id: id).pick(:delivery_receipt)
        DeliveryReceipt.parse(raw)
      else
        DeliveryReceipt.read(self)
      end
    end
    alias_method :receipt, :delivery_receipt
    alias_method :condition_receipt, :delivery_receipt
    alias_method :notification_receipt, :delivery_receipt
    alias_method :delivery_log, :delivery_receipt
    alias_method :delivery_details, :delivery_receipt
    alias_method :delivery_trace, :delivery_receipt

    def delivery_conditions
      delivery_receipt["conditions"]
    end

    def initial_decisions
      delivery_receipt["initial_decisions"]
    end

    def delivery_decisions
      delivery_receipt["delivery_decisions"]
    end

    def delivery_rejection
      delivery_receipt["rejection"]
    end

    def decision_phases
      delivery_receipt["decision_phases"]
    end
    alias_method :delivery_phases, :decision_phases
    alias_method :condition_phases, :decision_phases
    alias_method :evaluation_phases, :decision_phases

    def delivery_status
      delivery_receipt["status"]
    end
    alias_method :delivery_receipt_status, :delivery_status

    def rejected_phase
      delivery_receipt["rejected_phase"]
    end
    alias_method :delivery_rejection_phase, :rejected_phase
    alias_method :delivery_rejection_stage, :rejected_phase

    def withdrawn?
      delivery_status == "withdrawn"
    end
  end
end

ActiveSupport.run_load_hooks :noticed_notification, Noticed::Notification
