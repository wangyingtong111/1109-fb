# frozen_string_literal: true

module Psych
  ###
  # Scoped, copy-on-write overrides for configuration data that was loaded
  # from YAML.
  #
  # YAML aliases make several entries point at the same Ruby objects.  A
  # normal nested assignment through one of those entries therefore changes
  # every other entry that shares the object.  Override applies the change to
  # one selected root entry and only detaches the objects that would
  # otherwise leak the change into another entry.  Objects that are still
  # referenced from more than one place inside the selected entry stay
  # shared, so aliases inside that branch survive the next dump/load cycle.
  module Override
    # Sentinel used to distinguish "no value was supplied" from an explicit
    # override such as +nil+ or an empty Array.
    UNDEFINED = Object.new
    def UNDEFINED.inspect; "Psych::Override::UNDEFINED"; end
    def UNDEFINED.to_s; inspect; end
    UNDEFINED.freeze

    # Describes the result of one scoped override.
    class Report < Hash
      attr_reader :root, :entry, :path, :value
      attr_reader :changed_entries, :unchanged_entries, :modified_entries
      alias :data :root

      def initialize root, entry, path, value, changed_entries, unchanged_entries, modified_entries
        super()
        @root = root
        @entry = entry
        @path = path
        @value = value
        @changed_entries = changed_entries
        @unchanged_entries = unchanged_entries
        @modified_entries = modified_entries
        root.each { |key, child| store key, child }
      end

      # True when at least one root entry now refers to a different object.
      def changed?
        !@changed_entries.empty?
      end

      # True when the selected entry itself now refers to a different object.
      def entry_changed?
        @changed_entries.include? @entry
      end

      alias :changed :changed_entries
      alias :changed_keys :changed_entries
      alias :unchanged :unchanged_entries
      alias :unchanged_keys :unchanged_entries
      alias :modified :modified_entries
      alias :modified_keys :modified_entries

      def entry_modified?
        @modified_entries.include? @entry
      end

      def [](key)
        @root[key]
      end

      def []=(key, child)
        @root[key] = child
        store key, child
      end

      def dig(*keys)
        @root.dig(*keys)
      end

      def fetch(*args, &block)
        @root.fetch(*args, &block)
      end

      def key?(key)
        @root.key? key
      end
      alias :has_key? :key?
      alias :include? :key?
      alias :member? :key?

      def each(&block)
        return @root.each unless block
        @root.each(&block)
      end

      def keys
        @root.keys
      end

      def values
        @root.values
      end

      def size
        @root.size
      end
      alias :length :size

      def to_h
        @root.to_h
      end
      alias :to_hash :to_h

      def ==(other)
        @root == other
      end

      def to_yaml options = {}
        Psych.safe_dump(@root, {aliases: true}.merge(options))
      end
      alias :dump :to_yaml

      def inspect
        "#<#{self.class} entry=#{@entry.inspect} path=#{@path.inspect} " \
          "changed=#{@changed_entries.inspect}>"
      end
    end

    class << self
      # Apply +value+ at +path+ inside root[+entry+], or yield a copy of the
      # selected entry for an in-place block update.
      #
      # +path+ is an Array of mapping keys and sequence indexes.  A single
      # key is treated as a one-element path when a value is supplied.  An
      # empty path replaces the whole entry when a value is supplied.  With no
      # value, a bare non-Array argument is shorthand for the replacement
      # value, and a bare empty Array replaces the entry with an empty Array.
      #
      # Supplying no value and no block leaves the entry unchanged. Supplying
      # an empty Array, +nil+, or +false+ is a real override.
      def apply! root, entry, path = nil, value = UNDEFINED, **keywords, &block
        unless root.is_a?(Hash)
          raise TypeError, "configuration root must be a Hash"
        end

        unless root.key?(entry)
          raise KeyError, "configuration entry not found: #{entry.inspect}"
        end

        if keywords.key?(:path)
          if path
            raise ArgumentError, "path supplied both positionally and by keyword"
          end
          path = keywords.delete(:path)
        end

        if keywords.key?(:value)
          unless value.equal?(UNDEFINED)
            raise ArgumentError, "value supplied both positionally and by keyword"
          end
          value = keywords.delete(:value)
        end

        unless keywords.empty?
          raise ArgumentError, "unknown keyword#{keywords.length == 1 ? '' : 's'}: " \
            "#{keywords.keys.map(&:inspect).join(', ')}"
        end

        if !block && value.equal?(UNDEFINED) && !path.nil?
          if path == []
            # A bare empty Array is the value shorthand: replace the entry with [].
            value = []
          elsif !path.is_a?(Array)
            # A bare scalar/Hash is likewise a value, not a single-key path.
            value = path
            path = nil
          end
        end

        path = [] if path.nil?
        path = [path] unless path.is_a?(Array)

        if block
          unless value.equal?(UNDEFINED)
            raise ArgumentError, "supply either a value or a block, not both"
          end
        elsif !value.equal?(UNDEFINED)
          value = deep_copy(value, {})
        end

        before = root.keys.map { |key| [key, root[key].__id__] }

        if !block && value.equal?(UNDEFINED)
          unchanged = root.keys
          return Report.new(root, entry, path, value, [], unchanged, [])
        end

        branch = root[entry]
        external_ids = external_object_ids root, entry

        if block
          path_objects = path_objects branch, path, true
          branch = remap_path branch, path_objects, external_ids, true
          target = read_path branch, path
          block.call target
        elsif path.empty?
          branch = value
        else
          path_objects = path_objects branch, path, false
          branch = remap_path branch, path_objects, external_ids, false
          branch = replace_path branch, path, value
        end

        root[entry] = branch unless branch.equal?(root[entry])

        changed = []
        unchanged = []
        before.each do |key, object_id|
          if root[key].__id__ == object_id
            unchanged << key
          else
            changed << key
          end
        end

        Report.new(root, entry, path, value, changed, unchanged, [entry])
      end

      alias :apply :apply!

      private

      def external_object_ids root, entry
        ids = {}
        root.each do |key, value|
          next if key == entry
          collect_ids value, ids
        end
        ids
      end

      def collect_ids value, ids
        return unless shareable_object? value

        id = value.__id__
        return if ids[id]
        ids[id] = true

        each_child(value) { |child| collect_ids child, ids }
      end

      def collect_objects value, objects
        return unless shareable_object? value

        id = value.__id__
        return if objects.key?(id)
        objects[id] = value

        each_child(value) { |child| collect_objects child, objects }
      end

      def reaches_any? value, targets, seen
        return false unless shareable_object? value

        id = value.__id__
        return true if targets.key?(id)
        return false if seen.key?(id)
        seen[id] = true

        each_child(value) do |child|
          return true if reaches_any?(child, targets, seen)
        end
        false
      end

      def path_objects branch, path, include_target
        objects = [branch]
        current = branch
        count = include_target ? path.length : path.length - 1

        count.times do |index|
          current = child_at(current, path[index])
          objects << current
        end

        objects
      end

      def remap_path branch, path_objects, external_ids, clone_all_external
        clone_ids = {}
        if clone_all_external
          objects = {}
          collect_objects branch, objects
          objects.each_key do |id|
            clone_ids[id] = true if external_ids.key?(id)
          end
        else
          path_objects.each do |object|
            next unless shareable_object? object
            id = object.__id__
            clone_ids[id] = true if external_ids.key?(id)
          end

          unless clone_ids.empty?
            objects = {}
            collect_objects branch, objects
            objects.each do |id, object|
              next unless external_ids.key?(id)
              next if clone_ids.key?(id)
              clone_ids[id] = true if reaches_any?(object, clone_ids, {})
            end
          end
        end

        remap branch, clone_ids, external_ids, {}, {}
      end

      def remap value, clone_ids, external_ids, memo, visiting
        return value unless shareable_object? value

        id = value.__id__
        return memo[id] if memo.key?(id)

        if clone_ids.key?(id)
          copy = shallow_copy(value, memo, id)
          update_children value, copy, clone_ids, external_ids, memo, visiting
          copy
        elsif external_ids.key?(id)
          value
        else
          return value if visiting.key?(id)
          visiting[id] = true
          update_children value, value, clone_ids, external_ids, memo, visiting
          visiting.delete(id)
          value
        end
      end

      def shallow_copy value, memo, id
        copy =
          case value
          when String
            value.dup
          when Hash
            copied = value.dup
            copied.clear
            copied
          when Array
            copied = value.dup
            copied.clear
            copied
          when Struct
            value.dup
          else
            begin
              value.dup
            rescue TypeError
              raise TypeError, "cannot copy #{value.class} for scoped override"
            end
          end

        memo[id] = copy
        copy
      end

      def update_children source, target, clone_ids, external_ids, memo, visiting
        case source
        when Hash
          source.each do |key, child|
            target[key] = remap(child, clone_ids, external_ids, memo, visiting)
          end
        when Array
          source.each_with_index do |child, index|
            target[index] = remap(child, clone_ids, external_ids, memo, visiting)
          end
        when Struct
          source.each_pair do |name, child|
            target[name] = remap(child, clone_ids, external_ids, memo, visiting)
          end
        when String
          # Strings have no nested configuration, but may carry ivars.
        end

        source.instance_variables.each do |ivar|
          target.instance_variable_set(
            ivar,
            remap(source.instance_variable_get(ivar), clone_ids, external_ids, memo, visiting)
          )
        end
      end

      def each_child value, &block
        case value
        when Hash
          value.each do |key, child|
            block.call key
            block.call child
          end
        when Array
          value.each { |child| block.call child }
        when Struct
          value.each_pair { |_name, child| block.call child }
        when String
          # Strings are mutable, but have no relevant nested configuration.
        else
          value.instance_variables.each do |ivar|
            block.call value.instance_variable_get(ivar)
          end
        end
      end

      def shareable_object? value
        case value
        when NilClass, TrueClass, FalseClass, Integer, Float, Symbol,
             Rational, Complex, Encoding, Class, Module, Proc,
             Method, UnboundMethod
          false
        else
          true
        end
      end

      def deep_copy value, memo
        return value unless shareable_object? value

        id = value.__id__
        return memo[id] if memo.key?(id)

        copy =
          case value
          when String
            value.dup
          when Hash
            copied = value.dup
            copied.clear
            memo[id] = copied
            value.each do |key, child|
              copied[deep_copy(key, memo)] = deep_copy(child, memo)
            end
            copied
          when Array
            copied = value.dup
            copied.clear
            memo[id] = copied
            value.each { |child| copied << deep_copy(child, memo) }
            copied
          when Struct
            copied = value.dup
            memo[id] = copied
            value.each_pair do |name, child|
              copied[name] = deep_copy(child, memo)
            end
            copied
          else
            begin
              copied = value.dup
            rescue TypeError
              return value
            end
            if copied.equal?(value)
              memo[id] = value
              return value
            end
            memo[id] = copied
            copy_instance_variables value, copied, memo
            copied
          end

        memo[id] = copy unless memo.key?(id)
        if copy.is_a?(String) || copy.is_a?(Hash) || copy.is_a?(Array) || copy.is_a?(Struct)
          copy_instance_variables value, copy, memo
        end
        copy
      end

      def copy_instance_variables source, target, memo
        source.instance_variables.each do |ivar|
          target.instance_variable_set ivar, deep_copy(source.instance_variable_get(ivar), memo)
        end
      end

      def read_path object, path
        path.reduce(object) do |current, key|
          child_at current, key
        end
      end

      def child_at object, key
        case object
        when Hash
          unless object.key?(key)
            raise KeyError, "path key not found: #{key.inspect}"
          end
          object[key]
        when Array
          index = array_index(object, key)
          object[index]
        else
          raise TypeError, "cannot descend into #{object.class} with #{key.inspect}"
        end
      end

      def replace_path object, path, value
        return value if path.empty?

        key = path.first
        rest = path[1..-1]

        case object
        when Hash
          if rest.empty?
            object[key] = value
          else
            unless object.key?(key)
              raise KeyError, "path key not found: #{key.inspect}"
            end
            object[key] = replace_path(object[key], rest, value)
          end
        when Array
          index = array_index(object, key)
          if rest.empty?
            object[index] = value
          else
            object[index] = replace_path(object[index], rest, value)
          end
        else
          raise TypeError, "cannot descend into #{object.class} with #{key.inspect}"
        end

        object
      end

      def array_index array, key
        index =
          if key.is_a?(Integer)
            key
          else
            begin
              Integer(key)
            rescue ArgumentError, TypeError
              raise TypeError, "sequence index must be an Integer: #{key.inspect}"
            end
          end

        unless -array.length <= index && index < array.length
          raise IndexError, "sequence index out of range: #{key.inspect}"
        end
        index
      end
    end
  end
end
