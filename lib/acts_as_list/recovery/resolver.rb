# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Resolves a paused credential against the current active list.
        #
        # The resolver never writes positions.  It returns the absolute position
        # that the existing insertion machinery should use plus a receipt that
        # explains which neighbour evidence produced it.  The priority is:
        #
        # 1. An explicit reviewed direction / manual position supplied by the
        #    operator.
        # 2. Both original neighbours still active and in their original order:
        #    insert between them (anchor on the current right neighbour).
        # 3. Exactly one original neighbour surviving: place on the requested
        #    side (or the natural side when no direction was given).
        # 4. Both neighbours active but their relative order changed: return a
        #    +review_required+ result without mutating the list.
        # 5. No neighbour survives: use the configured fallback (default bottom)
        #    or demand review.
        module Resolver
          module_function

          def resolve(item, credential, options = {})
            left_state = neighbor_state(credential["left"], credential["scope"])
            right_state = neighbor_state(credential["right"], credential["scope"])
            direction = normalize_direction(options[:direction] || options[:placement] || options[:anchor_direction])

            if options[:manual_position]
              target = options[:manual_position].to_i
              return success(item, credential, options, target, "explicit_position",
                             "manual position #{target}", left_state, right_state, true)
            end

            return resolve_direction(item, credential, options, direction, left_state, right_state) if direction

            if left_state["available"] && right_state["available"]
              if left_state["position"] < right_state["position"]
                target = right_state["position"]
                decision = {
                  "strategy" => "between_surviving_original_neighbors",
                  "insert_before" => summary(right_state),
                  "bounded_after" => summary(left_state)
                }
                return success(item, credential, options, target,
                               "between_original_neighbors", decision, left_state, right_state)
              end

              receipt = Receipts.review(
                credential,
                "neighbor_order_changed",
                "The original left and right neighbors both remain active but their relative order has changed; choose a reviewed direction.",
                { "left" => left_state, "right" => right_state },
                options
              )
              return { review_required: true, receipt: receipt }
            end

            if left_state["available"]
              target = left_state["position"] + 1
              decision = {
                "strategy" => "after_surviving_left_neighbor",
                "insert_after" => summary(left_state)
              }
              return success(item, credential, options, target,
                             "after_left", decision, left_state, right_state)
            end

            if right_state["available"]
              target = right_state["position"]
              decision = {
                "strategy" => "before_surviving_right_neighbor",
                "insert_before" => summary(right_state)
              }
              return success(item, credential, options, target,
                             "before_right", decision, left_state, right_state)
            end

            fallback = options[:when_no_neighbors] || options[:fallback] || :bottom
            case fallback
            when :top, "top"
              target = item.acts_as_list_top
              strategy = "fallback_top"
            when :bottom, "bottom"
              target = item.send(:bottom_position_in_list).to_i + 1
              strategy = "fallback_bottom"
            when Integer
              target = fallback
              strategy = "fallback_integer"
            when :raise, "raise", :review, "review"
              receipt = Receipts.review(
                credential,
                "no_surviving_neighbors",
                "Neither original neighbor is active in the credential's queue; a fallback direction is required.",
                { "left" => left_state, "right" => right_state },
                options
              )
              return { review_required: true, receipt: receipt }
            else
              raise Recovery::Error, "Unsupported no-neighbor fallback: #{fallback.inspect}"
            end

            decision = { "strategy" => strategy, "fallback" => fallback.to_s }
            success(item, credential, options, target, strategy, decision, left_state, right_state)
          end

          def resolve_direction(item, credential, options, direction, left_state, right_state)
            case direction
            when "after_left"
              return reference_required(credential, options, direction, "left", left_state) unless left_state["available"]
              target = left_state["position"] + 1
              decision = { "strategy" => "reviewed_after_left", "insert_after" => summary(left_state), "reviewed" => true }
              success(item, credential, options, target, direction, decision, left_state, right_state, true)
            when "before_left"
              return reference_required(credential, options, direction, "left", left_state) unless left_state["available"]
              target = left_state["position"]
              decision = { "strategy" => "reviewed_before_left", "insert_before" => summary(left_state), "reviewed" => true }
              success(item, credential, options, target, direction, decision, left_state, right_state, true)
            when "before_right"
              return reference_required(credential, options, direction, "right", right_state) unless right_state["available"]
              target = right_state["position"]
              decision = { "strategy" => "reviewed_before_right", "insert_before" => summary(right_state), "reviewed" => true }
              success(item, credential, options, target, direction, decision, left_state, right_state, true)
            when "after_right"
              return reference_required(credential, options, direction, "right", right_state) unless right_state["available"]
              target = right_state["position"] + 1
              decision = { "strategy" => "reviewed_after_right", "insert_after" => summary(right_state), "reviewed" => true }
              success(item, credential, options, target, direction, decision, left_state, right_state, true)
            else
              raise Recovery::Error, "Unsupported recovery direction: #{direction.inspect}"
            end
          end

          # Re-check one captured reference against the current database state.
          def neighbor_state(reference, expected_scope)
            return { "available" => false, "reason" => "absent", "reference" => nil } if reference.nil?

            record = Recovery.find_record(reference)
            if record.nil?
              return compact_reference(reference).merge(
                "available" => false, "reason" => "record_missing"
              )
            end

            current_scope = Recovery.scope_key(record) rescue nil
            if current_scope != expected_scope
              return compact_reference(reference).merge(
                "available" => false,
                "reason" => "in_other_queue",
                "current_scope" => current_scope
              )
            end

            if record.current_position.nil?
              return compact_reference(reference).merge(
                "available" => false, "reason" => "still_paused"
              )
            end

            state = Recovery.reference_from_record(record)
            state["available"] = true
            state["reason"] = "active"
            state
          end

          def success(item, credential, options, target, strategy, decision, left_state, right_state, reviewed = false)
            receipt = Receipts.restore_base(credential, options)
            unavailable = [left_state, right_state].reject { |state| state["available"] }
            receipt["resolution"] = {
              "strategy" => strategy,
              "target_position" => target,
              "reviewed" => reviewed,
              "decision" => decision,
              "bounds" => { "left" => left_state, "right" => right_state },
              "unavailable_refs" => unusable_summary(unavailable)
            }
            receipt["unusable_references"] = unusable_summary(unavailable)
            { target_position: target, receipt: receipt }
          end

          def reference_required(credential, options, direction, side, state)
            receipt = Receipts.rejected(
              credential,
              "reference_unavailable",
              "The selected #{side} reference is not active in the credential's queue.",
              "selected_direction" => direction,
              "selected_reference_state" => state
            )
            { review_required: true, receipt: receipt }
          end

          def normalize_direction(value)
            return nil if value.nil?
            value = value.to_s
            aliases = {
              "after-left" => "after_left", "after left" => "after_left",
              "before-left" => "before_left", "before left" => "before_left",
              "after-right" => "after_right", "after right" => "after_right",
              "before-right" => "before_right", "before right" => "before_right"
            }
            aliases[value] || value
          end

          def summary(state)
            return nil unless state.is_a?(Hash)
            {
              "key" => state["key"],
              "label" => state["label"],
              "position" => state["position"],
              "class" => state["class"] || state["item_class"]
            }
          end

          def compact_reference(reference)
            {
              "key" => reference["key"],
              "label" => reference["label"],
              "class" => reference["class"] || reference["item_class"]
            }
          end

          def unusable_summary(states)
            Array(states).map do |state|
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
