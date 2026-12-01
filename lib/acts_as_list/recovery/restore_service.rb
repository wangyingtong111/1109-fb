# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Restores one item from a recovery credential.  Expected outcomes
        # (review required, scope mismatch, reference unusable, already restored)
        # are returned as receipt hashes; the bang variant raises the matching
        # Recovery error carrying the same receipt.
        module RestoreService
          module_function

          def restore(receiver, credential_ref, options = {})
            credential = load_credential(receiver, credential_ref, options)
            return credential if credential.is_a?(Hash) && credential["__error_receipt__"]

            unless options[:internal]
              attempted_scope = attempted_scope_key(receiver, options)
              if attempted_scope && attempted_scope != credential["scope"]
                receipt = Receipts.rejected(
                  credential,
                  "scope_mismatch",
                  "The recovery credential belongs to another list queue; no member in the attempted queue was changed.",
                  "attempted_scope" => attempted_scope,
                  "credential_scope" => credential["scope"]
                )
                persist_receipt(credential, receipt)
                return receipt
              end
            end

            if credential["status"] == "restored" && credential["receipt"]
              receipt = credential["receipt"].dup
              receipt["idempotent"] = true
              return receipt
            end

            reference = {
              "key" => credential["item_key"],
              "class" => credential["list_class"],
              "item_class" => credential["item_class"] || credential["list_class"]
            }
            target = Recovery.find_record(reference)
            unless target
              receipt = Receipts.rejected(
                credential,
                "item_missing",
                "The application record referenced by the recovery credential no longer exists."
              )
              persist_receipt(credential, receipt)
              return receipt
            end

            if target.in_list?
              current_scope = Recovery.scope_key(target) rescue nil
              if current_scope != credential["scope"]
                unusable = unusable_anchor_summary(credential)
                receipt = Receipts.rejected(
                  credential,
                  "accepted_in_other_queue",
                  "The paused record is already active in another queue and cannot be restored into the credential's queue.",
                  "current_scope" => current_scope,
                  "credential_scope" => credential["scope"],
                  "unusable_references" => unusable
                )
                credential["status"] = "blocked"
                persist_receipt(credential, receipt)
                return receipt
              end

              receipt = Receipts.restore_base(credential, options)
              Receipts.finalize(target, receipt)
              receipt["idempotent"] = true
              credential["status"] = "restored"
              persist_receipt(credential, receipt)
              return receipt
            end

            resolution = Resolver.resolve(target, credential, options)
            if resolution[:review_required]
              receipt = resolution[:receipt]
              persist_receipt(credential, receipt)
              return receipt
            end

            receipt = resolution[:receipt]
            target.acts_as_list_class.transaction do
              target.send(:insert_at_position_raw, resolution[:target_position], true)
            end

            Receipts.finalize(target, receipt)
            credential["status"] = "restored"
            credential["operation_status"] = "applied"
            credential["receipt"] = receipt
            credential["applied_at"] = Time.now.utc.iso8601
            store_for(credential, target).save_credential(credential)
            receipt
          end

          def restore!(receiver, credential_ref, options = {})
            receipt = restore(receiver, credential_ref, options)
            case receipt["status"]
            when "restored"
              receipt
            when "review_required", "reference_unavailable"
              raise ReviewRequiredError, receipt
            when "scope_mismatch"
              raise ScopeMismatchError, receipt
            else
              raise Recovery::Error, receipt["message"] || "Recovery could not be completed"
            end
          end

          def load_credential(receiver, credential_ref, options)
            return credential_ref if credential_ref.is_a?(Hash) && credential_ref["token"]

            token = credential_ref
            if token.nil? && receiver.is_a?(ActiveRecord::Base)
              store = Recovery.store_for(receiver.acts_as_list_class)
              credentials = store.credentials_for_item(
                receiver.acts_as_list_class.name,
                Recovery.identity_key(receiver)
              )
              credential = credentials.reverse.find { |entry| entry["status"] == "held" }
              return credential if credential
            end

            list_class = options[:list_class] ||
                         (receiver.is_a?(ActiveRecord::Base) ? receiver.acts_as_list_class : nil)
            credential = Recovery.find_credential(token.to_s, list_class) if token
            raise UnknownCredentialError, "Unknown recovery credential: #{token.inspect}" unless credential
            credential
          end

          def attempted_scope_key(receiver, options)
            return Recovery.canonical_json(options[:scope]) if options[:scope]
            return Recovery.scope_key(receiver) if receiver.is_a?(ActiveRecord::Base)
            nil
          end

          def persist_receipt(credential, receipt)
            credential["receipt"] = receipt
            store =
              if credential["list_class"] && Object.const_defined?(credential["list_class"])
                Recovery.store_for(credential["list_class"].constantize)
              else
                MemoryStore.instance
              end
            store.save_credential(credential)
          rescue StandardError
            MemoryStore.instance.save_credential(credential)
          end

          def store_for(credential, target)
            Recovery.store_for(target.acts_as_list_class)
          end

          # Name the old neighbour anchors that can no longer be used when the
          # paused item itself has been accepted by a different queue.
          def unusable_anchor_summary(credential)
            [credential["left"], credential["right"]].compact.map do |reference|
              {
                "key" => reference["key"],
                "label" => reference["label"],
                "class" => reference["class"] || reference["item_class"],
                "reason" => "anchor_queue_changed",
                "role" => reference["role"]
              }
            end
          end
        end
      end
    end
  end
end
