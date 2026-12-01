# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Recovery
        # Pauses a single active item and persists its recovery credential.
        module PauseService
          module_function

          def pause(item, options = {})
            unless item.persisted? && item.in_list?
              raise Recovery::Error, "Only persisted active list items can be paused with a recovery credential"
            end

            store = Recovery.store_for(item.acts_as_list_class)
            idempotency_key = options[:idempotency_key]
            if idempotency_key
              existing = store.find_credential_by_idempotency_key(idempotency_key)
              existing ||= MemoryStore.instance.find_credential_by_idempotency_key(idempotency_key)
              return Receipts.pause(existing) if existing
            end

            credential = Capture.credential(item, options)

            item.acts_as_list_class.transaction do
              store.save_credential(credential)
              # The explicit credential already carries the neighbour snapshot;
              # do not also leave the process-local legacy episode behind.
              item.remove_from_list(record_recovery: false)
              credential["status"] = "held"
              store.save_credential(credential)
            end

            Receipts.pause(credential)
          rescue ActiveRecord::RecordInvalid
            raise
          end
        end
      end
    end
  end
end
