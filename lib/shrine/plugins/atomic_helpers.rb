# frozen_string_literal: true

class Shrine
  class AttachmentChanged < Error
  end

  # Raised when a background job payload doesn't carry attachment version
  # information, and it cannot be reliably determined whether the attachment
  # still matches the one the job was enqueued with. Unlike
  # `Shrine::AttachmentChanged`, this indicates a temporary uncertainty, so
  # it's safe for the job backend to retry the job.
  class AttachmentVersionUnknown < Error
  end

  module Plugins
    # Documentation can be found on https://shrinerb.com/docs/plugins/atomic_helpers
    class AtomicHelpers
      def self.configure(uploader, legacy_version: :fallback, **)
        uploader.opts[:atomic_helpers] ||= {}
        uploader.opts[:atomic_helpers][:legacy_version] = legacy_version
      end

      # Returns whether the current attached file no longer matches the file
      # referenced by a background job payload. Files uploaded to the same
      # location are distinguished by their version identifier, so replacing
      # the file at the same storage key is detected. When the referenced
      # file data carries no version information (jobs enqueued before
      # versioned file data was introduced), the `:legacy_version` strategy
      # is applied.
      def self.attachment_changed?(current_file, referenced_file, legacy_version: :fallback)
        return false if current_file.nil? && referenced_file.nil?
        return true if current_file.nil? || referenced_file.nil?
        return true if current_file != referenced_file

        if current_file.version && referenced_file.version
          current_file.version != referenced_file.version
        else
          legacy_attachment_changed?(current_file, referenced_file, strategy: legacy_version)
        end
      end

      # Handles file references that don't carry version information on both
      # sides, according to the configured `:legacy_version` strategy:
      #
      # * `:fallback` - falls back to comparing only location and storage
      # * `:strict` - raises `Shrine::AttachmentVersionUnknown`
      # * callable - calls the application-declared check with the referenced
      #   and current file; `true` means the files match, `false` means they
      #   don't, and `nil` means it cannot be reliably determined, in which
      #   case `Shrine::AttachmentVersionUnknown` is raised
      def self.legacy_attachment_changed?(current_file, referenced_file, strategy:)
        case strategy
        when :fallback
          false
        when :strict
          fail Shrine::AttachmentVersionUnknown,
            "attachment version cannot be determined (file reference carries no version information); the job can be safely retried"
        when Proc
          case strategy.call(referenced_file, current_file)
          when true  then false
          when false then true
          else
            fail Shrine::AttachmentVersionUnknown,
              "attachment version could not be reliably determined; the job can be safely retried"
          end
        else
          fail Error, "unknown :legacy_version strategy: #{strategy.inspect}"
        end
      end

      # Returns the configured `:legacy_version` strategy.
      def self.legacy_version_strategy(shrine_class)
        shrine_class.opts.fetch(:atomic_helpers, {})[:legacy_version] || :fallback
      end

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

          referenced_file = attacher.uploaded_file(file)
          legacy_version  = AtomicHelpers.legacy_version_strategy(attacher.shrine_class)

          if AtomicHelpers.attachment_changed?(attacher.file, referenced_file, legacy_version:)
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

          result = promote(**)

          begin
            abstract_atomic_persist(original_file, reload:, persist:, &)
            result
          rescue Shrine::AttachmentChanged
            destroy_attached
            raise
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
            if attacher && AtomicHelpers.attachment_changed?(attacher.file, original_file, legacy_version: AtomicHelpers.legacy_version_strategy(shrine_class))
              fail Shrine::AttachmentChanged, "attachment has changed"
            end

            yield attacher if block_given?

            abstract_persist(persist)
          end
        end

        # Return only needed main file data, without the metadata. This allows
        # you to avoid bloating your background job payload when you have
        # derivatives or lots of metadata, by only sending data you need for
        # atomic persitence. The file version is included, so that the job can
        # verify the attachment hasn't been replaced at the same location.
        #
        #     attacher.file_data #=> { "id" => "abc123.jpg", "storage" => "store", "version" => "abc123" }
        def file_data
          file!.data.reject { |key, _| key == "metadata" }
        end

        protected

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
