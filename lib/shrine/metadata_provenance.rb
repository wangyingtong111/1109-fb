# frozen_string_literal: true

require "json"

class Shrine
  # Serializable source ledger for metadata fields.
  #
  # The ledger keeps business values in +UploadedFile#metadata+ and records
  # where each current value came from, which extraction candidates were not
  # selected, and which selection produced the current reading.
  class MetadataProvenance
    SCHEMA_VERSION = 1

    SOURCE_MANUAL = "manual"
    SOURCE_EXTRACTOR = "extractor"
    SOURCE_IMPORT = "import"
    SOURCE_LEGACY = "legacy"
    SOURCE_CLEAR = "clear"

    STATUS_CONFIRMED = "confirmed"
    STATUS_REVOKED = "revoked"
    STATUS_CLEARED = "cleared"
    STATUS_ADOPTED = "adopted"
    STATUS_BLANK = "blank"

    REASON_MANUAL_CONFIRMATION = "manual_confirmation"
    REASON_EXPLICIT_CLEAR = "explicit_clear"
    REASON_STALE_POLICY = "stale_policy_version"
    REASON_STALE_CONFIRMATION = "stale_confirmation_version"

    # An extraction candidate with optional version boundaries.
    class Candidate
      attr_reader :value, :source, :policy_version, :confirmation_version,
                  :id, :round_id, :removal

      def initialize(value = nil, source: SOURCE_EXTRACTOR, policy_version: nil,
                     confirmation_version: nil, id: nil, round_id: nil, removal: false)
        @value = value
        @source = source.to_s
        @policy_version = policy_version
        @confirmation_version = confirmation_version
        @id = id
        @round_id = round_id
        @removal = removal
      end

      def to_h
        {
          "value" => value,
          "source" => source,
          "policy_version" => policy_version,
          "confirmation_version" => confirmation_version,
          "id" => id,
          "round_id" => round_id,
          "removal" => removal
        }.compact
      end
    end

    attr_reader :data

    def initialize(data = nil)
      @data = deep_stringify(data || {})
      @data["schema_version"] ||= SCHEMA_VERSION
      @data["contracts"] ||= {}
      @data["fields"] ||= {}
      @data["receipts"] ||= []
      @data["sequence"] ||= 0
    end

    def to_h
      deep_dup(@data)
    end

    def empty?
      @data["fields"].empty? && @data["contracts"].empty? && @data["receipts"].empty?
    end

    def contracts
      @data["contracts"]
    end

    def fields
      @data["fields"]
    end

    def last_receipt
      receipt_id = @data["last_receipt_id"]
      @data["receipts"].find { |receipt| receipt["id"] == receipt_id } || @data["receipts"].last
    end

    def register_contract(contract)
      return contracts if contract.nil?

      contract = deep_stringify(contract)
      field_contracts = contract["fields"].is_a?(Hash) ? contract["fields"] : contract

      field_contracts.each do |field, options|
        field = field.to_s
        options = options.is_a?(Hash) ? deep_stringify(options) : { "owner" => options.to_s }
        current = contracts[field] ||= {}
        options.each { |key, value| current[key] = value unless value.nil? }
        current["owner"] ||= current["source"] || SOURCE_EXTRACTOR
        current["enforce_policy_version"] = true unless current.key?("enforce_policy_version")
      end

      @data["contract_policy_version"] = contract["policy_version"] if contract.key?("policy_version") && !contract["fields"]
      contracts
    end

    def contract_for(field)
      contracts[field.to_s] || {}
    end

    def field_state(field)
      fields[field.to_s] ||= {
        "current" => nil,
        "confirmations" => [],
        "revocations" => [],
        "clears" => [],
        "candidates" => [],
        "selections" => [],
        "events" => []
      }
    end

    def current(field)
      field_state(field)["current"] || {}
    end

    def confirmation_version(field)
      state = fields[field.to_s]
      current_version = state&.dig("current", "confirmation_version")
      return current_version.to_i if current_version

      versions = Array(state&.[]("confirmations")).map { |item| item["confirmation_version"].to_i }
      versions.max || 0
    end

    def record_confirmation(field, value, source: SOURCE_MANUAL, confirmation_id: nil,
                             confirmation_version: nil, actor: nil, at: nil,
                             origin_file_id: nil, origin_storage: nil, blank: false, **details)
      field = field.to_s
      state = field_state(field)
      version = confirmation_version || confirmation_version(field) + 1
      confirmation = {
        "id" => confirmation_id || next_id("confirmation"),
        "field" => field,
        "value" => value,
        "source" => source.to_s,
        "confirmation_version" => version.to_i,
        "actor" => actor,
        "at" => timestamp(at),
        "origin_file_id" => origin_file_id,
        "origin_storage" => origin_storage&.to_s
      }.merge(deep_stringify(details)).compact

      state["confirmations"] << confirmation
      state["current"] = {
        "value" => value,
        "source" => source.to_s,
        "status" => blank || value == "" ? STATUS_BLANK : STATUS_CONFIRMED,
        "confirmation_id" => confirmation["id"],
        "confirmation_version" => version.to_i,
        "confirmed_at" => confirmation["at"],
        "actor" => actor,
        "origin_file_id" => origin_file_id
      }.compact
      append_event(state, "confirmed", confirmation)
      confirmation
    end

    def revoke_confirmation(field, confirmation_version: nil, reason: nil, actor: nil, at: nil)
      field = field.to_s
      state = field_state(field)
      previous = deep_dup(state["current"] || {})
      version = confirmation_version || confirmation_version(field) + 1
      revocation = {
        "id" => next_id("revocation"),
        "field" => field,
        "confirmation_version" => version.to_i,
        "reason" => reason,
        "actor" => actor,
        "at" => timestamp(at),
        "previous" => previous
      }.compact

      state["revocations"] << revocation
      state["current"] = {
        "value" => nil,
        "source" => previous["source"] || SOURCE_MANUAL,
        "status" => STATUS_REVOKED,
        "confirmation_version" => version.to_i,
        "revocation_id" => revocation["id"],
        "revoked_at" => revocation["at"],
        "reason" => reason,
        "actor" => actor
      }.compact
      append_event(state, "revoked", revocation)
      revocation
    end

    def clear_field(field, source: SOURCE_CLEAR, confirmation_version: nil, reason: nil,
                    actor: nil, at: nil)
      field = field.to_s
      state = field_state(field)
      previous = deep_dup(state["current"] || {})
      version = confirmation_version || confirmation_version(field) + 1
      clear_record = {
        "id" => next_id("clear"),
        "field" => field,
        "source" => source.to_s,
        "confirmation_version" => version.to_i,
        "reason" => reason,
        "actor" => actor,
        "at" => timestamp(at),
        "previous" => previous
      }.compact

      state["clears"] << clear_record
      state["current"] = {
        "value" => nil,
        "source" => SOURCE_CLEAR,
        "status" => STATUS_CLEARED,
        "confirmation_version" => version.to_i,
        "clear_id" => clear_record["id"],
        "cleared_at" => clear_record["at"],
        "reason" => reason,
        "actor" => actor
      }.compact
      append_event(state, "cleared", clear_record)
      clear_record
    end

    def carry_field(field, source_state, origin_file_id:, origin_storage: nil, at: nil)
      field = field.to_s
      state = deep_dup(source_state || {})
      state["carried_from"] = {
        "file_id" => origin_file_id,
        "storage" => origin_storage&.to_s,
        "at" => timestamp(at)
      }.compact
      state["events"] ||= []
      state["events"] << {
        "type" => "carried",
        "field" => field,
        "origin_file_id" => origin_file_id,
        "origin_storage" => origin_storage&.to_s,
        "at" => timestamp(at)
      }.compact
      fields[field] = state
      state
    end

    def apply_candidates(candidates, contract: nil, round_id: nil, policy_version: nil,
                         current_policy_version: nil, expected_versions: nil,
                         candidate_versions: nil, at: nil)
      register_contract(contract)
      expected_versions = deep_stringify(expected_versions) if expected_versions
      candidate_versions = deep_stringify(candidate_versions) if candidate_versions
      round_id ||= next_id("round")
      receipt_id = next_id("receipt")
      receipt = {
        "id" => receipt_id,
        "round_id" => round_id,
        "created_at" => timestamp(at),
        "policy_version" => policy_version,
        "current_policy_version" => current_policy_version,
        "fields" => {},
        "changed_fields" => [],
        "selected" => {},
        "adopted" => {},
        "unadopted" => [],
        "conflicts" => [],
        "selection_ids" => []
      }

      candidates.each do |raw_field, raw_candidate|
        field = raw_field.to_s
        candidate = normalize_candidate(raw_candidate)
        candidate["id"] ||= next_id("candidate")
        candidate["round_id"] ||= round_id

        expected_version = expected_versions&.[](field) || candidate["confirmation_version"]
        candidate_policy = candidate["policy_version"] ||
                           candidate_versions&.[](field)&.dig("policy_version") ||
                           policy_version
        field_contract = contract_for(field)
        actual_policy = field_contract["current_policy_version"] ||
                         field_contract["policy_version"] ||
                         current_policy_version ||
                         @data["contract_policy_version"]

        state = field_state(field)
        current_state = state["current"] || {}
        current_confirmation_version = confirmation_version(field)
        field_result = {
          "field" => field,
          "candidate" => candidate,
          "current" => current_state.slice("value", "source", "status", "confirmation_id", "confirmation_version")
        }

        confirmation_stale = expected_version &&
                             expected_version.to_i != current_confirmation_version.to_i
        policy_stale = policy_mismatch?(candidate_policy, actual_policy, field_contract)
        conflict_reasons = []
        conflict_reasons << REASON_STALE_CONFIRMATION if confirmation_stale
        conflict_reasons << REASON_STALE_POLICY if policy_stale

        if conflict_reasons.any?
          conflict_reason = conflict_reasons.first
          record_candidate(state, candidate, receipt_id, status: "conflict", reason: conflict_reason)
          selection = new_selection(state, receipt_id, round_id, field, candidate,
                                     decision: "rejected", adopted_value: nil, adopted_source: nil,
                                     reason: conflict_reason, at: at,
                                     confirmation_version: current_confirmation_version)
          state["selections"] << selection
          receipt["selection_ids"] << selection["id"]
          field_result.merge!("adopted" => false, "decision" => "rejected",
                              "reason" => conflict_reason, "reasons" => conflict_reasons,
                              "selection_id" => selection["id"])
          receipt["fields"][field] = field_result
          receipt["conflicts"] << {
            "field" => field,
            "reason" => conflict_reason,
            "reasons" => conflict_reasons,
            "candidate_id" => candidate["id"],
            "expected_confirmation_version" => expected_version,
            "current_confirmation_version" => current_confirmation_version,
            "candidate_policy_version" => candidate_policy,
            "actual_policy_version" => actual_policy
          }
          next
        end

        protected_source = current_state["source"].to_s
        protected_status = current_state["status"].to_s
        confirmation_locked = %w[manual import].include?(protected_source) &&
                               !%w[revoked cleared].include?(protected_status)
        explicit_clear = protected_source == SOURCE_CLEAR && protected_status == STATUS_CLEARED

        if confirmation_locked || explicit_clear
          reason = explicit_clear ? REASON_EXPLICIT_CLEAR : REASON_MANUAL_CONFIRMATION
          record_candidate(state, candidate, receipt_id, status: "not_adopted", reason: reason)
          selection = new_selection(state, receipt_id, round_id, field, candidate,
                                     decision: "kept_current",
                                     adopted_value: current_state["value"],
                                     adopted_source: protected_source,
                                     reason: reason, at: at,
                                     confirmation_version: current_confirmation_version)
          state["selections"] << selection
          receipt["selected"][field] = selection
          receipt["selection_ids"] << selection["id"]
          field_result.merge!("adopted" => false, "decision" => "kept_current", "reason" => reason,
                              "selection_id" => selection["id"],
                              "selected_value" => current_state["value"],
                              "selected_source" => protected_source)
          receipt["unadopted"] << {
            "field" => field,
            "reason" => reason,
            "candidate" => candidate,
            "selected" => selection.slice("id", "adopted_value", "adopted_source", "reason")
          }
          receipt["fields"][field] = field_result
          next
        end

        previous_value = current_state["value"]
        selection = new_selection(state, receipt_id, round_id, field, candidate,
                                 decision: "adopted", adopted_value: candidate["value"],
                                 adopted_source: candidate["source"], reason: "selected", at: at,
                                 confirmation_version: current_confirmation_version,
                                 policy_version: candidate_policy)
        state["selections"] << selection
        record_candidate(state, candidate, receipt_id, status: "adopted", reason: "selected")
        state["current"] = {
          "value" => candidate["value"],
          "source" => candidate["source"],
          "status" => candidate["value"] == "" ? STATUS_BLANK : STATUS_ADOPTED,
          "selection_id" => selection["id"],
          "candidate_id" => candidate["id"],
          "policy_version" => candidate_policy,
          "confirmation_version" => current_confirmation_version,
          "selected_at" => selection["at"]
        }.compact

        receipt["selected"][field] = selection
        receipt["selection_ids"] << selection["id"]
        receipt["adopted"][field] = candidate["value"]
        receipt["changed_fields"] << field if previous_value != candidate["value"]
        field_result.merge!("adopted" => true, "decision" => "adopted", "reason" => "selected",
                            "selection_id" => selection["id"], "selected_value" => candidate["value"])
        receipt["fields"][field] = field_result
      end

      receipt["status"] = receipt["conflicts"].empty? ? "applied" : "partial_conflict"
      @data["receipts"] << receipt
      @data["last_receipt_id"] = receipt_id
      receipt
    end

    private

    def next_id(prefix)
      @data["sequence"] += 1
      "#{prefix}-#{@data['sequence']}"
    end

    def timestamp(value)
      return Time.now.utc.strftime("%Y-%m-%dT%H:%M:%SZ") if value.nil?
      return value.iso8601 if value.respond_to?(:iso8601)
      value.to_s
    end

    def append_event(state, type, detail)
      state["events"] << { "type" => type, "at" => detail["at"], "id" => detail["id"] }.compact
    end

    def record_candidate(state, candidate, receipt_id, status:, reason:)
      record = candidate.merge(
        "receipt_id" => receipt_id,
        "status" => status,
        "reason" => reason,
        "recorded_at" => Time.now.utc.strftime("%Y-%m-%dT%H:%M:%SZ")
      )
      state["candidates"] << record
      record
    end

    def new_selection(state, receipt_id, round_id, field, candidate, decision:, adopted_value:,
                      adopted_source:, reason:, at:, confirmation_version:, policy_version: nil)
      {
        "id" => next_id("selection"),
        "receipt_id" => receipt_id,
        "round_id" => round_id,
        "field" => field,
        "decision" => decision,
        "adopted_value" => adopted_value,
        "adopted_source" => adopted_source,
        "reason" => reason,
        "candidate_id" => candidate["id"],
        "policy_version" => policy_version,
        "confirmation_version" => confirmation_version,
        "at" => timestamp(at)
      }.compact
    end

    def policy_mismatch?(result_policy, actual_policy, contract)
      return false if contract["enforce_policy_version"] == false
      return false if result_policy.nil? || actual_policy.nil?
      result_policy.to_s != actual_policy.to_s
    end

    def normalize_candidate(raw)
      return deep_stringify(raw.to_h) if raw.is_a?(Candidate)

      if raw.is_a?(Hash) && descriptor_hash?(raw)
        candidate = deep_stringify(raw)
        candidate = candidate["candidate"] if candidate["candidate"].is_a?(Hash) && !candidate.key?("value")
        candidate["source"] ||= SOURCE_EXTRACTOR
        candidate
      else
        { "value" => deep_dup(raw), "source" => SOURCE_EXTRACTOR }
      end
    end

    def descriptor_hash?(raw)
      raw.keys.any? { |key| %w[value source policy_version confirmation_version id round_id removal].include?(key.to_s) }
    end

    def deep_stringify(value)
      case value
      when Hash
        value.each_with_object({}) do |(key, item), result|
          result[key.to_s] = deep_stringify(item)
        end
      when Array
        value.map { |item| deep_stringify(item) }
      else
        value
      end
    end

    def deep_dup(value)
      case value
      when Hash
        value.each_with_object({}) { |(key, item), result| result[key] = deep_dup(item) }
      when Array
        value.map { |item| deep_dup(item) }
      else
        value
      end
    end
  end
end
