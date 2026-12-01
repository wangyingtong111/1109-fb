# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Keeps the historical sequence usable:
        #
        #   item.remove_from_list
        #   item.insert_at(current_view_length + 1)
        #
        # A plain removal leaves a process-local neighbour credential.  When
        # the same persisted record is inserted again through the old numeric
        # entry point, the credential is resolved against the *current*
        # identities instead of trusting the drifted integer.  Callers that want
        # the strict numeric contract can use the explicit
        # +pause_from_list!+ / +restore_from_recovery+ API, and +remove_from_list+
        # itself remains the simple compaction removal when recovery is not
        # wanted (pass +record_recovery: false+ or rely on the absence of a
        # matching held credential).
        module Legacy
          module_function

          def remember(item)
            credential = Capture.credential(item, source: "legacy")
            MemoryStore.instance.save_credential(credential)
            credential["token"]
          end

          def active_credential_for(item)
            return nil unless item.persisted? && item.not_in_list?

            credentials = MemoryStore.instance.credentials_for_item(
              item.acts_as_list_class.name,
              Recovery.identity_key(item)
            )
            credentials.reverse.find do |credential|
              credential["source"] == "legacy" && credential["status"] == "held"
            end
          end

          # Yields the raw numeric insertion block.  When a held legacy episode
          # exists the requested integer is treated as a hint only and the
          # neighbour resolver chooses the target.  The credential is consumed
          # (marked restored) only after a successful insertion.
          def wrap_insert(item, requested_position)
            credential = active_credential_for(item)
            return yield(requested_position) unless credential

            resolution = Resolver.resolve(item, credential, position: requested_position)
            if resolution[:review_required]
              credential["receipt"] = resolution[:receipt]
              MemoryStore.instance.save_credential(credential)
              raise Recovery::ReviewRequiredError, resolution[:receipt]
            end

            receipt = resolution[:receipt]
            result = yield(resolution[:target_position])

            if result
              Receipts.finalize(item, receipt)
              credential["status"] = "restored"
              credential["operation_status"] = "applied"
              credential["receipt"] = receipt
              credential["applied_at"] = Time.now.utc.iso8601
              MemoryStore.instance.save_credential(credential)
              item.instance_variable_set(:@acts_as_list_recovery_receipt, receipt)
            end

            result
          end
        end
      end
    end
  end
end
