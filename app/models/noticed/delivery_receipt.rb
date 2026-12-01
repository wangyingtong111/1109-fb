require "json"

module Noticed
  class DeliveryReceipt
    class << self
      def read(record)
        raw =
          if record.respond_to?(:has_attribute?) && record.has_attribute?(:delivery_receipt)
            record.read_attribute(:delivery_receipt)
          elsif record.instance_variable_defined?(:@delivery_receipt)
            record.instance_variable_get(:@delivery_receipt)
          end

        parse(raw)
      end

      def parse(raw)
        raw = JSON.parse(raw) if raw.is_a?(String)
        (raw || {}).deep_stringify_keys.with_indifferent_access
      rescue JSON::ParserError
        {}.with_indifferent_access
      end

      def record_prepare(record, methods:)
        receipt = read(record)
        receipt["delivery_methods"] ||= {}

        methods.each do |name, result|
          current = receipt["delivery_methods"][name.to_s] || {}
          conditions = merge_conditions(current["conditions"], result[:conditions])
          snapshot = result[:snapshot]

          receipt["delivery_methods"][name.to_s] = current.merge(
            "status" => result[:allowed] ? "prepared" : "skipped",
            "rejected_phase" => result[:allowed] ? nil : "enqueue",
            "conditions" => conditions,
            "prepared_conditions" => snapshot ? snapshot["conditions"] : [],
            "transport" => current["transport"] || {"attempted" => false, "entered" => false}
          )
        end

        persist(record, finalize(receipt))
      end

      def record_delivery(record, delivery_method:, status:, rejected_phase: nil, conditions: [], error: nil)
        receipt = read(record)
        receipt["delivery_methods"] ||= {}
        current = receipt["delivery_methods"][delivery_method.to_s] || {}
        conditions = merge_conditions(current["conditions"], conditions)

        transport =
          if ["withdrawn", "skipped"].include?(status)
            {"attempted" => false, "entered" => false, "reason" => rejected_phase || status}
          elsif status == "failed"
            {"attempted" => true, "entered" => false, "reason" => "adapter_error"}
          else
            {"attempted" => true, "entered" => true}
          end

        receipt["delivery_methods"][delivery_method.to_s] = current.merge(
          "status" => status,
          "rejected_phase" => rejected_phase,
          "conditions" => conditions,
          "transport" => transport,
          "error" => error && {"class" => error.class.name, "message" => error.message}
        )

        persist(record, finalize(receipt))
      end

      private

      def persist(record, receipt)
        if record.respond_to?(:persisted?) && record.persisted? && record.has_attribute?(:delivery_receipt)
          record.update_columns(delivery_receipt: receipt)
        else
          record.instance_variable_set(:@delivery_receipt, receipt)
        end
        receipt
      end

      def merge_conditions(existing, incoming)
        conditions = Array(existing).map { |condition| condition.deep_stringify_keys }
        Array(incoming).each do |condition|
          condition = condition.deep_stringify_keys
          index = conditions.index do |current|
            current["slot"] == condition["slot"] && current["phase"] == condition["phase"]
          end
          index ? conditions[index] = condition : conditions << condition
        end
        conditions
      end

      def finalize(receipt)
        methods = receipt["delivery_methods"].values
        methods.each do |method|
          conditions = method["conditions"] || []
          method["initial_decisions"] = conditions.select { |condition| condition["phase"] == "enqueue" }
          method["delivery_decisions"] = conditions.select { |condition| condition["phase"] == "delivery" && !condition["pending"] }
          method["rejection"] = conditions.find { |condition| condition["rejected"] }
        end

        conditions = methods.flat_map { |method| method["conditions"] || [] }
        statuses = methods.map { |method| method["status"] }
        rejected_condition = conditions.find { |condition| condition["rejected"] }

        receipt["status"] = overall_status(statuses)
        receipt["rejected_phase"] = methods.filter_map { |method| method["rejected_phase"] }.first
        receipt["decision_phases"] = conditions.reject { |condition| condition["pending"] }.map { |condition| condition["phase"] }.compact.uniq
        receipt["pending_phases"] = conditions.select { |condition| condition["pending"] }.map { |condition| condition["phase"] }.compact.uniq
        receipt["phases"] = receipt["decision_phases"]
        receipt["condition_phases"] = receipt["decision_phases"]
        receipt["evaluation_phases"] = receipt["decision_phases"]
        receipt["initial_decisions"] = conditions.select { |condition| condition["phase"] == "enqueue" }
        receipt["delivery_decisions"] = conditions.select { |condition| condition["phase"] == "delivery" && !condition["pending"] }
        receipt["rejection"] = rejected_condition
        receipt["conditions"] = conditions
        receipt
      end

      def overall_status(statuses)
        return "prepared" if statuses.empty?
        return statuses.first if statuses.uniq.one?
        return "failed" if statuses.include?("failed")
        return "withdrawn" if statuses.include?("withdrawn")

        statuses.include?("delivered") ? "delivering" : "prepared"
      end
    end
  end
end
