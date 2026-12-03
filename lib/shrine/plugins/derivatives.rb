# frozen_string_literal: true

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

      def self.load_dependencies(uploader, **)
        uploader.plugin :default_url
      end

      def self.configure(uploader, log_subscriber: LOG_SUBSCRIBER, versions_compatibility: false, **opts)
        uploader.opts[:derivatives] ||= { processors: {}, processor_settings: {}, storage: proc { store_key }, mutex: true }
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
        end

        def define_model_methods(name)
          super if defined?(super)

          define_method(:"#{name}_derivatives!") do |*args, **options|
            send(:"#{name}_attacher").create_derivatives(*args, **options)
          end
        end
      end

      # Represents a derivative path that the operator explicitly withdrew.
      # It is returned by Attacher#get so that callers can distinguish a path
      # which was never generated from one which must not fall back to an
      # older copy.
      class Withdrawn
        attr_reader :path

        def initialize(path)
          @path = path
        end

        def read(*)
          "withdrawn"
        end

        def open(*)
          block_given? ? yield(self) : self
        end

        def rewind
          self
        end

        def eof?
          true
        end

        def exists?
          false
        end

        def delete
        end

        def url(**)
        end

        def data
        end

        def withdrawn?
          true
        end

        def to_s
          "withdrawn"
        end

        def inspect
          "#<#{self.class.name} path=#{path.inspect}>"
        end

        def ==(other)
          other.is_a?(Withdrawn) && other.path == path
        end
        alias eql? ==

        def hash
          [self.class, path].hash
        end
      end

      WithdrawnDerivative = Withdrawn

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
        attr_reader :derivatives, :derivative_withdrawals

        # Adds the ability to accept derivatives.
        def initialize(derivatives: {}, derivative_withdrawals: {}, **options)
          super(**options)

          @derivatives            = derivatives
          @derivative_withdrawals = shrine_class.derivative_withdrawals(derivative_withdrawals || {})
          @derivatives_mutex      = Mutex.new if shrine_class.derivatives_options[:mutex]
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

          return Withdrawn.new(Array(path)) if derivative_withdrawn?(*Array(path))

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

          return nil if derivative_withdrawn?(*Array(path))

          url   = derivatives.dig(*path)&.url(**options)
          url ||= default_url(**options, derivative: path)
          url
        end

        # Records that one or more derivative paths have been explicitly
        # withdrawn. Unlike removing a key from the derivative tree, the
        # withdrawal remains serialized and prevents fallback candidates
        # from being used again.
        def withdraw_derivatives(*paths, delete: false, **metadata)
          paths.map { |path| withdraw_derivative(path, delete: delete, **metadata) }
        end

        # Withdraws a single derivative path and returns its withdrawal record.
        # Nested paths are supported with an array:
        #
        #     attacher.withdraw_derivative([:gallery, :photo])
        def withdraw_derivative(path, delete: false, **metadata)
          remove_derivative(path, delete: delete, record_withdrawal: false)
          record_derivative_withdrawal(withdrawal_path(path), metadata)
        end

        # Returns the persisted withdrawal record for an exact path, or nil.
        def derivative_withdrawal_record(path)
          @derivative_withdrawals[withdrawal_path(path)]
        end

        # Returns true for an exact withdrawal or a withdrawn ancestor group.
        # A concrete derivative written directly to a child after an ancestor
        # withdrawal is an explicit publication for that child only.
        def derivative_withdrawn?(*path)
          return @derivative_withdrawals.any? if path.empty?

          target = withdrawal_path(path)
          return false if derivative_published_at?(target) &&
                          !@derivative_withdrawals.key?(target)

          @derivative_withdrawals.any? do |withdrawn_path, _record|
            withdrawal_path_prefix?(withdrawn_path, target)
          end
        end

        # Distinguishes missing keys, explicit null values, published leaves,
        # and persisted withdrawals.
        def derivative_state(*path)
          target = withdrawal_path(path)

          return :withdrawn if @derivative_withdrawals.key?(target)
          return :published if derivative_published_at?(target)
          return :empty if derivative_explicit_empty?(target)
          return :withdrawn if @derivative_withdrawals.any? do |withdrawn_path, _|
            withdrawal_path_prefix?(withdrawn_path, target)
          end

          :missing
        end

        # Removes the withdrawal record for one exact path. Publishing a
        # written leaf clears only that path's withdrawal record.
        def clear_derivative_withdrawal(path)
          @derivative_withdrawals.delete(withdrawal_path(path))
        end

        alias withdrawn_derivative? derivative_withdrawn?
        alias revoke_derivative withdraw_derivative
        alias revoke_derivatives withdraw_derivatives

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
            if derivative && cached?(derivative)
              upload_derivative(path, derivative, **options)
            else
              derivative
            end
          end

          set_derivatives(stored_derivatives) unless derivatives == stored_derivatives
        end

        # In addition to deleting the main file it also deletes any derivatives.
        #
        #     attacher.add_derivatives({ thumb: thumb })
        #     attacher.derivatives[:thumb].exists? #=> true
        #     attacher.destroy
        #     attacher.derivatives[:thumb].exists? #=> false
        def destroy
          super
          delete_derivatives
        end

        # Calls processor and adds returned derivatives.
        #
        #     Attacher.derivatives_processor :my_processor do |original|
        #       # ...
        #     end
        #
        #     attacher.create_derivatives(:my_processor)
        def create_derivatives(*args, storage: nil, **options)
          files = process_derivatives(*args, **options)
          add_derivatives(files, storage: storage)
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
            upload_derivative(path, file, **options) unless file.nil?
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
        def merge_derivatives(new_derivatives, derivative_withdrawals: nil)
          if new_derivatives.respond_to?(:derivatives) &&
             new_derivatives.respond_to?(:derivative_withdrawals)
            derivative_withdrawals ||= new_derivatives.derivative_withdrawals
            new_derivatives = new_derivatives.derivatives
          end

          derivatives_synchronize do
            merged_derivatives = deep_merge_derivatives(derivatives, new_derivatives)

            @derivatives = merged_derivatives
            merge_derivative_withdrawals(derivative_withdrawals) if derivative_withdrawals
            clear_derivative_withdrawals_for_tree(new_derivatives)
            set file

            derivatives
          end
        end

        # Merges persisted withdrawal records from another attacher or data
        # snapshot, preserving records for paths not present in this branch.
        def merge_derivative_withdrawals(withdrawals)
          @derivative_withdrawals.merge!(shrine_class.derivative_withdrawals(withdrawals))
          set file
          @derivative_withdrawals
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
        def remove_derivatives(*paths, delete: false, record_withdrawal: true)
          removed_derivatives = paths.map do |path|
            path = withdrawal_path(path)

            removed = if path.one?
              derivatives.delete(path.first)
            else
              parent = derivatives.dig(*path[0..-2])
              parent.is_a?(Hash) || parent.is_a?(Array) ? parent.delete(path[-1]) : nil
            end

            record_derivative_withdrawal(path) if record_withdrawal

            removed
          end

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
          map_derivative(derivatives) { |_, derivative| derivative&.delete }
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
              derivative&.data
            end
          end

          if derivative_withdrawals.any?
            result ||= {}
            result["derivative_withdrawals"] = serialize_derivative_withdrawals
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

          derivatives_data = data.delete("derivatives") || data.delete(:derivatives) || {}
          withdrawals_data = data.delete("derivative_withdrawals") ||
                             data.delete(:derivative_withdrawals) ||
                             data.delete("withdrawn_derivatives") ||
                             data.delete(:withdrawn_derivatives) ||
                             data.delete("withdrawals") ||
                             data.delete(:withdrawals) || {}

          @derivatives            = shrine_class.derivatives(derivatives_data)
          @derivative_withdrawals = shrine_class.derivative_withdrawals(withdrawals_data)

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
          result = super
          unless shrine_class.derivatives_options[:keep_derivatives]
            set_derivatives({})
            @derivative_withdrawals = {}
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
          clear_derivative_withdrawals_for_tree(derivatives)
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

        def withdrawal_path(path)
          if path.is_a?(Array) && path.one? && path.first.is_a?(Array)
            path = path.first
          end

          Array(path).map do |key|
            key.is_a?(String) ? key.to_sym : key
          end
        end

        def withdrawal_path_prefix?(prefix, path)
          prefix = Array(prefix)
          path   = Array(path)

          path.length >= prefix.length &&
            prefix.each_with_index.all? { |segment, index| segment == path[index] }
        end

        def derivative_tree_value(path)
          node = derivatives

          path.each do |key|
            case node
            when Hash
              return [false, nil] unless node.key?(key)
              node = node[key]
            when Array
              return [false, nil] unless key.is_a?(Integer) && key >= 0 && key < node.length
              node = node[key]
            else
              return [false, nil]
            end
          end

          [true, node]
        end

        def derivative_published_at?(path)
          _found, value = derivative_tree_value(path)
          value.is_a?(shrine_class::UploadedFile)
        end

        def derivative_explicit_empty?(path)
          found, value = derivative_tree_value(path)
          found && value.nil?
        end

        def record_derivative_withdrawal(path, metadata = {})
          key    = withdrawal_path(path)
          record = @derivative_withdrawals[key] || {}
          record = record.merge(metadata.transform_keys(&:to_s))
          record["path"]      = key.map { |segment| segment.is_a?(Symbol) ? segment.to_s : segment }
          record["withdrawn"] = true
          @derivative_withdrawals[key] = record
          record
        end

        def serialize_derivative_withdrawals
          @derivative_withdrawals.map do |path, record|
            record = (record || {}).dup
            record["path"]      = path.map { |segment| segment.is_a?(Symbol) ? segment.to_s : segment }
            record["withdrawn"] = true unless record.key?("withdrawn") || record.key?(:withdrawn)
            record
          end
        end

        def clear_derivative_withdrawals_for_tree(tree, path = [])
          case tree
          when Hash
            tree.each do |key, value|
              clear_derivative_withdrawals_for_tree(value, [*path, key])
            end
          when Array
            tree.each_with_index do |value, index|
              clear_derivative_withdrawals_for_tree(value, [*path, index])
            end
          else
            clear_derivative_withdrawal(path) if tree.is_a?(shrine_class::UploadedFile)
          end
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
          path = Array(path)
          path = path.first if path.one? && path.first.is_a?(Array)
          path = path.map { |key| key.is_a?(String) ? key.to_sym : key }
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
          if o2.nil?
            o1
          elsif o1.is_a?(Hash) && o2.is_a?(Hash)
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
            ) { |_, value| value.nil? ? nil : uploaded_file(value) }
          else
            fail ArgumentError, "cannot convert #{object.inspect} to derivatives"
          end
        end

        # Converts serialized withdrawal records into a path-keyed hash.
        #
        # The canonical format is an array of records containing a `"path"`
        # array. Flat path-keyed hashes are also accepted, and missing data
        # produces an empty hash so old JSON loads normally.
        def derivative_withdrawals(object)
          case object
          when nil
            {}
          when String
            derivative_withdrawals(JSON.parse(object))
          when Array
            object.each_with_object({}) do |entry, hash|
              path, record = withdrawal_entry(entry)
              hash[path] = record
            end
          when Hash
            object.each_with_object({}) do |(key, value), hash|
              path   = withdrawal_path_key(key)
              record = value.is_a?(Hash) ? value.dup : { "withdrawn" => true, "record" => value }
              record = record.transform_keys(&:to_s)
              record["path"]      = path.map { |segment| segment.is_a?(Symbol) ? segment.to_s : segment }
              record["withdrawn"] = true
              hash[path] = record
            end
          else
            fail ArgumentError, "cannot convert #{object.inspect} to derivative withdrawals"
          end
        end

        def withdrawal_entry(entry)
          case entry
          when Hash
            raw_path = entry["path"] || entry[:path] || entry["paths"] || entry[:paths]
            path     = raw_path ? withdrawal_path_key(raw_path) : []
            record   = entry.transform_keys(&:to_s)
            record["path"]      = path.map { |segment| segment.is_a?(Symbol) ? segment.to_s : segment }
            record["withdrawn"] = true
            [path, record]
          when Array
            path = withdrawal_path_key(entry)
            [path, { "path" => path.map(&:to_s), "withdrawn" => true }]
          when String, Symbol
            path = [entry.to_sym]
            [path, { "path" => [entry.to_s], "withdrawn" => true }]
          else
            fail ArgumentError, "cannot convert #{entry.inspect} to a derivative withdrawal record"
          end
        end

        def withdrawal_path_key(key)
          case key
          when Array
            key.map { |segment| withdrawal_path_segment(segment) }
          when String
            return key.split("/").map { |segment| withdrawal_path_segment(segment) } if key.include?("/")
            [withdrawal_path_segment(key)]
          when Symbol
            [key]
          else
            [key]
          end
        end

        def withdrawal_path_segment(segment)
          return Integer(segment) if segment.is_a?(String) && segment.match?(/\A-?\d+\z/)
          segment.is_a?(String) ? segment.to_sym : segment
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
