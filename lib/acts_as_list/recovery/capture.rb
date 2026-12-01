# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Builds the immutable-at-pause neighbour snapshot stored in a credential.
        module Capture
          module_function

          def credential(item, options = {})
            list_class = item.acts_as_list_class
            token = options[:token] || Recovery.new_token("pause")

            {
              "token" => token,
              "plan_token" => options[:plan_token],
              "list_class" => list_class.name,
              "item_class" => item.class.name,
              "item_key" => Recovery.identity_key(item),
              "item_label" => Recovery.safe_label(item),
              "scope" => Recovery.scope_key(item),
              "position_before" => item.current_position,
              "left" => Recovery.reference_from_record(item.higher_item, "left"),
              "right" => Recovery.reference_from_record(item.lower_item, "right"),
              "sequence" => Recovery.active_sequence(item),
              "relations" => options[:relations] || [],
              "group_index" => options[:group_index],
              "group_size" => options[:group_size],
              "status" => "held",
              "source" => options[:source] || "pause",
              "direction" => options[:direction],
              "idempotency_key" => options[:idempotency_key],
              "operation_status" => "pending",
              "receipt" => nil,
              "applied_at" => nil,
              "created_at" => Time.now.utc
            }
          end

          # Ordering edges between adjacent members of a paused group.  These
          # edges record the pre-pause relation (e.g. B was immediately before C
          # and B's right reference was C) independently of the integer slots.
          def group_relations(credentials, ordered_items)
            ordered_items.each_cons(2).map.with_index do |_pair, index|
              current = credentials[index]
              following = credentials[index + 1]
              {
                "from_token" => current["token"],
                "to_token" => following["token"],
                "from_key" => current["item_key"],
                "to_key" => following["item_key"],
                "from_label" => current["item_label"],
                "to_label" => following["item_label"],
                "relation" => "before",
                "kind" => "paused_group_order"
              }
            end
          end
        end
      end
    end
  end
end
