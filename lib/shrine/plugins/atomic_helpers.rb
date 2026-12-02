# frozen_string_literal: true

class Shrine
  class AttachmentChanged < Error
  end

  module Plugins
    # Documentation can be found on https://shrinerb.com/docs/plugins/atomic_helpers
    class AtomicHelpers
      module AttacherClassMethods
        # Retrieves the attacher from the given entity/model and verifies that
        # the attachment hasn't changed. It raises `Shrine::AttachmentChanged`
        # exception if the attached file doesn't match.
        #
        #     Shrine::Attacher.retrieve(model: photo, name: :image, file: file_data)
        #     #=> #<ImageUploader::Attacher>
        def retrieve(model: nil, entity: nil, name:, file:, **)
          fail ArgumentError, "either :model or :entity is required" unless model || entity

          record = model || entity

          attacher   = record.send(:"#{name}_attacher", **) if record.respond_to?(:"#{name}_attacher")
          attacher ||= from_model(record, name, **) if model
          attacher ||= from_entity(record, name, **) if entity

          if attacher.file != attacher.uploaded_file(file)
            fail Shrine::AttachmentChanged, "attachment has changed"
          end

          attacher
        end
      end

      module AttacherMethods
        # Like #promote, but additionally persists the promoted file
        # atomically. You need to specify `:reload` and `:persist` strategies
        # when calling the method:
        #
        #     attacher.abstract_atomic_promote(
        #       reload:  reload_strategy,
        #       persist: persist_strategy,
        #     )
        #
        # This more convenient to use with concrete persistence plugins, which
        # provide defaults for reloading and persistence.
        def abstract_atomic_promote(reload:, persist:, **, &)
          original_file = file
          has_derivatives    = respond_to?(:derivatives, true)
          original_derivatives = has_derivatives ? derivatives.dup : nil

          promote(**)
          promoted_file     = file
          promoted_derivatives = has_derivatives ? derivatives.dup : nil

          begin
            abstract_atomic_persist(original_file, reload:, persist:, &)
            promoted_file
          rescue Shrine::AttachmentChanged
            # Another process has changed the attachment in the meantime, so
            # the promoted files never became the current version and are
            # cleaned up without touching the now-current attachment.
            destroy_promoted(promoted_file, promoted_derivatives)
            raise
          rescue => exception
            # Persistence was rejected, so the promotion was never confirmed.
            # Restore the still-cached attachment so it stays visible and can
            # be retried, and discard only the uncommitted promoted uploads.
            restore_attachment(original_file, original_derivatives)
            destroy_promoted(promoted_file, promoted_derivatives)
            raise exception
          end
        end

        # Reloads the record to check whether the attachment has changed. If it
        # hasn't, it persists the record. Otherwise it raises
        # `Shrine::AttachmentChanged` exception.
        #
        #     attacher.abstract_atomic_persist(
        #       reload:  reload_strategy,
        #       persist: persist_strategy,
        #     )
        #
        # This more convenient to use with concrete persistence plugins, which
        # provide defaults for reloading and persistence.
        def abstract_atomic_persist(original_file = file, reload:, persist:)
          abstract_reload(reload) do |attacher|
            if attacher && attacher.file != original_file
              fail Shrine::AttachmentChanged, "attachment has changed"
            end

            yield attacher if block_given?

            abstract_persist(persist)
          end
        end

        # Return only needed main file data, without the metadata. This allows
        # you to avoid bloating your background job payload when you have
        # derivatives or lots of metadata, by only sending data you need for
        # atomic persitence.
        #
        #     attacher.file_data #=> { "id" => "abc123.jpg", "storage" => "store" }
        def file_data
          file!.data.reject { |key, _| key == "metadata" }
        end

        protected

        # Restores the attachment to the file and derivatives it had before the
        # promotion, keeping it in its unconfirmed (cached) state.
        def restore_attachment(original_file, original_derivatives)
          @file = original_file
          set_derivatives(original_derivatives) unless original_derivatives.nil?
          write if respond_to?(:write, true)
        end

        # Deletes files uploaded during an uncommitted promotion without going
        # through #destroy_attached, which would delete the currently attached
        # (possibly concurrently changed) version instead.
        def destroy_promoted(promoted_file, promoted_derivatives)
          promoted_file&.delete
          map_derivative(promoted_derivatives) { |_, derivative| derivative.delete } unless promoted_derivatives.nil?
        end

        # Calls the reload strategy and yields a reloaded attacher from the
        # reloaded record.
        def abstract_reload(strategy)
          return yield if strategy == false

          strategy.call do |record|
            reloaded_attacher = dup
            reloaded_attacher.load_entity(record, name)

            yield reloaded_attacher
          end
        end

        # Calls the persist strategy.
        def abstract_persist(strategy)
          return if strategy == false

          strategy.call
        end
      end
    end

    register_plugin(:atomic_helpers, AtomicHelpers)
  end
end
