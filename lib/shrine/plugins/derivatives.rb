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

      # Path-level tree operations for the concurrent derivative commit
      # machinery. A derivative tree is a nested Hash whose leaves are
      # Shrine::UploadedFile objects (or their serialized data hashes).
      # Paths are arrays of symbol segments; a single name is normalized to
      # a one-element path.
      module PathTree
        extend self

        def path_key(path)
          normalize_path(path).map(&:to_s).join("/")
        end

        def normalize_path(path)
          Array(path).flatten.compact.map do |key|
            key.is_a?(String) ? key.to_sym : key
          end
        end

        def prefix?(prefix, path)
          prefix = normalize_path(prefix)
          path   = normalize_path(path)
          prefix.length < path.length && path[0, prefix.length] == prefix
        end

        # Coerces an Attacher, an Attacher#data hash (with the
        # "derivatives" wrapper), a serialized derivatives hash or a
        # materialized tree into a nested symbol-keyed tree. When
        # +shrine_class+ is supplied, serialized leaf hashes are rebuilt as
        # UploadedFile instances bound to that Shrine subclass, so storage
        # lookup resolves the storages registered on the same uploader.
        def coerce_tree(input, shrine_class = nil)
          return {} if input.nil?

          if input.respond_to?(:derivatives) && !input.is_a?(Hash)
            return coerce_tree(input.derivatives, shrine_class)
          end

          unless input.is_a?(Hash)
            fail ArgumentError, "cannot coerce #{input.inspect} into a derivative tree"
          end

          if input.key?("derivatives") || input.key?(:derivatives)
            return coerce_tree(input["derivatives"] || input[:derivatives], shrine_class)
          end

          input.each_with_object({}) do |(key, value), tree|
            tree[normalize_path(key).first] = coerce_node(value, shrine_class)
          end
        end

        def coerce_node(value, shrine_class = nil)
          if leaf_data?(value)
            if shrine_class && value.is_a?(Hash)
              shrine_class.uploaded_file(value)
            else
              value
            end
          elsif value.is_a?(Hash)
            coerce_tree(value, shrine_class)
          else
            value
          end
        end

        # Rebuilds any serialized leaf hashes left in a merged tree as
        # UploadedFile instances bound to +shrine_class+.
        def materialize_leaves!(tree, shrine_class)
          return tree unless tree.is_a?(Hash)

          tree.each do |key, value|
            if leaf_data?(value) && !value.is_a?(Shrine::UploadedFile)
              tree[key] = shrine_class.uploaded_file(value)
            elsif value.is_a?(Hash)
              materialize_leaves!(value, shrine_class)
            end
          end

          tree
        end

        def leaf_data?(value)
          value.is_a?(Shrine::UploadedFile) ||
            (value.is_a?(Hash) && (value["id"] || value[:id]))
        end

        # Stable identity of a stored leaf across reconstructed instances.
        def identity(leaf)
          return nil if leaf.nil?

          if leaf.respond_to?(:storage_key) && leaf.respond_to?(:id)
            [leaf.storage_key.to_s, leaf.id.to_s]
          elsif leaf.is_a?(Hash)
            [(leaf["storage"] || leaf[:storage]).to_s, (leaf["id"] || leaf[:id]).to_s]
          else
            [leaf.class.name, leaf.object_id.to_s]
          end
        end

        # Locates a path. Returns a hash with :state (:missing, :leaf,
        # :group or :blocked), :node and, when an ancestor is a leaf,
        # :blocked_path pointing at the colliding parent path.
        def locate(tree, path)
          path = normalize_path(path)
          node = tree

          path.each_with_index do |key, index|
            return { state: :missing } unless node.is_a?(Hash) && node.key?(key)

            node = node[key]
            last = index == path.length - 1

            if last
              if node.is_a?(Hash) && !leaf_data?(node)
                return { state: :group, node: node }
              end
              return { state: :leaf, node: node }
            end

            unless node.is_a?(Hash)
              return { state: :blocked, node: node, blocked_path: path[0..index] }
            end
          end

          { state: :missing }
        end

        def set_path!(tree, path, value)
          path = normalize_path(path)
          node = tree

          path[0..-2].each do |key|
            node[key] ||= {}
            node = node[key]
          end

          node[path.last] = value
          tree
        end

        def delete_path!(tree, path)
          path    = normalize_path(path)
          parents = path[0..-2]
          node    = tree

          parents.each do |key|
            return tree unless node.is_a?(Hash) && node[key].is_a?(Hash)
            node = node[key]
          end

          target = parents.empty? ? tree : node
          target.delete(path.last) if target.is_a?(Hash)
          prune_empty_groups!(tree)
          tree
        end

        def prune_empty_groups!(node)
          return unless node.is_a?(Hash)

          node.each do |key, value|
            next unless value.is_a?(Hash) && !leaf_data?(value)
            prune_empty_groups!(value)
            node.delete(key) if value.empty?
          end
        end

        # Yields [path_array, leaf] for every leaf in a nested tree.
        def flatten(tree, path = [], &block)
          return enum_for(__method__, tree, path) unless block_given?

          tree.each do |key, value|
            current = [*path, key]
            if value.is_a?(Hash) && !leaf_data?(value)
              flatten(value, current, &block)
            else
              yield current, value
            end
          end
        end

        # Returns [[path, leaf], ...] for a path that may name a leaf or a
        # whole parent group.
        def leaves_at(tree, path)
          found = locate(tree, path)

          case found[:state]
          when :leaf
            [[normalize_path(path), found[:node]]]
          when :group
            result = []
            flatten(found[:node], normalize_path(path)) do |leaf_path, leaf|
              result << [leaf_path, leaf]
            end
            result
          else
            []
          end
        end

        def referenced_identities(tree)
          flatten(tree).map { |_, leaf| identity(leaf) }
        end

        def deep_copy(tree)
          case tree
          when Hash
            tree.each_with_object({}) { |(key, value), copy| copy[key] = deep_copy(value) }
          when Array
            tree.map { |value| deep_copy(value) }
          else
            tree
          end
        end

        # Stable leaf signature for comparing two subtrees.
        def signature(tree)
          flatten(tree)
            .sort_by { |path, _| path.map(&:to_s) }
            .map { |path, leaf| [path.map(&:to_s), identity(leaf)] }
        end
      end

      # Raised when a path cannot be addressed because a parent naming group
      # and a single leaf occupy the same path. The exception carries the
      # actual affected path.
      class PathCollisionError < Shrine::Error
        attr_reader :path

        def initialize(path, message = nil)
          @path = PathTree.normalize_path(path)
          super(message || "derivative path collision at #{PathTree.path_key(@path)}")
        end
      end

      # One path-level intent of a derivation task: either put a (possibly
      # empty) uploaded result at a path or explicitly withdraw a path.
      class PathChange
        attr_reader :path, :intent, :file

        def initialize(path, intent, file = nil)
          @path   = PathTree.normalize_path(path)
          @intent = intent.to_sym
          @file   = file
        end

        def put?
          intent == :put
        end

        def remove?
          intent == :remove
        end

        # Rebuilds a serialized leaf hash against the committing uploader.
        def materialize!(shrine_class)
          if @file.is_a?(Hash) && (@file["id"] || @file[:id])
            @file = shrine_class.uploaded_file(@file)
          end
          self
        end
      end

      # A task's path-scoped change set together with the base view ("h1")
      # the task started from.
      class Changeset
        attr_reader :base, :entries

        def initialize(base: nil, entries: [])
          @base    = base
          @entries = entries
        end

        def self.build(base = nil)
          changeset = new(base: base)
          yield changeset if block_given?
          changeset
        end

        def put(path, file)
          @entries << PathChange.new(path, :put, file)
          self
        end

        def remove(path)
          @entries << PathChange.new(path, :remove)
          self
        end

        def empty?
          entries.empty?
        end

        # Derives a change set by diffing the base view against a task's
        # resulting view. This bridges tasks that used the classic
        # #add_derivative / #remove_derivative entry points on an attacher
        # loaded from the same base data.
        def self.from_diff(base, current)
          base_tree    = PathTree.coerce_tree(base)
          current_tree = PathTree.coerce_tree(current)
          changeset    = new(base: base_tree)

          base_leaves    = PathTree.flatten(base_tree).to_h
          current_leaves = PathTree.flatten(current_tree).to_h

          current_leaves.each do |path, leaf|
            old_leaf = base_leaves[path]
            if old_leaf.nil? || PathTree.identity(old_leaf) != PathTree.identity(leaf)
              changeset.put(path, leaf)
            end
          end

          base_leaves.each_key do |path|
            changeset.remove(path) unless current_leaves.key?(path)
          end

          changeset
        end
      end

      # A single rejected path decision. Conflicts never perform a write.
      class Conflict
        attr_reader :path, :kind, :message, :base, :latest

        def initialize(path:, kind:, message: nil, base: nil, latest: nil)
          @path    = PathTree.normalize_path(path)
          @kind    = kind.to_sym
          @message = message ||
            "conflict at derivative path #{PathTree.path_key(@path)} (#{@kind})"
          @base    = base
          @latest  = latest
        end

        def write_performed?
          false
        end

        def to_h
          {
            "path"            => PathTree.path_key(@path),
            "kind"            => @kind.to_s,
            "message"         => @message,
            "write_performed" => false,
          }
        end
      end

      # The receipt returned by Attacher#commit_derivatives. It distinguishes
      # applied path decisions, conflicts (with the affected path and kind),
      # read-back verification checks and deferred object cleanup.
      class CommitReceipt
        attr_reader :status, :changeset, :conflicts, :applied, :checks, :deleted, :data, :tree

        def initialize(status:, changeset:, conflicts: [], applied: {}, checks: [],
                       deleted: [], data: nil, tree: nil)
          @status    = status.to_sym
          @changeset = changeset
          @conflicts = conflicts
          @applied   = applied
          @checks    = checks
          @deleted   = deleted
          @data      = data
          @tree      = tree
        end

        def self.committed(**attributes)
          new(status: :committed, **attributes)
        end

        def self.blocked(changeset, conflicts)
          new(status: :conflict, changeset: changeset, conflicts: conflicts)
        end

        def self.verification_failed(changeset, checks)
          new(status: :verification_failed, changeset: changeset, checks: checks)
        end

        def committed?
          status == :committed
        end

        def ok?
          committed?
        end
        alias successful? ok?

        def conflict?
          conflicts.any?
        end

        def verified?
          committed? && checks.all? { |check| check[:matches] }
        end

        def conflict_paths
          conflicts.map(&:path)
        end

        # Path arrays (symbol segments) for every decision in application
        # order.
        def applied_paths
          applied.keys
        end

        def wrote_paths
          applied.select { |_, action| %i[added updated removed].include?(action) }.keys
        end

        # Slash-joined path keys for withdrawn paths, e.g. ["public"].
        def removed_paths
          applied
            .select { |_, action| action == :removed }
            .keys
            .map { |path| PathTree.path_key(path) }
        end

        def to_h
          {
            "status"     => status.to_s,
            "committed"  => committed?,
            "verified"   => verified?,
            "applied"    => applied.transform_keys { |path| PathTree.path_key(path) }.transform_values(&:to_s),
            "wrote"      => wrote_paths.map { |path| PathTree.path_key(path) },
            "removed"    => removed_paths,
            "conflicts"  => conflicts.map(&:to_h),
            "checks"     => checks,
            "deleted"    => deleted,
          }
        end

        def as_json(*)
          to_h
        end
      end

      # Pure three-way path merge planner. It never uploads, deletes or
      # mutates its inputs.
      module CommitPlanner
        extend self

        Plan = Struct.new(:tree, :conflicts, :decisions, :removed_leaves, keyword_init: true)

        def plan(base:, latest:, changeset:)
          base_tree   = PathTree.coerce_tree(base)
          latest_tree = PathTree.coerce_tree(latest)
          conflicts   = []
          decisions   = []

          validate_changeset(changeset, conflicts)
          changeset.entries.each do |change|
            evaluate(change, base_tree, latest_tree, conflicts, decisions)
          end

          if conflicts.any?
            return Plan.new(tree: nil, conflicts: conflicts, decisions: [], removed_leaves: [])
          end

          merged         = PathTree.deep_copy(latest_tree)
          removed_leaves = []

          decisions.each do |change, action|
            case change.intent
            when :put
              PathTree.set_path!(merged, change.path, change.file)
            when :remove
              next unless action == :removed

              PathTree.leaves_at(merged, change.path).each do |leaf_path, leaf|
                removed_leaves << [leaf_path, leaf]
              end
              PathTree.delete_path!(merged, change.path)
            end
          end

          Plan.new(tree: merged, conflicts: conflicts, decisions: decisions, removed_leaves: removed_leaves)
        end

        private

        def validate_changeset(changeset, conflicts)
          seen = {}

          changeset.entries.each do |change|
            path = change.path

            if (previous = seen[path])
              if previous.intent != change.intent ||
                 (change.put? && PathTree.identity(previous.file) != PathTree.identity(change.file))
                conflicts << Conflict.new(
                  path: path, kind: :ambiguous_changeset,
                  message: "path #{PathTree.path_key(path)} has conflicting intents in the same change set"
                )
              end
            else
              seen[path] = change
            end

            seen.each_key do |other|
              next if other == path

              if PathTree.prefix?(other, path)
                conflicts << Conflict.new(
                  path: other, kind: :group_leaf_collision,
                  message: "path #{PathTree.path_key(other)} is both a target leaf and a parent of #{PathTree.path_key(path)}"
                )
              elsif PathTree.prefix?(path, other)
                conflicts << Conflict.new(
                  path: path, kind: :group_leaf_collision,
                  message: "path #{PathTree.path_key(path)} is both a target leaf and a parent of #{PathTree.path_key(other)}"
                )
              end
            end
          end
        end

        def evaluate(change, base, latest, conflicts, decisions)
          if change.put?
            evaluate_put(change, base, latest, conflicts, decisions)
          else
            evaluate_remove(change, base, latest, conflicts, decisions)
          end
        end

        def evaluate_put(change, base, latest, conflicts, decisions)
          path         = change.path
          base_state   = PathTree.locate(base, path)
          latest_state = PathTree.locate(latest, path)
          new_identity = PathTree.identity(change.file)
          label        = PathTree.path_key(path)

          if latest_state[:state] == :blocked
            conflicts << Conflict.new(
              path: latest_state[:blocked_path] || path, kind: :group_leaf_collision,
              message: "cannot write #{label}: an ancestor path is a single leaf"
            )
            return
          end

          if latest_state[:state] == :group
            conflicts << Conflict.new(
              path: path, kind: :group_leaf_collision,
              message: "cannot write a leaf at #{label}: the path names a parent group"
            )
            return
          end

          if latest_state[:state] == :leaf
            latest_identity = PathTree.identity(latest_state[:node])

            if latest_identity == new_identity
              decisions << [change, :unchanged]
              return
            end

            if base_state[:state] == :leaf && PathTree.identity(base_state[:node]) == latest_identity
              decisions << [change, :updated]
              return
            end

            if base_state[:state] == :missing
              conflicts << Conflict.new(
                path: path, kind: :concurrent_add,
                message: "path #{label} was added by another task after the base view; the put conflicts"
              )
              return
            end

            conflicts << Conflict.new(
              path: path, kind: :concurrent_update,
              message: "path #{label} changed in the latest view since the base view"
            )
            return
          end

          # The latest view is missing the path.
          if base_state[:state] == :leaf
            conflicts << Conflict.new(
              path: path, kind: :concurrent_remove,
              message: "path #{label} was withdrawn by another task after the base view; the put conflicts"
            )
            return
          end

          if base_state[:state] == :group || base_state[:state] == :blocked
            conflicts << Conflict.new(
              path: path, kind: :group_leaf_collision,
              message: "path #{label} has a group/leaf shape change between the views"
            )
            return
          end

          decisions << [change, base_state[:state] == :missing ? :added : :updated]
        end

        def evaluate_remove(change, base, latest, conflicts, decisions)
          path         = change.path
          base_state   = PathTree.locate(base, path)
          latest_state = PathTree.locate(latest, path)
          label        = PathTree.path_key(path)

          if latest_state[:state] == :blocked
            conflicts << Conflict.new(
              path: latest_state[:blocked_path] || path, kind: :group_leaf_collision,
              message: "cannot remove #{label}: an ancestor path is a single leaf"
            )
            return
          end

          if latest_state[:state] == :missing
            decisions << [change, base_state[:state] == :missing ? :unchanged : :removed]
            return
          end

          if base_state[:state] == :missing
            conflicts << Conflict.new(
              path: path, kind: :remove_concurrent_add,
              message: "cannot withdraw #{label}: the path was added after the base view"
            )
            return
          end

          if same_subtree?(base_state[:node], latest_state[:node])
            decisions << [change, :removed]
          else
            conflicts << Conflict.new(
              path: path, kind: :concurrent_change_vs_remove,
              message: "path #{label} changed in the latest view; the withdrawal conflicts"
            )
          end
        end

        def same_subtree?(base_node, latest_node)
          return PathTree.identity(base_node) == PathTree.identity(latest_node) unless base_node.is_a?(Hash)
          return false unless latest_node.is_a?(Hash)

          PathTree.signature(base_node) == PathTree.signature(latest_node)
        end
      end

      module AttacherMethods
        attr_reader :derivatives

        # Adds the ability to accept derivatives.
        def initialize(derivatives: {}, **options)
          super(**options)

          @derivatives       = derivatives
          @derivatives_mutex = Mutex.new if shrine_class.derivatives_options[:mutex]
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

        # Commits a path-scoped derivative changeset.
        #
        # Unlike #merge_derivatives (which deep-merges whole trees) or
        # assigning #derivatives (which fully replaces the relationship),
        # this method only touches the paths the task actually changed. It
        # re-reads the latest tree (from `latest:` data or a `reload:`
        # callable), performs a three-way merge against the changeset's
        # base view, and returns a CommitReceipt.
        #
        # When a path conflicts (concurrent add/update/remove or a
        # group/leaf collision), the receipt reports every conflict and
        # the commit performs no relationship write and no deletion. On a
        # clean commit the merged tree is installed, read back through
        # serialized data and verified against the selected paths; only
        # after that verification may detached old objects be deleted
        # (`delete_removed: true`), and objects still referenced by another
        # remaining path are kept.
        #
        #     changeset = Shrine::DerivativeChangeset.build(h1_data) do |cs|
        #       cs.put(:download, uploaded_download)
        #       cs.remove(:public)
        #     end
        #     receipt = attacher.commit_derivatives(changeset, latest: latest_data)
        #     receipt.committed? #=> true
        #     attacher.data      #=> merged attachment data
        def commit_derivatives(changeset = nil, base: nil, latest: nil, reload: nil,
                              delete_removed: false, verify_readback: true, &block)
          changeset = build_derivative_changeset(changeset, base, &block)
          shrine    = shrine_class

          changeset.entries.each { |change| change.materialize!(shrine) if change.put? }

          base_tree   = PathTree.coerce_tree(changeset.base || base, shrine)
          latest_tree = resolve_latest_derivative_tree(latest, reload, shrine)
          plan        = CommitPlanner.plan(base: base_tree, latest: latest_tree, changeset: changeset)

          if plan.conflicts.any?
            return CommitReceipt.blocked(changeset, plan.conflicts)
          end

          PathTree.materialize_leaves!(plan.tree, shrine)

          previous_derivatives = @derivatives
          begin
            set_derivatives(plan.tree)

            checks = verify_readback ? commit_readback_checks(changeset) : []
            if verify_readback && checks.any? { |check| !check[:matches] }
              @derivatives = previous_derivatives
              set_derivatives(previous_derivatives)
              return CommitReceipt.verification_failed(changeset, checks)
            end

            deleted = delete_removed ? delete_detached_derivatives(plan.removed_leaves, plan.tree) : []
            applied = plan.decisions.each_with_object({}) do |(change, action), hash|
              hash[change.path] = action
            end

            CommitReceipt.committed(
              changeset: changeset,
              applied:   applied,
              checks:    checks,
              deleted:   deleted,
              data:      data,
              tree:      plan.tree,
            )
          rescue StandardError
            @derivatives = previous_derivatives if previous_derivatives
            raise
          end
        end

        alias submit_derivatives commit_derivatives

        # Plans a path-scoped commit without mutating the attacher. Returns
        # the CommitReceipt that #commit_derivatives would return.
        def plan_derivative_commit(changeset = nil, base: nil, latest: nil, reload: nil, &block)
          changeset = build_derivative_changeset(changeset, base, &block)
          shrine    = shrine_class

          changeset.entries.each { |change| change.materialize!(shrine) if change.put? }

          base_tree   = PathTree.coerce_tree(changeset.base || base, shrine)
          latest_tree = resolve_latest_derivative_tree(latest, reload, shrine)
          plan        = CommitPlanner.plan(base: base_tree, latest: latest_tree, changeset: changeset)

          if plan.conflicts.any?
            CommitReceipt.blocked(changeset, plan.conflicts)
          else
            applied = plan.decisions.each_with_object({}) do |(change, action), hash|
              hash[change.path] = action
            end
            CommitReceipt.committed(
              changeset: changeset,
              applied:   applied,
              checks:    [],
              deleted:   [],
              data:      nil,
              tree:      plan.tree,
            )
          end
        end

        private

        def build_derivative_changeset(changeset, base, &block)
          case changeset
          when Changeset
            changeset
          when Hash
            built = Changeset.new(base: changeset[:base] || base)
            (changeset[:put] || changeset[:puts] || {}).each { |path, file| built.put(path, file) }
            Array(changeset[:remove] || changeset[:removes]).each { |path| built.remove(path) }
            built
          when nil
            if block
              Changeset.build(base, &block)
            else
              Changeset.new(base: base)
            end
          else
            fail ArgumentError, "expected a Changeset or Hash, got #{changeset.inspect}"
          end
        end

        def resolve_latest_derivative_tree(latest, reload, shrine)
          if reload
            reloaded = reload.respond_to?(:call) ? reload.call : reload
            return PathTree.coerce_tree(reloaded, shrine)
          end

          return PathTree.coerce_tree(latest, shrine) unless latest.nil?

          PathTree.coerce_tree(@derivatives, shrine)
        end

        # Re-serializes the committed tree and reads it back through a fresh
        # attacher, confirming each selected path points at the object this
        # commit actually installed (and removed paths are gone).
        def commit_readback_checks(changeset)
          roundtrip = self.class.from_data(data)

          changeset.entries.map do |change|
            actual = roundtrip.get(*change.path)
            matches =
              if change.put?
                PathTree.identity(actual) == PathTree.identity(change.file)
              else
                actual.nil?
              end

            {
              path:     PathTree.path_key(change.path),
              intent:   change.intent.to_s,
              matches:  matches,
              expected: change.put? ? PathTree.identity(change.file) : nil,
              actual:   actual ? PathTree.identity(actual) : nil,
            }
          end
        end

        # Deletes detached old objects only when no remaining path references
        # the same stored identity. Shared objects (one physical file linked
        # from several paths) are preserved.
        def delete_detached_derivatives(removed_leaves, merged_tree)
          referenced = PathTree.referenced_identities(merged_tree)
          deleted    = []

          removed_leaves.each do |leaf_path, leaf|
            next if referenced.include?(PathTree.identity(leaf))
            next unless leaf.respond_to?(:delete)

            leaf.delete
            deleted << {
              "path"    => PathTree.path_key(leaf_path),
              "id"      => leaf.id,
              "storage" => leaf.storage_key.to_s,
            }
          end

          deleted
        end

        public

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
          result = super
          set_derivatives({}) unless shrine_class.derivatives_options[:keep_derivatives]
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

# Convenience aliases for the path-scoped derivative commit API. These are
# resolved when the derivatives plugin file is loaded (i.e. when
# `plugin :derivatives` is evaluated).
Shrine::DerivativePathTree      = Shrine::Plugins::Derivatives::PathTree
Shrine::DerivativePathChange    = Shrine::Plugins::Derivatives::PathChange
Shrine::DerivativeChangeset     = Shrine::Plugins::Derivatives::Changeset
Shrine::DerivativeConflict      = Shrine::Plugins::Derivatives::Conflict
Shrine::DerivativeCommitReceipt = Shrine::Plugins::Derivatives::CommitReceipt
Shrine::DerivativePathCollision = Shrine::Plugins::Derivatives::PathCollisionError
