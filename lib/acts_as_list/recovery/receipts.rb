# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Builds the explainable receipts returned by pause / restore / plan
        # operations.  Receipts are plain JSON-safe hashes so callers can log
        # them, render them on a review notice or persist them alongside the
        # credential.
        module Receipts
          module_function

          PAUSE_SCHEMA = "acts_as_list.pause_receipt/1"
          RESTORE_SCHEMA = "acts_as_list.restore_receipt/1"
          PLAN_SCHEMA = "acts_as_list.recovery_plan_receipt/1"

          def pause(credential)
            {
              "schema" => PAUSE_SCHEMA,
              "status" => "held",
              "credential_token" => credential["token"],
              "plan_token" => credential["plan_token"],
              "list_class" => credential["list_class"],
              "item" => item_reference(credential),
              "position_before" => credential["position_before"],
              "original_neighbors" => {
                "left" => credential["left"],
                "right" => credential["right"]
              },
              "group_relations" => credential["relations"] || [],
              "idempotency_key" => credential["idempotency_key"],
              "recorded_at" => timestamp,
              "message" => "Item is paused and excluded from the active list; retain the credential token for recovery."
            }
          end

          def restore_base(credential, options = {})
            {
              "schema" => RESTORE_SCHEMA,
              "status" => "planned",
              "credential_token" => credential["token"],
              "plan_token" => credential["plan_token"],
              "list_class" => credential["list_class"],
              "item" => item_reference(credential),
              "requested_position" => options[:position] || options["position"],
              "direction_requested" => options[:direction] || options["direction"],
              "resolved_at" => timestamp
            }
          end

          # Called after the item has been inserted.  The actual adjacency is
          # re-read from the database so the receipt states which neighbour
          # relation the restore really produced.
          def finalize(item, receipt)
            receipt["status"] = "restored"
            receipt["final_position"] = item.current_position
            receipt["actual_adjacency"] = {
              "higher" => Recovery.reference_from_record(item.higher_item, "higher"),
              "lower" => Recovery.reference_from_record(item.lower_item, "lower")
            }
            receipt["applied_relation"] = applied_relation(receipt)
            receipt["restored_at"] = timestamp
            receipt
          end

          def review(credential, reason, message, current = {}, options = {})
            receipt = restore_base(credential, options)
            receipt.merge!(
              "status" => "review_required",
              "reason" => reason,
              "message" => message,
              "original_neighbors" => {
                "left" => credential["left"],
                "right" => credential["right"]
              },
              "current_neighbors" => current,
              "unusable_references" => unusable_references(current),
              "resolved_at" => timestamp
            )
          end

          def rejected(credential, status, message, details = {})
            receipt = restore_base(credential)
            receipt.merge!(details)
            receipt["status"] = status
            receipt["reason"] = status
            receipt["message"] = message
            receipt["unusable_references"] = details["unusable_references"] ||
              unusable_references(details["selected_reference_state"] || details["resolution"])
            receipt["resolution"] ||= {}
            receipt["resolution"]["unavailable_refs"] ||= receipt["unusable_references"]
            receipt
          end

          def plan(plan, results, status = nil)
            status ||=
              if results.all? { |receipt| receipt["status"] == "restored" || receipt["idempotent"] }
                "completed"
              elsif results.any? { |receipt| receipt["status"] == "review_required" }
                "review_required"
              else
                "partial"
              end

            {
              "schema" => PLAN_SCHEMA,
              "status" => status,
              "plan_token" => plan["token"],
              "list_class" => plan["list_class"],
              "results" => results,
              "credential_tokens" => plan["credential_tokens"],
              "unusable_references" => results.flat_map { |receipt| receipt&.[]("unusable_references") || [] }.compact.uniq,
              "recorded_at" => timestamp
            }
          end

          def item_reference(credential)
            {
              "key" => credential["item_key"],
              "label" => credential["item_label"],
              "class" => credential["item_class"] || credential["list_class"]
            }
          end

          def timestamp
            Time.now.utc.iso8601
          end

          # Summarise the relation that the insertion actually used, e.g.
          # {kind: "between", after: {label: "A"}, before: {label: "C"}}.
          def self.applied_relation(receipt)
            adjacency = receipt["actual_adjacency"] || {}
            higher = adjacency["higher"]
            lower = adjacency["lower"]

            relation =
              if higher && lower
                "between_#{label_of(higher)}_and_#{label_of(lower)}"
              elsif higher
                "after_#{label_of(higher)}"
              elsif lower
                "before_#{label_of(lower)}"
              else
                "alone_in_list"
              end

            {
              "kind" => higher && lower ? "between" : (higher ? "after" : (lower ? "before" : "none")),
              "after" => compact_ref(higher),
              "before" => compact_ref(lower),
              "description" => relation
            }
          end

          def self.label_of(reference)
            reference["label"] || reference["key"]&.values&.first&.to_s || "item"
          end

          def self.compact_ref(reference)
            return nil unless reference.is_a?(Hash)
            { "key" => reference["key"], "label" => reference["label"], "class" => reference["class"] || reference["item_class"] }
          end

          # Collect neighbour references that could not be used and why.  This
          # lets a receipt point at the exact stale anchor (for example an old
          # right neighbour that has since been accepted by another queue).
          def self.unusable_references(payload)
            states =
              case payload
              when Hash
                if payload.key?("unavailable_refs")
                  Array(payload["unavailable_refs"])
                elsif payload.key?("available")
                  [payload]
                else
                  []
                end
              else
                []
              end

            states.reject { |state| state["available"] }.map do |state|
              {
                "key" => state["key"],
                "label" => state["label"],
                "class" => state["class"] || state["item_class"],
                "reason" => state["reason"],
                "current_scope" => state["current_scope"]
              }
            end
          end
        end
      end
    end
  end
end
