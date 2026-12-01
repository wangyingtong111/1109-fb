# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Coordinates recovery of a group of paused items (for example adjacent
        # B and C paused together).  A plan owns one credential per item plus the
        # pre-pause ordering edges; restoring a plan is resumable: credentials
        # already restored are reported idempotently and are never submitted
        # again, while a failed plan can be retried from the staged relations.
        module PlanService
          module_function

          def pause_group(list_class, items, options = {})
            records = Array(items)
            raise Recovery::Error, "A recovery group requires at least one item" if records.empty?

            records.each do |item|
              unless item.persisted? && item.in_list?
                raise Recovery::Error, "Every item in a recovery group must be an active persisted list item"
              end
            end

            scope = Recovery.scope_key(records.first)
            unless records.all? { |item| Recovery.scope_key(item) == scope }
              raise Recovery::ScopeMismatchError, "A recovery group cannot span different list scopes"
            end

            # True position at the moment of this pause decides the group order;
            # the tie-break on primary key only makes the sort deterministic.
            ordered = records.sort_by do |item|
              [item.current_position.to_i, Recovery.identity_key(item).values.first.to_s]
            end

            plan_token = options[:plan_token] || Recovery.new_token("plan")
            idempotency_key = options[:idempotency_key]

            credentials = ordered.each_with_index.map do |item, index|
              credential_options = {
                plan_token: plan_token,
                group_index: index,
                group_size: ordered.size,
                source: "pause_group"
              }
              if idempotency_key
                credential_options[:idempotency_key] =
                  "#{idempotency_key}:#{Recovery.canonical_json(Recovery.identity_key(item))}"
              end
              Capture.credential(item, credential_options)
            end

            relations = Capture.group_relations(credentials, ordered)
            credentials.each { |credential| credential["relations"] = relations }

            plan = {
              "token" => plan_token,
              "list_class" => list_class.name,
              "scope" => scope,
              "status" => "staged",
              "credential_tokens" => credentials.map { |credential| credential["token"] },
              "idempotency_key" => idempotency_key,
              "receipt" => nil,
              "error" => nil,
              "relations" => relations,
              "created_at" => Time.now.utc
            }

            store = Recovery.store_for(list_class)
            list_class.transaction do
              store.save_plan(plan)
              credentials.each { |credential| store.save_credential(credential) }

              # Remove from the tail of the group backwards so compacting lower
              # positions does not disturb the captured neighbour identities.
              ordered.reverse_each do |item|
                item.remove_from_list(record_recovery: false)
              end

              credentials.each { |credential| store.save_credential(credential) }
              plan["status"] = "held"
              store.save_plan(plan)
            end

            {
              "schema" => Receipts::PLAN_SCHEMA,
              "status" => "held",
              "plan_token" => plan_token,
              "list_class" => list_class.name,
              "scope" => scope,
              "credentials" => credentials.map { |credential| Receipts.pause(credential) },
              "relations" => relations,
              "recorded_at" => Receipts.timestamp
            }
          end

          def restore_plan(list_class, plan_ref, options = {})
            plan = load_plan(list_class, plan_ref)
            store = Recovery.store_for(list_class)
            results = []

            Array(plan["credential_tokens"]).each do |token|
              credential = store.find_credential(token) || Recovery.find_credential(token, list_class)
              next unless credential

              if credential["status"] == "restored" && credential["receipt"]
                receipt = credential["receipt"].dup
                receipt["idempotent"] = true
                results << receipt
                plan["receipt"] = Receipts.plan(plan, results)
                store.save_plan(plan)
                next
              end

              begin
                receipt = RestoreService.restore(nil, credential, options.merge(internal: true))
              rescue StandardError => error
                error_receipt = {
                  "schema" => Receipts::RESTORE_SCHEMA,
                  "status" => "failed",
                  "credential_token" => token,
                  "plan_token" => plan["token"],
                  "message" => "#{error.class.name}: #{error.message}"
                }
                results << error_receipt
                plan["status"] = "failed"
                plan["error"] = error_receipt["message"]
                plan["receipt"] = Receipts.plan(plan, results, "failed")
                store.save_plan(plan)
                return plan["receipt"]
              end

              results << receipt
              plan["receipt"] = Receipts.plan(plan, results)
              store.save_plan(plan)
            end

            receipt = Receipts.plan(plan, results)
            plan["status"] = receipt["status"]
            plan["receipt"] = receipt
            plan["error"] = nil if receipt["status"] == "completed"
            store.save_plan(plan)
            receipt
          end

          def restore_plan!(list_class, plan_ref, options = {})
            receipt = restore_plan(list_class, plan_ref, options)
            return receipt if receipt["status"] == "completed"

            if receipt["status"] == "review_required"
              raise ReviewRequiredError, receipt
            end
            raise Recovery::Error, receipt["message"] || "Recovery plan did not complete"
          end

          def load_plan(list_class, plan_ref)
            return plan_ref if plan_ref.is_a?(Hash) && plan_ref["token"]

            token = plan_ref.to_s
            plan = Recovery.store_for(list_class).find_plan(token) ||
                   MemoryStore.instance.find_plan(token) ||
                   (DatabaseStore.table_exists? ? DatabaseStore.for(list_class).find_plan(token) : nil)
            raise UnknownCredentialError, "Unknown recovery plan: #{token.inspect}" unless plan
            plan
          end
        end
      end
    end
  end
end
