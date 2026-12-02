# frozen_string_literal: true

require "digest"

class Shrine
  module Plugins
    # Documentation can be found on https://shrinerb.com/docs/plugins/derivatives
    module Derivatives
      LOG_SUBSCRIBER = -> (event) do
        Shrine.logger.info "Derivatives (#{event.duration}ms) – #{{
          processor:         event[:processor],
          processor_options: event[:processor_options],
          uploader:          event[:uploader],
        }.inspect}"
      end

      # Raised when a derivative group could not be built or committed. The
      # partial result is available through `#result`, so callers can inspect
      # which paths were created and which paths still need to be generated.
      class Error < Shrine::Error
        attr_reader :result

        def initialize(message = nil, result: nil)
          super(message)
          @result = result
        end
      end

      # Represents a single build of a derivative group. The files hash is a
      # preview until it is committed, and contains only complete entries plus
      # any derivatives that the processor doesn't manage.
      class Result
        attr_reader :files, :entries, :reused_paths, :created_files,
                    :processed_paths, :pending_paths, :manifest,
                    :processor_calls, :step_calls, :error

        def initialize(files:, entries:, reused_paths:, created_files:,
                       processed_paths:, pending_paths:, manifest:,
                       processor_calls:, step_calls:, error: nil)
          @files           = files
          @entries         = entries
          @reused_paths    = reused_paths
          @created_files   = created_files
          @processed_paths = processed_paths
          @pending_paths   = pending_paths
          @manifest        = manifest
          @processor_calls = processor_calls
          @step_calls      = step_calls
          @error           = error
        end

        def complete?
          error.nil? && pending_paths.empty?
        end

        def version
          manifest[:version]
        end

        def revision
          manifest[:revision]
        end

        def reused
          reused_paths
        end

        def created
          created_files.map(&:last)
        end

        def processed
          processed_paths
        end

        def pending
          pending_paths
        end

        def [](key)
          files[key]
        end

        def fetch(*args, &block)
          files.fetch(*args, &block)
        end

        def dig(*keys)
          files.dig(*keys)
        end

        def each(&block)
          files.each(&block)
        end

        def keys
          files.keys
        end

        def values
          files.values
        end

        def key?(key)
          files.key?(key)
        end

        def empty?
          files.empty?
        end

        def ==(other)
          files == other
        end

        def to_h
          files
        end

        def recovery
          state = if error
                    :incomplete
                  elsif pending_paths.any?
                    :preview
                  else
                    (manifest[:state] || "preview").to_sym
                  end

          {
            state:            state,
            version:          version,
            revision:         revision,
            source:           manifest[:source],
            source_version:   begin
                                source = manifest[:source]
                                source && (source["version"] || source[:version])
                              end,
            processor:        manifest[:processor],
            processor_options: manifest[:processor_options],
            processor_settings: manifest[:processor_settings],
            settings:         manifest[:settings],
            expected:         manifest[:expected_paths],
            completed:        entries.values.select { |entry| entry[:status] == "complete" }.map { |entry| entry[:path] },
            reused:           reused_paths,
            created:          created_files.map(&:first),
            processed:        processed_paths,
            missing:          pending_paths,
            processor_calls:  processor_calls,
            step_calls:       step_calls,
            error:            error,
          }
        end
      end

      def self.load_dependencies(uploader, **)
        uploader.plugin :default_url
      end

      def self.configure(uploader, log_subscriber: LOG_SUBSCRIBER, versions_compatibility: false, **opts)
        uploader.opts[:derivatives] ||= {
          processors:         {},
          processor_settings: {},
          storage:            proc { store_key },
          preview_storage:    :cache,
          mutex:              true,
        }
        uploader.opts[:derivatives].merge!(opts)

        # instrumentation plugin integration
        uploader.subscribe(:derivatives, &log_subscriber) if uploader.respond_to?(:subscribe)

        uploader::Attacher.include(VersionsCompatibility) if versions_compatibility
      end

      module AttachmentMethods
        def define_entity_methods(name)
          super if defined?(super)

          define_method(:"#{name}_derivatives") do |*args|
            send(:"#{name}_attacher").get_derivatives(*args)
          end

          define_method(:"#{name}_derivatives_manifest") do
            send(:"#{name}_attacher").derivatives_manifest
          end

          define_method(:"#{name}_derivatives_recovery") do
            send(:"#{name}_attacher").derivatives_recovery
          end
        end

        def define_model_methods(name)
          super if defined?(super)

          define_method(:"#{name}_derivatives!") do |*args, **options|
            send(:"#{name}_attacher").create_derivatives(*args, **options)
          end
        end
      end

      module AttacherClassMethods
        # Registers a derivatives processor on the attacher class.
        #
        #     Attacher.derivatives_processor :thumbnails do |original|
        #       # ...
        #     end
        #
        # By default, Shrine will convert the source IO object into a file
        # before it's passed to the processor block. You can set `download:
        # false` to pass the source IO object to the processor block as is.
        #
        #     Attacher.derivatives_processor :thumbnails, download: false do |original|
        #       # ...
        #     end
        #
        # This can be useful if you'd like to defer or avoid a possibly
        # expensive download operation for processor logic that does not
        # require it.
        def derivatives_processor(name = :default, download: true, &block)
          if block
            shrine_class.derivatives_options[:processors][name.to_sym] = block
            shrine_class.derivatives_options[:processor_settings][name.to_sym] = { download: download }
          else
            shrine_class.derivatives_options[:processors].fetch(name.to_sym) do
              fail Error, "derivatives processor #{name.inspect} not registered" unless name == :default
            end
          end
        end
        alias derivatives derivatives_processor

        # Returns settings for the given derivatives processor.
        #
        #     Attacher.derivatives_processor_settings(:thumbnails) #=> { download: true }
        def derivatives_processor_settings(name)
          shrine_class.derivatives_options[:processor_settings][name.to_sym] || {}
        end

        # Specifies default storage to which derivatives will be uploaded.
        #
        #     Attacher.derivatives_storage :other_store
        #     # or
        #     Attacher.derivatives_storage do |name|
        #       if name == :thumbnail
        #         :thumbnail_store
        #       else
        #         :store
        #       end
        #     end
        def derivatives_storage(storage_key = nil, &block)
          if storage_key || block
            shrine_class.derivatives_options[:storage] = storage_key || block
          else
            shrine_class.derivatives_options[:storage]
          end
        end
      end

      module AttacherMethods
        attr_reader :derivatives

        # Adds the ability to accept derivatives.
        def initialize(derivatives: {}, **options)
          super(**options)

          @derivatives         = derivatives
          @derivatives_mutex   = Mutex.new if shrine_class.derivatives_options[:mutex]
          @derivatives_manifest = nil
          @derivatives_history  = []
          @derivatives_preview  = nil
          @last_derivatives_result = nil
        end

        # Convenience method for accessing derivatives.
        #
        #     photo.image_derivatives[:thumb] #=> #<Shrine::UploadedFile>
        #     # can be shortened to
        #     photo.image(:thumb) #=> #<Shrine::UploadedFile>
        def get(*path)
          return super if path.empty?

          get_derivatives(*path)
        end

        # Convenience method for accessing derivatives.
        #
        #     photo.image_derivatives.dig(:thumbnails, :large)
        #     # can be shortened to
        #     photo.image_derivatives(:thumbnails, :large)
        def get_derivatives(*path)
          return derivatives if path.empty?

          path = derivative_path(path)

          derivatives.dig(*path)
        end

        # Allows generating a URL to the derivative by passing the derivative
        # name.
        #
        #     attacher.add_derivatives({ thumb: thumb })
        #     attacher.url(:thumb) #=> "https://example.org/thumb.jpg"
        def url(*path, **options)
          return super if path.empty?

          path = derivative_path(path)

          url   = derivatives.dig(*path)&.url(**options)
          url ||= default_url(**options, derivative: path)
          url
        end

        # In addition to promoting the main file, also promotes any cached
        # derivatives. This is useful when these derivatives are being created
        # as part of a direct upload.
        #
        #     attacher.assign(io)
        #     attacher.add_derivative(:thumb, file, storage: :cache)
        #     attacher.promote
        #     attacher.stored?(attacher.derivatives[:thumb]) #=> true
        def promote(**options)
          super
          promote_derivatives(**options)
          create_derivatives if create_derivatives_on_promote?
        end

        # Uploads any cached derivatives to permanent storage.
        def promote_derivatives(**options)
          stored_derivatives = map_derivative(derivatives) do |path, derivative|
            if cached?(derivative)
              upload_derivative(path, derivative, **options)
            else
              derivative
            end
          end

          if derivatives != stored_derivatives
            derivative_refresh_manifest_files(stored_derivatives)
            set_derivatives(stored_derivatives)
          end
        end

        # In addition to deleting the main file it also deletes any derivatives.
        #
        #     attacher.add_derivatives({ thumb: thumb })
        #     attacher.derivatives[:thumb].exists? #=> true
        #     attacher.destroy
        #     attacher.derivatives[:thumb].exists? #=> false
        def destroy
          discard_derivatives if @derivatives_preview
          super
          delete_derivatives

          @derivatives_manifest    = nil
          @derivatives_history     = []
          @derivatives_preview     = nil
          @last_derivatives_result = nil
        end

        # Calls processor and adds returned derivatives. This is still the
        # direct, one-call way to build and commit a complete derivative group.
        #
        # By default the group is built as a preview first, so a failure in the
        # middle doesn't expose a partial group in the attachment data. Files
        # created by a failed run are kept in cache and can be reused by a
        # retry with the same source and processor settings.
        #
        #     Attacher.derivatives_processor :my_processor do |original|
        #       # ...
        #     end
        #
        #     attacher.create_derivatives(:my_processor)
        def create_derivatives(*args, storage: nil, commit: true, **options)
          result = build_derivatives(*args, storage: storage, **options)

          unless commit
            return result
          end

          unless result.complete?
            return result
          end

          result = commit_derivatives(result)

          derivative_nested_files(result.created_files)
        end

        # Builds a derivative group without changing the current business
        # derivatives. The returned result contains a preview file graph plus
        # recovery information (source version, processor settings, completed
        # and missing paths, and processing counts).
        #
        # A retry can reuse files that were created for the same source and
        # settings, while a changed source or settings produces a different
        # group version and therefore doesn't reuse the previous outputs.
        def build_derivatives(processor_name = :default, source = nil,
                              resume: true, settings: nil, source_version: nil,
                              storage: nil, paths: nil, expected_paths: nil,
                              verify: true,
                              raise_on_error: true, **options)
          unless processor_name.respond_to?(:to_sym)
            source         = processor_name
            processor_name = :default
          end

          source     ||= file!
          settings   ||= {}
          paths      ||= expected_paths
          source_info = derivative_source_info(source, source_version)
          processor_settings = self.class.derivatives_processor_settings(processor_name) || {}

          group_info = {
            processor:          processor_name.to_s,
            processor_options:  options,
            processor_settings: processor_settings,
            settings:           settings,
            storage:            storage&.to_s,
          }
          version = derivative_digest(source: source_info["version"], group: group_info)

          if @derivatives_preview && @derivatives_preview.version != version
            discard_derivatives(@derivatives_preview)
          end

          base_manifest, base_entries = derivative_resume_manifest(version, resume: resume, verify: verify)
          expected_paths = derivative_normalize_paths(paths) if paths
          expected_paths ||= base_manifest && base_manifest[:expected_paths]
          expected_paths ||= []

          entries    = base_entries.dup
          processed  = []
          created    = base_entries.values
                                   .select { |entry| entry[:preview] }
                                   .map { |entry| [entry[:path], entry[:file]] }
          pending    = []
          processor_calls = 0
          step_calls      = 0
          error      = nil

          missing = expected_paths.reject { |path| entries.key?(derivative_file_key(path)) }
          need_processor = missing.any? || expected_paths.empty? || base_manifest.nil?

          raw_files = {}

          if need_processor
            processor_options = options
            processor_options = processor_options.merge(only: missing) if missing.any? && !options.key?(:only)

            begin
              raw_files = process_derivatives(processor_name, source, **processor_options)
              processor_calls += 1
            rescue StandardError => exception
              error = exception
              pending.concat(missing)
            end
          end

          raw_paths = derivative_flat_paths(raw_files)
          raw_keys  = raw_paths.map { |path| derivative_file_key(path) }
          expected_paths |= raw_paths

          expected_paths.each do |path|
            key = derivative_file_key(path)
            next if entries.key?(key)

            if raw_keys.include?(key)
              value = derivative_fetch_path(raw_files, path)

              begin
                if derivative_step?(value)
                  value = value.call
                  step_calls += 1
                end

                if value.nil?
                  pending << path
                  next
                end

                preview = !value.is_a?(Shrine::UploadedFile)

                if preview
                  storage_key = derivative_preview_storage(path, storage)
                  file = upload_derivative(path, value, storage: storage_key)
                  created << [path, file]
                else
                  file = value
                end

                entries[key] = {
                  path:            path,
                  file:            file,
                  status:          "complete",
                  target_storage:  derivative_target_storage(path, storage),
                  preview:         preview,
                }
                processed << path
              rescue StandardError => exception
                error = exception
                pending << path
              end
            elsif !pending.include?(path)
              pending << path
            end

            break if error
          end

          if error
            expected_paths.each do |path|
              key = derivative_file_key(path)
              pending << path unless entries.key?(key) || pending.include?(path)
            end
          end

          files = derivative_preview_files(entries, expected_paths)
          manifest = derivative_manifest(
            version:              version,
            revision:             nil,
            state:                "preview",
            source:               source_info,
            processor:            processor_name,
            processor_settings:   processor_settings,
            processor_options:    options,
            settings:             settings,
            expected_paths:       expected_paths,
            entries:              entries,
          )

          result = Result.new(
            files:            files,
            entries:          entries,
            reused_paths:     entries.keys.map { |key| entries[key][:path] } - processed,
            created_files:    created,
            processed_paths:  processed,
            pending_paths:    derivative_uniq_paths(pending),
            manifest:         manifest,
            processor_calls:  processor_calls,
            step_calls:       step_calls,
            error:            error,
          )

          @derivatives_preview = result
          @last_derivatives_result = result

          if error && raise_on_error
            raise Error.new(
              "failed to build derivatives for #{processor_name.inspect}: #{error.message}",
              result: result,
            )
          end

          result
        end

        # Promotes all preview files to their target storages and only then
        # replaces the business derivatives. The previous version is kept in
        # `derivatives_history` whenever the source or processor settings
        # changed.
        def commit_derivatives(result = @derivatives_preview)
          unless result.is_a?(Result)
            fail ArgumentError, "expected a derivatives result, got #{result.inspect}"
          end

          unless result.complete?
            fail Error.new(
              "cannot commit an incomplete derivative group; missing #{result.pending_paths.inspect}",
              result: result,
            )
          end

          entries = result.entries.dup
          files   = derivative_deep_dup(result.files)
          created = []
          error   = nil
          preview_keys = entries.select { |_, entry| entry[:preview] }.keys

          result.entries.each_value do |entry|
            next unless entry[:status] == "complete"

            path = entry[:path]
            file = entry[:file]

            begin
              target = entry[:target_storage] || derivative_target_storage(path, nil)

              if file.storage_key != target
                file = upload_derivative(path, file, storage: target)
              end

              entry[:file] = file
              entry[:preview] = false if entry[:preview]
              derivative_set_path!(files, path, file)
              created << [path, file] if preview_keys.include?(derivative_file_key(path))
            rescue StandardError => exception
              error = exception
              break
            end
          end

          if error
            preview_files = preview_keys.map do |key|
              entry = entries[key]
              [entry[:path], entry[:file]]
            end
            failed_result = Result.new(
              files:            result.files,
              entries:          entries,
              reused_paths:     result.reused_paths,
              created_files:    preview_files,
              processed_paths:  result.processed_paths,
              pending_paths:    result.pending_paths,
              manifest:         result.manifest,
              processor_calls:  result.processor_calls,
              step_calls:       result.step_calls,
              error:            error,
            )
            @derivatives_preview = failed_result
            @last_derivatives_result = failed_result

            raise Error.new(
              "failed to promote derivatives: #{error.message}",
              result: failed_result,
            )
          end

          previous  = @derivatives_manifest
          revision  = derivative_next_revision(result.version, previous)

          if previous && previous[:version] != result.version
            @derivatives_history << previous.merge(
              state:         "superseded",
              superseded_at: Time.now.utc.to_s,
            )
          end

          committed_at = if previous && previous[:version] == result.version && result.created_files.empty?
                           previous[:committed_at]
                         else
                           Time.now.utc.to_s
                         end

          manifest = result.manifest.merge(
            revision:     revision,
            state:        "committed",
            entries:      entries.values,
            committed_at: committed_at,
          )

          @derivatives_manifest = manifest
          @derivatives_preview  = nil

          final_result = Result.new(
            files:            files,
            entries:          entries,
            reused_paths:     result.reused_paths,
            created_files:    created,
            processed_paths:  result.processed_paths,
            pending_paths:    [],
            manifest:         manifest,
            processor_calls:  result.processor_calls,
            step_calls:       result.step_calls,
          )

          @last_derivatives_result = final_result

          set_derivatives(files)

          final_result
        end

        # Deletes files created by an uncommitted preview. Files that were
        # reused from the current derivatives or supplied by the caller are
        # never deleted.
        def discard_derivatives(result = @derivatives_preview)
          unless result.is_a?(Result)
            fail ArgumentError, "expected a derivatives result, got #{result.inspect}"
          end

          official_files = []
          map_derivative(derivatives) { |_, file| official_files << file }

          result.created_files.each do |_, file|
            next if official_files.any? { |official| official.id == file.id && official.storage_key == file.storage_key }

            file.delete
          end

          @derivatives_preview = nil if @derivatives_preview.equal?(result)
          @last_derivatives_result = nil if @last_derivatives_result.equal?(result)

          result
        end

        # Returns the committed manifest, or nil for legacy attachments that
        # were created before derivative provenance was stored.
        def derivatives_manifest
          @derivatives_manifest
        end

        def derivatives_preview
          @derivatives_preview
        end

        def last_derivatives_result
          @last_derivatives_result
        end

        # Returns all previous committed versions, oldest first.
        def derivatives_history
          @derivatives_history.dup
        end

        def derivatives_versions
          ([@derivatives_manifest] + @derivatives_history.reverse).compact
        end

        alias derivatives_metadata derivatives_manifest
        alias derivatives_meta derivatives_manifest

        # Returns the current preview when a build is in progress, otherwise a
        # summary generated from the committed manifest.
        def derivatives_recovery
          if @derivatives_preview
            @derivatives_preview.recovery
          elsif @last_derivatives_result &&
                @derivatives_manifest &&
                @last_derivatives_result.version == @derivatives_manifest[:version]
            @last_derivatives_result.recovery.merge(state: :committed)
          elsif @derivatives_manifest
            derivative_manifest_recovery(@derivatives_manifest)
          end
        end

        # Checks whether a derivative path can be reused for the given source
        # and processor settings without invoking the processor.
        def derivative_reusable?(path, source = nil, processor: :default,
                                 settings: nil, source_version: nil, storage: nil,
                                 **options)
          source   ||= file!
          settings ||= {}

          source_info = derivative_source_info(source, source_version)
          group_info  = {
            processor:          processor.to_s,
            processor_options:  options,
            processor_settings: self.class.derivatives_processor_settings(processor) || {},
            settings:           settings,
            storage:            storage&.to_s,
          }
          version = derivative_digest(source: source_info["version"], group: group_info)

          manifest, entries = derivative_resume_manifest(version, resume: true, verify: true)
          return false unless manifest

          key = derivative_file_key(derivative_normalize_paths([path]).first)
          entries.key?(key) && entries[key][:status] == "complete"
        end

        # Uploads given hash of files and adds uploaded files to the
        # derivatives hash.
        #
        #     attacher.derivatives #=>
        #     # {
        #     #   thumb: #<Shrine::UploadedFile>,
        #     # }
        #     attacher.add_derivatives({ cropped: cropped })
        #     attacher.derivatives #=>
        #     # {
        #     #   thumb: #<Shrine::UploadedFile>,
        #     #   cropped: #<Shrine::UploadedFile>,
        #     # }
        def add_derivatives(files, **options)
          new_derivatives = upload_derivatives(files, **options)
          merge_derivatives(new_derivatives)
          new_derivatives
        end

        # Uploads a given file and adds it to the derivatives hash.
        #
        #     attacher.derivatives #=>
        #     # {
        #     #   thumb: #<Shrine::UploadedFile>,
        #     # }
        #     attacher.add_derivative(:cropped, cropped)
        #     attacher.derivatives #=>
        #     # {
        #     #   thumb: #<Shrine::UploadedFile>,
        #     #   cropped: #<Shrine::UploadedFile>,
        #     # }
        def add_derivative(name, file, **options)
          add_derivatives({ name => file }, **options)
          derivatives[name]
        end

        # Uploads given hash of files.
        #
        #     hash = attacher.upload_derivatives({ thumb: thumb })
        #     hash[:thumb] #=> #<Shrine::UploadedFile>
        def upload_derivatives(files, **options)
          map_derivative(files) do |path, file|
            upload_derivative(path, file, **options)
          end
        end

        # Uploads the given file and deletes it afterwards.
        #
        #     hash = attacher.upload_derivative(:thumb, thumb)
        #     hash[:thumb] #=> #<Shrine::UploadedFile>
        def upload_derivative(path, file, storage: nil, **options)
          path      = derivative_path(path)
          storage ||= derivative_storage(path)

          file.open    if file.is_a?(Tempfile)       # refresh file descriptor
          file.binmode if file.respond_to?(:binmode) # ensure binary mode

          upload(file, storage, derivative: path, delete: true, action: :derivatives, **options)
        end

        # Downloads the attached file and calls the specified processor.
        #
        #     Attacher.derivatives_processor :thumbnails do |original|
        #       processor = ImageProcessing::MiniMagick.source(original)
        #
        #       {
        #         small:  processor.resize_to_limit!(300, 300),
        #         medium: processor.resize_to_limit!(500, 500),
        #         large:  processor.resize_to_limit!(800, 800),
        #       }
        #     end
        #
        #     attacher.process_derivatives(:thumbnails)
        #     #=> { small: #<File:...>, medium: #<File:...>, large: #<File:...> }
        def process_derivatives(processor_name = :default, source = nil, **options)
          # handle receiving only source file without a processor
          unless processor_name.respond_to?(:to_sym)
            source         = processor_name
            processor_name = :default
          end

          source ||= file!

          processor_settings = self.class.derivatives_processor_settings(processor_name) || {}

          if processor_settings[:download]
            shrine_class.with_file(source) do |file|
              _process_derivatives(processor_name, file, **options)
            end
          else
            _process_derivatives(processor_name, source, **options)
          end
        end

        # Deep merges given uploaded derivatives with current derivatives.
        #
        #     attacher.derivatives #=> { one: #<Shrine::UploadedFile> }
        #     attacher.merge_derivatives({ two: uploaded_file })
        #     attacher.derivatives #=> { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile> }
        def merge_derivatives(new_derivatives)
          derivatives_synchronize do
            merged_derivatives = deep_merge_derivatives(derivatives, new_derivatives)
            set_derivatives(merged_derivatives)
          end
        end

        # Removes derivatives with specified name from the derivatives hash.
        #
        #     attacher.derivatives
        #     #=> { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile>, three: #<Shrine::UploadedFile> }
        #
        #     attacher.remove_derivatives(:two, :three)
        #     #=> [#<Shrine::UploadedFile>, #<Shrine::UploadedFile>] (removed derivatives)
        #
        #     attacher.derivatives
        #     #=> { one: #<Shrine::UploadedFile> }
        #
        # Nested derivatives are also supported:
        #
        #     attacher.derivatives
        #     #=> { nested: { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile>, three: #<Shrine::UploadedFile> } }
        #
        #     attacher.remove_derivatives([:nested, :two], [:nested, :three])
        #     #=> [#<Shrine::UploadedFile>, #<Shrine::UploadedFile>] (removed derivatives)
        #
        #     attacher.derivatives
        #     #=> { nested: { one: #<Shrine::UploadedFile> } }
        #
        # The :delete option can be passed for deleting removed derivatives:
        #
        #     attacher.derivatives
        #     #=> { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile>, three: #<Shrine::UploadedFile> }
        #
        #     two, three = attacher.remove_derivatives(:two, :three, delete: true)
        #
        #     two.exists?   #=> false
        #     three.exists? #=> false
        def remove_derivatives(*paths, delete: false)
          removed_derivatives = paths.map do |path|
            path = Array(path)

            if path.one?
              derivatives.delete(path.first)
            else
              derivatives.dig(*path[0..-2]).delete(path[-1])
            end
          end

          derivative_forget_paths(paths)
          set_derivatives derivatives

          delete_derivatives(removed_derivatives) if delete

          removed_derivatives
        end

        # Removes derivative with specified name from the derivatives hash.
        #
        #     attacher.derivatives #=> { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile> }
        #     attacher.remove_derivative(:one) #=> #<Shrine::UploadedFile> (removed derivative)
        #     attacher.derivatives #=> { two: #<Shrine::UploadedFile> }
        #
        # Nested derivatives are also supported:
        #
        #     attacher.derivatives #=> { nested: { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile> } }
        #     attacher.remove_derivative([:nested, :one]) #=> #<Shrine::UploadedFile> (removed derivative)
        #     attacher.derivatives #=> { nested: { one: #<Shrine::UploadedFile> } }
        #
        # The :delete option can be passed for deleting removed derivative:
        #
        #     attacher.derivatives #=> { one: #<Shrine::UploadedFile>, two: #<Shrine::UploadedFile> }
        #     derivative = attacher.remove_derivatives(:two, delete: true)
        #     derivative.exists? #=> false
        def remove_derivative(path, **options)
          remove_derivatives(path, **options).first
        end

        # Deletes given hash of uploaded files.
        #
        #     attacher.delete_derivatives({ thumb: uploaded_file })
        #     uploaded_file.exists? #=> false
        def delete_derivatives(derivatives = self.derivatives)
          map_derivative(derivatives) { |_, derivative| derivative.delete }
        end

        # Sets the given hash of uploaded files as derivatives.
        #
        #     attacher.set_derivatives({ thumb: uploaded_file })
        #     attacher.derivatives #=> { thumb: #<Shrine::UploadedFile> }
        def set_derivatives(derivatives)
          self.derivatives = derivatives
          set file # trigger model write
          derivatives
        end

        # Adds derivative data into the hash.
        #
        #     attacher.attach(io)
        #     attacher.add_derivatives({ thumb: thumb })
        #     attacher.data
        #     #=>
        #     # {
        #     #   "id" => "...",
        #     #   "storage" => "store",
        #     #   "metadata" => { ... },
        #     #   "derivatives" => {
        #     #     "thumb" => {
        #     #       "id" => "...",
        #     #       "storage" => "store",
        #     #       "metadata" => { ... },
        #     #     }
        #     #   }
        #     # }
        def data
          result = super

          if derivatives.any?
            result ||= {}
            result["derivatives"] = map_derivative(derivatives, transform_keys: :to_s) do |_, derivative|
              derivative.data
            end
          end

          if @derivatives_manifest || @derivatives_history.any?
            result ||= {}
            result["derivatives_meta"] = {
              "format"  => 1,
              "current" => @derivatives_manifest && derivative_serialize_manifest(@derivatives_manifest),
              "history" => @derivatives_history.map { |manifest| derivative_serialize_manifest(manifest) },
            }
          end

          result
        end

        # Loads derivatives from data generated by `Attacher#data`.
        #
        #     attacher.load_data({
        #       "id" => "...",
        #       "storage" => "store",
        #       "metadata" => {},
        #       "derivatives" => {
        #         "thumb" => {
        #           "id" => "...",
        #           "storage" => "store",
        #           "metadata" => {},
        #         }
        #       }
        #     })
        #     attacher.file        #=> #<Shrine::UploadedFile>
        #     attacher.derivatives #=> { thumb: #<Shrine::UploadedFile> }
        def load_data(data)
          data ||= {}
          data   = data.dup

          meta = data.delete("derivatives_meta") || data.delete(:derivatives_meta)
          @derivatives_manifest, @derivatives_history = derivative_load_meta(meta)
          @derivatives_preview     = nil
          @last_derivatives_result = nil

          derivatives_data = data.delete("derivatives") || data.delete(:derivatives) || {}
          @derivatives     = shrine_class.derivatives(derivatives_data)

          data = nil if data.empty?

          super(data)
        end

        # Clears derivatives when attachment changes.
        #
        #     attacher.derivatives #=> { thumb: #<Shrine::UploadedFile> }
        #     attacher.change(file)
        #     attacher.derivatives #=> {}
        #
        #     # With keep_derivatives: true
        #     attacher.change(file)
        #     attacher.derivatives #=> { thumb: #<Shrine::UploadedFile> }
        def change(*)
          discard_derivatives if @derivatives_preview
          result = super
          @derivatives_preview     = nil
          @last_derivatives_result = nil

          unless shrine_class.derivatives_options[:keep_derivatives]
            if @derivatives_manifest
              @derivatives_history << @derivatives_manifest.merge(
                state:         "superseded",
                superseded_at: Time.now.utc.to_s,
              )
            end

            @derivatives_manifest = nil
            set_derivatives({})
          end

          result
        end

        # Sets a hash of derivatives.
        #
        #     attacher.derivatives = { thumb: Shrine.uploaded_file(data) }
        #     attacher.derivatives #=> { thumb: #<Shrine::UploadedFile ...> }
        def derivatives=(derivatives)
          unless derivatives.is_a?(Hash)
            fail ArgumentError, "expected derivatives to be a Hash, got #{derivatives.inspect}"
          end

          @derivatives = derivatives
        end

        # Iterates through nested derivatives and maps results.
        #
        #     attacher.map_derivative(derivatives) do |path, file|
        #       # ...
        #     end
        def map_derivative(derivatives, **options, &block)
          shrine_class.map_derivative(derivatives, **options, &block)
        end

        private

        # Builds a stable identity for the source that was processed. Uploaded
        # files are identified by their storage data, while local IO objects
        # are identified by their contents.
        def derivative_source_info(source, source_version = nil)
          info =
            if source.nil?
              { "type" => "none", "version" => "none" }
            elsif source.is_a?(Shrine::UploadedFile)
              result = {
                "type"     => "uploaded",
                "id"       => source.id,
                "storage"  => source.storage_key.to_s,
                "metadata" => derivative_normalize(source.metadata),
              }

              unless source_version
                result["digest"] = derivative_uploaded_digest(source)
              end

              result
            elsif source.respond_to?(:read)
              {
                "type"   => "io",
                "digest" => derivative_io_digest(source),
              }
            else
              {
                "type"  => source.class.name,
                "value" => source.to_s,
              }
            end

          info["version"] = if source_version
                              source_version.to_s
                            elsif info["digest"]
                              info["digest"]
                            else
                              derivative_digest(info)
                            end
          info
        end

        def derivative_source_version(source)
          source && (source["version"] || source[:version])
        end

        def derivative_uploaded_digest(source)
          metadata = source.metadata

          if (sha256 = metadata["sha256"] || metadata[:sha256])
            "sha256:#{sha256}"
          elsif (md5 = metadata["md5"] || metadata[:md5])
            "md5:#{md5}"
          elsif (etag = metadata["etag"] || metadata[:etag])
            "etag:#{etag.to_s.delete('"').sub(/\AW\//, "")}"
          else
            source.open { |io| derivative_io_digest(io) }
          end
        end

        def derivative_io_digest(io)
          position = begin
            io.pos if io.respond_to?(:pos)
          rescue StandardError
            nil
          end

          io.rewind if io.respond_to?(:rewind)

          digest = Digest::SHA256.new
          while (chunk = io.read(64 * 1024))
            break if chunk.empty?

            digest.update(chunk)
          end

          digest.hexdigest
        ensure
          if position
            io.seek(position) rescue nil
          elsif io.respond_to?(:rewind)
            io.rewind rescue nil
          end
        end

        # Normalizes a value so equal settings always produce the same version
        # independently of hash ordering or symbol/string key differences.
        def derivative_normalize(value)
          case value
          when Hash
            value.each_with_object({}) do |(key, val), hash|
              hash[key.to_s] = derivative_normalize(val)
            end.sort.to_h
          when Array
            value.map { |val| derivative_normalize(val) }
          when Symbol
            value.to_s
          when String, Numeric, true, false, nil
            value
          else
            value.to_s
          end
        end

        def derivative_digest(value)
          Digest::SHA256.hexdigest(JSON.generate(derivative_normalize(value)))
        end

        def derivative_normalize_paths(paths)
          paths = [paths] unless paths.is_a?(Array)
          paths.map { |path| path.is_a?(Array) ? path : [path] }
        end

        def derivative_uniq_paths(paths)
          paths.each_with_object({}) do |path, hash|
            hash[derivative_file_key(path)] ||= path
          end.values
        end

        def derivative_file_key(path)
          JSON.generate(path.map { |key| key.is_a?(Symbol) ? key.to_s : key })
        end

        def derivative_expand_path(path)
          Array(path).map { |key| key.is_a?(String) ? key.to_sym : key }
        end

        def derivative_manifest(version:, revision:, state:, source:, processor:,
                                processor_settings:, processor_options:, settings:,
                                expected_paths:, entries:)
          {
            version:            version,
            revision:           revision,
            state:              state,
            source:             derivative_normalize(source),
            processor:          processor.to_s,
            processor_settings: derivative_normalize(processor_settings),
            processor_options:  derivative_normalize(processor_options),
            settings:           derivative_normalize(settings),
            expected_paths:     derivative_uniq_paths(expected_paths),
            entries:            entries.values,
          }
        end

        # Finds a preview or committed manifest that matches the requested
        # group version, returning only entries whose files still match the
        # stored derivative objects.
        def derivative_resume_manifest(version, resume:, verify:)
          return [nil, {}] unless resume

          preview  = @derivatives_preview
          manifest = if preview && preview.version == version
                       preview.manifest
                     elsif @derivatives_manifest && @derivatives_manifest[:version] == version
                       @derivatives_manifest
                     end
          return [nil, {}] unless manifest

          entries = {}

          manifest[:entries].each do |entry|
            next unless entry[:status] == "complete" && entry[:file]

            path = entry[:path]
            key  = derivative_file_key(path)

            if preview && preview.version == version && preview.entries.key?(key)
              file = preview.entries[key][:file]
              next if verify && file.respond_to?(:exists?) && !file.exists?

              entries[key] = preview.entries[key]
            else
              file = get_derivatives(*path)
              next unless file
              next unless file.id == entry[:file].id
              next if verify && !file.exists?

              entries[key] = entry
            end
          end

          [manifest, entries]
        end

        def derivative_manifest_recovery(manifest)
          completed = manifest[:entries]
                      .select { |entry| entry[:status] == "complete" }
                      .map { |entry| entry[:path] }
          completed_keys = completed.map { |path| derivative_file_key(path) }
          missing = manifest[:expected_paths].reject do |path|
            completed_keys.include?(derivative_file_key(path))
          end

          {
            state:              manifest[:state].to_sym,
            version:            manifest[:version],
            revision:           manifest[:revision],
            source:             manifest[:source],
            source_version:     derivative_source_version(manifest[:source]),
            processor:          manifest[:processor],
            processor_options:  manifest[:processor_options],
            processor_settings: manifest[:processor_settings],
            settings:           manifest[:settings],
            expected:           manifest[:expected_paths],
            completed:          completed,
            reused:             [],
            created:            [],
            processed:          [],
            missing:            missing,
            processor_calls:    nil,
            step_calls:         nil,
            error:              nil,
          }
        end

        def derivative_serialize_manifest(manifest)
          return nil unless manifest

          {
            "version"            => manifest[:version],
            "revision"           => manifest[:revision],
            "state"              => manifest[:state],
            "source"             => derivative_normalize(manifest[:source]),
            "processor"          => manifest[:processor],
            "processor_settings" => derivative_normalize(manifest[:processor_settings]),
            "processor_options"  => derivative_normalize(manifest[:processor_options]),
            "settings"           => derivative_normalize(manifest[:settings]),
            "expected_paths"     => manifest[:expected_paths].map { |path| derivative_serialize_path(path) },
            "entries"            => manifest[:entries].map do |entry|
              {
                "path"    => derivative_serialize_path(entry[:path]),
                "status"  => entry[:status],
                "storage" => entry[:target_storage]&.to_s,
                "preview" => !!entry[:preview],
                "file"    => entry[:file]&.data,
              }.compact
            end,
            "committed_at"       => manifest[:committed_at],
            "superseded_at"      => manifest[:superseded_at],
          }.compact
        end

        def derivative_serialize_path(path)
          path.map { |key| key.is_a?(Symbol) ? key.to_s : key }
        end

        def derivative_load_meta(meta)
          return [nil, []] unless meta

          meta    = meta.dup
          current = meta["current"] || meta[:current]
          history = meta["history"] || meta[:history] || []

          [
            derivative_deserialize_manifest(current),
            history.map { |manifest| derivative_deserialize_manifest(manifest) },
          ]
        end

        def derivative_deserialize_manifest(manifest)
          return nil unless manifest

          manifest = manifest.dup

          {
            version:            manifest["version"] || manifest[:version],
            revision:           manifest["revision"] || manifest[:revision],
            state:              manifest["state"] || manifest[:state],
            source:             manifest["source"] || manifest[:source] || {},
            processor:          manifest["processor"] || manifest[:processor],
            processor_settings: manifest["processor_settings"] || manifest[:processor_settings] || {},
            processor_options:  manifest["processor_options"] || manifest[:processor_options] || {},
            settings:           manifest["settings"] || manifest[:settings] || {},
            expected_paths:     (manifest["expected_paths"] || manifest[:expected_paths] || []).map { |path| derivative_expand_path(path) },
            entries:            (manifest["entries"] || manifest[:entries] || []).map do |entry|
              entry    = entry.dup
              file_data = entry["file"] || entry[:file]

              {
                path:           derivative_expand_path(entry["path"] || entry[:path]),
                file:           file_data && shrine_class.uploaded_file(file_data),
                status:         entry["status"] || entry[:status],
                target_storage: (entry["storage"] || entry[:storage])&.to_sym,
                preview:        !!(entry["preview"] || entry[:preview]),
              }
            end,
            committed_at:       manifest["committed_at"] || manifest[:committed_at],
            superseded_at:      manifest["superseded_at"] || manifest[:superseded_at],
          }
        end

        def derivative_flat_paths(files)
          paths = []
          map_derivative(files) { |path, _| paths << path }
          paths
        end

        def derivative_fetch_path(object, path)
          path.each do |key|
            case object
            when Hash
              object = if object.key?(key)
                         object[key]
                       else
                         object[key.to_s]
                       end
            when Array
              object = object[key]
            else
              return nil
            end
          end

          object
        end

        def derivative_preview_files(entries, expected_paths)
          files = derivative_deep_dup(derivatives)
          expected_keys = expected_paths.map { |path| derivative_file_key(path) }

          if @derivatives_manifest
            @derivatives_manifest[:expected_paths].each do |path|
              next if expected_keys.include?(derivative_file_key(path))

              derivative_delete_path!(files, path)
            end
          end

          expected_paths.each do |path|
            entry = entries[derivative_file_key(path)]

            if entry
              derivative_set_path!(files, path, entry[:file])
            else
              derivative_delete_path!(files, path)
            end
          end

          files
        end

        def derivative_deep_dup(files)
          map_derivative(files) { |_, file| file }
        end

        def derivative_set_path!(object, path, value)
          key = path.first

          if path.one?
            object[key] = value
          else
            child = object[key]
            child ||= path[1].is_a?(Integer) ? [] : {}
            object[key] = child
            derivative_set_path!(child, path[1..], value)
          end
        end

        def derivative_delete_path!(object, path)
          if path.one?
            if object.is_a?(Hash)
              object.delete(path.first)
            elsif object.is_a?(Array)
              object.delete_at(path.first)
            end
          else
            child = object[path.first]
            return unless child

            derivative_delete_path!(child, path[1..])

            if child.is_a?(Hash) && child.empty? && object.is_a?(Hash)
              object.delete(path.first)
            end
          end
        end

        def derivative_step?(value)
          !value.is_a?(Shrine::UploadedFile) && value.respond_to?(:call)
        end

        def derivative_target_storage(path, storage)
          storage ||= derivative_storage(path)
          storage.respond_to?(:to_sym) ? storage.to_sym : storage
        end

        def derivative_preview_storage(path, storage)
          return storage if storage

          preview = shrine_class.derivatives_options[:preview_storage]
          preview = instance_exec(path, &preview) if preview.respond_to?(:call)

          if preview != false && derivative_storage_registered?(preview || cache_key)
            preview || cache_key
          else
            derivative_target_storage(path, nil)
          end
        end

        def derivative_storage_registered?(storage)
          storages = shrine_class.storages
          storages && (storages.key?(storage.to_sym) || storages.key?(storage.to_s))
        end

        def derivative_nested_files(pairs)
          pairs.each_with_object({}) do |(path, file), hash|
            derivative_set_path!(hash, path, file)
          end
        end

        def derivative_next_revision(version, previous)
          if previous && previous[:version] == version
            previous[:revision] || 1
          else
            revisions = @derivatives_history.map { |manifest| manifest[:revision] || 0 }
            revisions << (previous[:revision] || 0) if previous
            revisions.max.to_i + 1
          end
        end

        def derivative_refresh_manifest_files(stored_derivatives)
          return unless @derivatives_manifest

          entries = @derivatives_manifest[:entries].map do |entry|
            file = derivative_fetch_path(stored_derivatives, entry[:path])
            file ? entry.merge(file: file, preview: false, target_storage: file.storage_key) : entry
          end

          @derivatives_manifest = @derivatives_manifest.merge(entries: entries)
        end

        def derivative_forget_paths(paths)
          return unless @derivatives_manifest

          paths = paths.map { |path| path.is_a?(Array) ? path : [path] }
          keys  = paths.map { |path| derivative_file_key(path) }

          entries = @derivatives_manifest[:entries].reject do |entry|
            keys.include?(derivative_file_key(entry[:path]))
          end
          expected = @derivatives_manifest[:expected_paths].reject do |path|
            keys.include?(derivative_file_key(path))
          end

          @derivatives_manifest = @derivatives_manifest.merge(
            entries:        entries,
            expected_paths: expected,
          )
        end

        # Calls the derivatives processor with the source file and options.
        def _process_derivatives(processor_name, source, **options)
          processor = self.class.derivatives_processor(processor_name)

          return {} unless processor

          result = instrument_derivatives(processor_name, source, options) do
            instance_exec(source, **options, &processor)
          end

          unless result.is_a?(Hash)
            fail Error, "expected derivatives processor #{processor_name.inspect} to return a Hash, got #{result.inspect}"
          end

          result
        end

        # Sends a `derivatives.shrine` event for instrumentation plugin.
        def instrument_derivatives(processor_name, source, processor_options, &block)
          return yield unless shrine_class.respond_to?(:instrument)

          shrine_class.instrument(:derivatives, {
            processor:         processor_name,
            processor_options: processor_options,
            io:                source,
            attacher:          self,
          }, &block)
        end

        # Returns symbolized array or single key.
        def derivative_path(path)
          path = Array(path).map { |key| key.is_a?(String) ? key.to_sym : key }
          path = path.first if path.one?
          path
        end

        # Storage to which derivatives will be uploaded to by default.
        def derivative_storage(path)
          storage = self.class.derivatives_storage
          storage = instance_exec(path, &storage) if storage.respond_to?(:call)
          storage
        end

        # Deep merge nested hashes/arrays.
        def deep_merge_derivatives(o1, o2)
          if o1.is_a?(Hash) && o2.is_a?(Hash)
            o1.merge(o2) { |_, v1, v2| deep_merge_derivatives(v1, v2) }
          elsif o1.is_a?(Array) && o2.is_a?(Array)
            o1 + o2
          else
            o2
          end
        end

        # Whether to automatically create derivatives on promotion
        def create_derivatives_on_promote?
          shrine_class.derivatives_options[:create_on_promote]
        end

        def derivatives_synchronize
          if @derivatives_mutex
            @derivatives_mutex.synchronize { yield }
          else
            yield
          end
        end
      end

      module ClassMethods
        # Converts data into a Hash of derivatives.
        #
        #     Shrine.derivatives('{"thumb":{"id":"foo","storage":"store","metadata":{}}}')
        #     #=> { thumb: #<Shrine::UploadedFile id="foo" storage=:store metadata={}> }
        #
        #     Shrine.derivatives({ "thumb" => { "id" => "foo", "storage" => "store", "metadata" => {} } })
        #     #=> { thumb: #<Shrine::UploadedFile id="foo" storage=:store metadata={}> }
        #
        #     Shrine.derivatives({ thumb: { id: "foo", storage: "store", metadata: {} } })
        #     #=> { thumb: #<Shrine::UploadedFile id="foo" storage=:store metadata={}> }
        def derivatives(object)
          if object.is_a?(String)
            derivatives JSON.parse(object)
          elsif object.is_a?(Hash) || object.is_a?(Array)
            map_derivative(
              object,
              transform_keys: :to_sym,
              leaf: -> (value) { value.is_a?(Hash) && (value["id"] || value[:id]).is_a?(String) },
            ) { |_, value| uploaded_file(value) }
          else
            fail ArgumentError, "cannot convert #{object.inspect} to derivatives"
          end
        end

        # Iterates over a nested collection, yielding on each part of the path.
        # If the block returns a truthy value, that branch is terminated
        def map_derivative(object, path = [], transform_keys: :to_sym, leaf: nil, &block)
          return enum_for(__method__, object) unless block_given?

          if leaf && leaf.call(object)
            yield path, object
          elsif object.is_a?(Hash)
            object.inject({}) do |hash, (key, value)|
              key = key.send(transform_keys)

              hash.merge! key => map_derivative(
                value, [*path, key],
                transform_keys: transform_keys, leaf: leaf,
                &block
              )
            end
          elsif object.is_a?(Array)
            object.map.with_index do |value, idx|
              map_derivative(
                value, [*path, idx],
                transform_keys: transform_keys, leaf: leaf,
                &block
              )
            end
          else
            yield path, object
          end
        end

        # Returns derivatives plugin options.
        def derivatives_options
          opts[:derivatives]
        end
      end

      module FileMethods
        def [](*keys)
          if keys.any? { |key| key.is_a?(Symbol) }
            fail Error, "Shrine::UploadedFile#[] doesn't accept symbol metadata names. Did you happen to call `record.attachment[:derivative_name]` when you meant to call `record.attachment(:derivative_name)`?"
          else
            super
          end
        end
      end

      # Adds compatibility with how the versions plugin stores processed files.
      module VersionsCompatibility
        def load_data(data)
          return super if data.nil?
          return super if data["derivatives"] || data[:derivatives]
          return super if (data["id"] || data[:id]).is_a?(String)

          data     = data.dup
          original = data.delete("original") || data.delete(:original) || {}

          super original.merge("derivatives" => data)
        end
      end
    end

    register_plugin(:derivatives, Derivatives)
  end
end
