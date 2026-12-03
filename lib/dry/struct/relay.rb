# frozen_string_literal: true

module Dry
  class Struct
    # Versioned contract-chain relay.
    #
    # The relay sits between an upstream archive/exchange service and downstream
    # modules that may only understand a newer (or older) business contract. It
    # keeps two kinds of data strictly separate:
    #
    # * declared business values - validated and coerced by the current
    #   contract and used by the actual flow through normal struct accessors;
    # * version extensions - input segments the current contract does not
    #   declare, preserved verbatim at their real parent path until a target
    #   contract can consume them.
    #
    # Handing a {Delivery} to a target contract validates the segments that
    # target declares, keeps provenance for every source, reports original vs
    # locally produced values, and turns unequal migration values into real
    # conflicts instead of last-wins over the contract chain.
    #
    # @example headline flow
    #   class Part < Dry::Struct
    #     attribute :units, Dry::Types["coercible.integer"]
    #   end
    #   class Envelope < Dry::Struct
    #     attribute :body, Part
    #   end
    #
    #   delivery = Dry::Struct::Relay.receive(
    #     Envelope, body: { units: "7", extra: { note: "seen" } }
    #   )
    #   delivery.record.body.units          # => 7
    #   delivery.fetch(:body, :extra, :note) # => "seen"
    #   delivery.to_h
    #   # => { body: { units: 7, extra: { note: "seen" } } }
    #
    # @api public
    module Relay
      FORMAT = "dry-struct.versioned-delivery/1"

      # Raised when a target handoff finds two semantically different values
      # for the same migrated path and no policy may pick the last one.
      class ConflictError < Error
        attr_reader :conflicts

        def initialize(conflicts)
          @conflicts = conflicts
          super(conflicts.map(&:message).join("; "))
        end
      end

      # Raised when a path operation cannot be applied to the contract tree.
      class PathError < Error; end

      # One staged extension leaf.
      StagedField = ::Struct.new(:path, :value, :origin_version, keyword_init: true) do
        def dotted_path = path.join(".")

        def to_h
          { path: dotted_path, value: value, origin_version: origin_version, kind: :origin_extension }
        end
      end

      # A single migration conflict at an absolute parent path.
      Conflict = ::Struct.new(:path, :origin_value, :explicit_value, :sources, keyword_init: true) do
        def dotted_path = path.join(".")

        def message
          "contract conflict at #{dotted_path}: original extension value " \
            "#{origin_value.inspect} differs from the explicit target value " \
            "#{explicit_value.inspect}; refusing to select the last value"
        end

        def to_h
          {
            path: dotted_path,
            origin_value: origin_value,
            explicit_value: explicit_value,
            sources: sources.map { |source| source.to_h }
          }
        end
      end

      # Path helpers for absolute, parent-aware locations.
      module Paths
        module_function

        def normalize(path)
          Array(path).flatten.map do |segment|
            segment.is_a?(String) ? segment.to_sym : segment
          end
        end

        def dotted(path) = normalize(path).join(".")

        # Flatten a nested hash into `[path_array] => leaf_value`. Hashes are
        # recursed; arrays are kept as leaf values.
        def flatten(hash, prefix = [], out = {})
          return out unless hash.is_a?(Hash)
          hash.each do |key, value|
            path = prefix + [key.is_a?(String) ? key.to_sym : key]
            if value.is_a?(Hash)
              flatten(value, path, out)
            else
              out[path] = value
            end
          end
          out
        end

        # Rebuild a nested hash from a flattened path map.
        def unflatten(map)
          map.each_with_object({}) do |(path, value), root|
            segments = normalize(path)
            current = root
            segments[0...-1].each do |segment|
              current[segment] ||= {}
              current = current[segment]
            end
            current[segments.last] = value
          end
        end

        def struct_class?(klass)
          klass.is_a?(Class) && klass <= Dry::Struct
        end

        def schema_key(schema, segment)
          wanted = segment.to_sym
          schema.keys.find do |key|
            key.name == wanted ||
              key.name.to_s.chomp("?").to_sym == wanted ||
              key.name.to_s == segment.to_s
          end
        end

        # Follow an absolute path through a contract schema tree and answer
        # whether every segment (including the leaf) is declared.
        def declares?(contract, path)
          klass = contract.is_a?(Class) ? contract : contract.class
          segments = normalize(path)
          current = klass
          segments.each_with_index do |segment, index|
            return false unless struct_class?(current)
            next if segment.is_a?(Integer)

            key = schema_key(current.schema, segment)
            return false unless key
            return true if index == segments.length - 1
            current = unwrap_struct_type(key.type)
            return false unless current
          end
          false
        end

        def declared_key?(contract, segment)
          klass = contract.is_a?(Class) ? contract : contract.class
          struct_class?(klass) && !schema_key(klass.schema, segment).nil?
        end

        # Extract the Dry::Struct class nested inside a possibly wrapped type
        # (optional, constrained, constructor, ...).
        def unwrap_struct_type(type, depth = 0)
          return nil if depth > 8 || type.nil?
          return type if struct_class?(type)

          candidates = []
          candidates << type.type if type.respond_to?(:type)
          candidates << type.member if type.respond_to?(:member)
          candidates << type.right if type.respond_to?(:right)
          candidates << type.left if type.respond_to?(:left)

          candidates.compact.each do |candidate|
            return candidate if struct_class?(candidate)
            unwrapped = unwrap_struct_type(candidate, depth + 1)
            return unwrapped if unwrapped
          end
          nil
        end

        # The declared leaf type at a path, when reachable.
        def leaf_type(contract, path)
          klass = contract.is_a?(Class) ? contract : contract.class
          segments = normalize(path)
          current = klass
          leaf = nil
          segments.each_with_index do |segment, index|
            return nil unless struct_class?(current)
            next if segment.is_a?(Integer)

            key = schema_key(current.schema, segment)
            return nil unless key
            leaf = key.type
            break if index == segments.length - 1
            current = unwrap_struct_type(key.type)
            return nil unless current
          end
          leaf
        end

        # Collect every staged extension leaf of a constructed record, indexed
        # by its absolute parent path. Declared struct children are recursed
        # so shared field names are kept under their real parent path.
        def collect_staged(record, prefix = [], origin_version = nil, out = {})
          collect_declared(record, prefix, origin_version, out)
          walk_fragment(record.extension_fragment || EMPTY_HASH, prefix, origin_version, out)
          out
        end

        def collect_declared(struct, prefix, origin_version, out)
          struct.class.schema.each do |key|
            name = ExtensionLayer.public_key_name(key.name)
            value =
              if struct.attributes.key?(key.name)
                struct.attributes[key.name]
              elsif struct.attributes.key?(name)
                struct.attributes[name]
              end
            next if value.nil?

            if value.is_a?(Dry::Struct)
              collect_staged(value, prefix + [name], origin_version, out)
            elsif value.is_a?(Array)
              value.each_with_index do |item, index|
                collect_staged(item, prefix + [name, index], origin_version, out) if item.is_a?(Dry::Struct)
              end
            end
          end
        end

        def walk_fragment(fragment, prefix, origin_version, out)
          fragment.each do |key, value|
            path = prefix + [key.is_a?(String) ? key.to_sym : key]
            if value.is_a?(Hash)
              walk_fragment(value, path, origin_version, out)
            elsif value.is_a?(Array)
              out[path] = StagedField.new(path: path, value: deep_copy(value), origin_version: origin_version)
              value.each_with_index do |item, index|
                walk_fragment(item, path + [index], origin_version, out) if item.is_a?(Hash)
              end
            else
              out[path] = StagedField.new(path: path, value: value, origin_version: origin_version)
            end
          end
        end

        def deep_copy(value)
          ExtensionLayer.deep_copy(value)
        end

        EMPTY_HASH = {}.freeze
        private_constant :EMPTY_HASH
      end

      # Immutable receipt for one accepted delivery. It records the source
      # contract generation and every staged extension path, and can answer
      # which contract versions had not declared a given field.
      class Receipt
        attr_reader :contract_name, :source_version, :staged, :contract

        def initialize(contract_name:, source_version:, staged:, contract: nil)
          @contract_name = contract_name
          @source_version = source_version
          @staged = staged
          @contract = contract
        end

        def paths = staged.keys

        def field_at(path) = staged[Paths.normalize(path)]

        def value_at(path) = field_at(path)&.value

        # Nested extension tree preserving the original parent hierarchy.
        def extension_tree
          staged.each_with_object({}) do |(path, field), tree|
            ExtensionLayer.set_path(tree, path, ExtensionLayer.deep_copy(field.value))
          end
        end

        def declares?(contract_or_class, path) = Paths.declares?(contract_or_class, path)

        # Versions in `lineage` (contract classes sharing this contract name)
        # whose schema does not declare `path`. When lineage is omitted the
        # relay registry for {#contract_name} is used.
        def missing_versions_for(path, lineage = nil)
          classes = lineage || Relay.contract_lineage(contract_name)
          classes
            .reject { |klass| Paths.declares?(klass, path) }
            .map { |klass| klass.respond_to?(:contract_version) ? klass.contract_version : klass.name }
        end

        # Versions that DO declare the path.
        def declaring_versions_for(path, lineage = nil)
          classes = lineage || Relay.contract_lineage(contract_name)
          classes
            .select { |klass| Paths.declares?(klass, path) }
            .map { |klass| klass.respond_to?(:contract_version) ? klass.contract_version : klass.name }
        end

        def to_h
          {
            contract_name: contract_name,
            source_version: source_version,
            staged_fields: staged.values.map(&:to_h),
            extension_tree: extension_tree
          }
        end
      end

      # Result of handing a {Delivery} to one target contract.
      class Handoff
        attr_reader :status, :target, :record, :conflicts, :sources, :adopted, :input

        def initialize(status:, target:, record: nil, conflicts: [], sources: {}, adopted: {}, input: {})
          @status = status
          @target = target
          @record = record
          @conflicts = conflicts
          @sources = sources
          @adopted = adopted
          @input = input
        end

        def ok? = status == :ok
        def conflict? = status == :conflict
        def invalid? = status == :invalid

        # The target's own layered view: validated declared fields plus any
        # segments that target still does not know.
        def values
          record ? record.to_h : Paths.unflatten(adopted)
        end

        # Declared-only business values as consumed by the target flow.
        def business
          record&.to_business_h
        end

        # Provenance report keyed by dotted absolute path. Each entry lists
        # the sources that supplied a value (original extension, target
        # settings/local production, or explicit relay value).
        def provenance
          sources.each_with_object({}) do |(path, entries), report|
            report[Paths.dotted(path)] = entries.map do |entry|
              {
                kind: entry[:kind].to_s,
                version: entry[:version],
                value: entry[:value],
                adopted: entry[:adopted]
              }
            end
          end
        end

        def sources_for(path) = sources[Paths.normalize(path)] || []

        def raise_if_conflict!
          raise ConflictError.new(conflicts) if conflict?
          self
        end

        def to_h
          {
            status: status,
            target: target&.name,
            target_version: target&.respond_to?(:contract_version) ? target.contract_version : nil,
            values: values,
            business: business,
            provenance: provenance,
            conflicts: conflicts.map(&:to_h)
          }
        end
      end

      # The delivery object: validated business record plus version extensions
      # and the receipt that owns provenance and version attribution.
      class Delivery
        attr_reader :contract, :record, :receipt, :patches

        def initialize(contract:, record:, receipt:, patches: [])
          @contract = contract
          @record = record
          @receipt = receipt
          @patches = patches
        end

        # Layered hash view with coerced business values and original
        # extension segments at their positions.
        def to_h = record.to_h

        # Declared-only validated business hash (the classic filtered view).
        def business_h = record.to_business_h

        # Read any path from the layered delivery, e.g.
        # `fetch(:body, :extra, :note)`.
        def fetch(*path)
          ExtensionLayer.dig(to_h, Paths.normalize(path))
        end

        def extensions = receipt.extension_tree

        def staged_fields = receipt.staged

        def to_target(target, explicit: nil, settings: nil, **options)
          Relay.handoff(self, target, explicit: explicit, settings: settings, **options)
        end

        # Hand to a target and raise {ConflictError} when migration values
        # disagree. Schema validation errors still raise `Dry::Struct::Error`.
        def deliver_to_target!(target, **options)
          to_target(target, **options).raise_if_conflict!
        end

        # Apply one correction at `path` and re-validate only the affected
        # nested fragment. All other determined fields and unknown segments
        # remain readable.
        def patch(path, value)
          Relay.patch_delivery(self, path, value)
        end

        def archive = Relay.archive(self)

        def self.replay(archive, contract: nil)
          Relay.replay(archive, contract: contract)
        end
      end

      @registry = Hash.new { |hash, key| hash[key] = [] }

      class << self
        # Register a contract class as a version of its logical contract name.
        def register(klass, name: nil)
          logical = name ||
            (klass.respond_to?(:contract_name) ? klass.contract_name : klass.name) ||
            klass.name
          registry[logical.to_s] << klass unless registry[logical.to_s].include?(klass)
          klass
        end

        def registry = @registry

        def contract_lineage(name) = registry[name.to_s] || []

        def contract_for(name, version: nil)
          lineage = contract_lineage(name)
          return lineage.last if version.nil?

          lineage.find do |klass|
            klass.respond_to?(:contract_version) && klass.contract_version.to_s == version.to_s
          end || lineage.last
        end

        # Receive a raw payload through the source contract and build a
        # {Delivery} with validated business values and staged extensions.
        #
        # The payload may be passed as a positional Hash or as keyword arguments
        # (mirroring `Dry::Struct.new(name: ...)` construction).
        def receive(contract, payload = nil, version: nil, contract_name: nil, **keyword_payload)
          payload ||= keyword_payload
          record = contract.new(payload)
          logical_name = contract_name ||
            (contract.respond_to?(:contract_name) ? contract.contract_name : contract.name)
          register(contract, name: logical_name)
          source_version = version ||
            (contract.respond_to?(:contract_version) ? contract.contract_version : "unversioned")
          staged = Paths.collect_staged(record, [], source_version)
          receipt = Receipt.new(
            contract_name: logical_name,
            source_version: source_version,
            staged: staged,
            contract: contract
          )
          Delivery.new(contract: contract, record: record, receipt: receipt)
        end

        # Build a target handoff report.
        def handoff(delivery, target, explicit: nil, settings: nil)
          register(target)
          origin_map = Paths.flatten(delivery.to_h)
          explicit_map = Paths.flatten(explicit || {})
          settings_map = Paths.flatten(settings || {})
          staged_paths = delivery.receipt.staged

          all_paths = (origin_map.keys + explicit_map.keys + settings_map.keys).uniq
          sources = {}
          adopted = {}
          conflicts = []

          all_paths.sort_by { |path| Paths.dotted(path) }.each do |path|
            entries = []
            if origin_map.key?(path)
              staged = staged_paths.key?(path)
              entries << {
                kind: staged ? :origin_extension : :source_contract,
                version: delivery.receipt.source_version,
                value: origin_map[path]
              }
            end
            if settings_map.key?(path)
              entries << { kind: :target_settings, version: target_version(target), value: settings_map[path] }
            end
            if explicit_map.key?(path)
              entries << { kind: :relay_explicit, version: target_version(target), value: explicit_map[path] }
            end
            sources[path] = entries

            origin_staged = staged_paths.key?(path)
            target_declares = Paths.declares?(target, path)

            if origin_staged && target_declares && explicit_map.key?(path)
              origin_value = origin_map[path]
              explicit_value = explicit_map[path]
              if semantic_equal?(origin_value, explicit_value, target, path)
                adopted[path] = origin_value
                entries.each { |entry| entry[:adopted] = true }
              else
                conflicts << Conflict.new(
                  path: path,
                  origin_value: origin_value,
                  explicit_value: explicit_value,
                  sources: entries
                )
              end
            else
              adopted[path] =
                if origin_staged
                  origin_map[path]
                elsif explicit_map.key?(path)
                  explicit_map[path]
                elsif origin_map.key?(path)
                  origin_map[path]
                else
                  settings_map[path]
                end
              entries.each { |entry| entry[:adopted] = (entry[:value] == adopted[path]) }
            end
          end

          if conflicts.any?
            return Handoff.new(
              status: :conflict,
              target: target,
              conflicts: conflicts,
              sources: sources,
              adopted: adopted
            )
          end

          input = Paths.unflatten(adopted)
          record = target.new(input)
          Handoff.new(
            status: :ok,
            target: target,
            record: record,
            sources: sources,
            adopted: adopted,
            input: input
          )
        end

        # Scoped patch: only the fragment containing `path` is re-validated.
        def patch_delivery(delivery, path, value)
          path = Paths.normalize(path)
          new_record = patch_struct(delivery.record, path, value, delivery.contract)
          Delivery.new(
            contract: delivery.contract,
            record: new_record,
            receipt: delivery.receipt,
            patches: delivery.patches + [{ path: path, value: value }]
          )
        end

        def archive(delivery)
          {
            format: FORMAT,
            contract: {
              name: delivery.receipt.contract_name,
              version: delivery.receipt.source_version
            },
            layered: delivery.to_h,
            business: delivery.business_h,
            receipt: delivery.receipt.to_h,
            patches: delivery.patches.map { |patch| { path: Paths.dotted(patch[:path]), value: patch[:value] } }
          }
        end

        # Replay an archived approved delivery. The archived layered hash already
        # contains every resolved default as a concrete value, so reconstructing
        # through the contract does not select defaults again.
        def replay(archive, contract: nil)
          contract_name = read_archive_value(archive, :contract, :name)
          source_version =
            read_archive_value(archive, :contract, :version) ||
            (contract.respond_to?(:contract_version) ? contract.contract_version : "unversioned")
          contract ||= contract_for(contract_name, version: source_version)
          raise PathError, "a source contract is required to replay the delivery" unless contract

          layered = read_archive_value(archive, :layered)
          source_version ||= contract.respond_to?(:contract_version) ? contract.contract_version : "unversioned"

          record = contract.new(layered)
          staged = Paths.collect_staged(record, [], source_version)
          logical_name =
            contract_name ||
            (contract.respond_to?(:contract_name) ? contract.contract_name : contract.name)
          receipt = Receipt.new(
            contract_name: logical_name,
            source_version: source_version,
            staged: staged,
            contract: contract
          )
          Delivery.new(contract: contract, record: record, receipt: receipt)
        end

        private

        def target_version(target)
          target.respond_to?(:contract_version) ? target.contract_version : nil
        end

        # Values are equal when they compare directly or when the target's
        # declared leaf type coerces both to the same value (e.g. `'7'`/`7`
        # under a coercible integer).
        def semantic_equal?(origin_value, explicit_value, target, path)
          return true if origin_value == explicit_value

          leaf_type = Paths.leaf_type(target, path)
          return false unless leaf_type
          begin
            leaf_type.call(origin_value) == leaf_type.call(explicit_value)
          rescue StandardError
            false
          end
        end

        def patch_struct(struct, path, value, root_contract)
          head, *rest = path
          head_sym = head.is_a?(String) ? head.to_sym : head

          if Paths.declared_key?(struct.class, head_sym)
            if rest.empty?
              struct.new({ attribute_key(struct, head_sym) => value })
            else
              child = attribute_value(struct, head_sym)
              unless child.is_a?(Dry::Struct)
                raise PathError, "path #{Paths.dotted(path)} does not cross a nested struct at #{head_sym}"
              end
              patched_child = patch_struct(child, rest, value, root_contract)
              struct.new({ attribute_key(struct, head_sym) => patched_child })
            end
          else
            ExtensionLayer.with_updated_fragment(struct, [head_sym, *rest], value)
          end
        end

        def attribute_key(struct, public_name)
          key = Paths.schema_key(struct.class.schema, public_name)
          key ? key.name : public_name
        end

        def attribute_value(struct, public_name)
          key = attribute_key(struct, public_name)
          struct.attributes[key] || struct.attributes[public_name] || struct.attributes[public_name.to_s]
        end

        def read_archive_value(hash, *path)
          path.reduce(hash) do |current, key|
            return nil unless current.is_a?(Hash)
            next current[key] if current.key?(key)
            next current[key.to_s] if current.key?(key.to_s)
            nil
          end
        end
      end
    end
  end
end
