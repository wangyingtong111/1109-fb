module Noticed
  module Deliverable
    # A configuration hash that can inherit from another configuration while
    # allowing a class to override, clear, or fall back to individual entries.
    #
    # Values are resolved lazily so a parent added after a subclass was defined
    # is still visible to that subclass until the subclass overrides the entry.
    class Config < ActiveSupport::OrderedOptions
      attr_reader :parent, :owner

      def initialize(options = nil, parent: nil, owner: nil)
        @parent = parent
        @owner = owner
        super()
        merge!(options) if options
      end

      def [](key)
        key = normalize_key(key)
        value = effective_value([key])
        wrap_value([key], value)
      end

      def []=(key, value)
        write_path([normalize_key(key)], value)
      end

      def key?(key)
        effective_path?([normalize_key(key)])
      end
      alias_method :has_key?, :key?
      alias_method :include?, :key?
      alias_method :member?, :key?

      def fetch(key, *defaults, &block)
        key = normalize_key(key)
        return self[key] if key?(key)
        return defaults.first unless defaults.empty?
        return block.call(key) if block

        raise KeyError.new("key not found: #{key.inspect}")
      end

      def dig(key, *identifiers)
        value = self[key]
        identifiers.reduce(value) { |memo, identifier| memo.nil? ? nil : memo[identifier] }
      end

      def delete(key)
        key = normalize_key(key)
        previous = self[key]
        if local_path?([key])
          remove_path([key])
        else
          write_path([key], nil)
        end
        previous
      end

      # Removes a local override without clearing the inherited value.
      def remove_override(*path)
        remove_path(path.map { |key| normalize_key(key) })
        self
      end

      # Explicitly clears an entry for this class and its descendants. Unlike
      # remove_override, this keeps a tombstone so future parent changes do not
      # reintroduce the value.
      def clear_option(*path)
        write_path(path.map { |key| normalize_key(key) }, nil)
        self
      end

      def merge!(other)
        return self if other.nil?

        raw_each(other) do |key, value|
          key = normalize_key(key)
          if value.is_a?(Hash)
            existing = local_path?([key]) ? local_value([key]) : nil
            base = existing.is_a?(Hash) ? existing : {}
            write_path([key], self.class.merge_local(base, value))
          else
            write_path([key], value)
          end
        end
        self
      end
      alias_method :update, :merge!

      def merge(other)
        to_h.merge(other)
      end

      def each(&block)
        to_h.each(&block)
        self
      end

      def keys
        to_h.keys
      end

      def values
        to_h.values
      end

      def size
        to_h.size
      end

      def empty?
        to_h.empty?
      end

      def to_h
        local = raw_to_h
        parent ? self.class.merge_layer(parent.to_h, local) : self.class.merge_layer({}, local)
      end
      alias_method :to_hash, :to_h

      def to_json(*args)
        to_h.to_json(*args)
      end

      def as_json(*args)
        to_h.as_json(*args)
      end

      def slice(*keys)
        to_h.slice(*keys)
      end

      def except(*keys)
        to_h.except(*keys)
      end

      def compact
        to_h.compact
      end

      def values_at(*keys)
        to_h.values_at(*keys)
      end

      def local
        raw_to_h
      end

      def inherited
        parent&.to_h || {}
      end

      # True when this layer has a local entry for the key or path.
      def overridden?(*path)
        local_path?(path.map { |key| normalize_key(key) })
      end

      # True when this layer explicitly cleared an entry inherited from its parent.
      def cleared?(*path)
        normalized = path.map { |key| normalize_key(key) }
        if local_path?(normalized)
          local_value(normalized).nil?
        elsif parent
          parent.cleared?(*normalized)
        else
          false
        end
      end

      def overridden_keys
        raw_keys.select { |key| overridden?(key) && parent&.send(:effective_path?, [normalize_key(key)]) }
      end

      def overridden_paths
        local_paths.select { |path| parent && parent.send(:effective_path?, path) }
      end

      def cleared_paths
        inherited = parent ? parent.cleared_paths : []
        local = local_paths.select { |path| local_path?(path) && local_value(path).nil? }
        (inherited + local).select { |path| cleared?(*path) }.uniq
      end

      def cleared_keys
        cleared_paths.map(&:first).uniq
      end

      def local_keys
        raw_keys
      end

      def inherited_keys
        keys - local_keys
      end

      def source(*path)
        source_class(*path) || source_type(*path)
      end

      def source_type(*path)
        normalized = path.map { |key| normalize_key(key) }
        if local_path?(normalized)
          cleared?(*normalized) ? :cleared : :local
        elsif parent
          inherited_type = parent.source_type(*normalized)
          case inherited_type
          when :local
            :inherited
          when :cleared
            :cleared
          else
            inherited_type
          end
        else
          :default
        end
      end

      def source_class(*path)
        normalized = path.map { |key| normalize_key(key) }
        if local_path?(normalized)
          owner
        elsif parent
          parent.source_class(*normalized)
        end
      end

      def sources
        result = keys.to_h { |key| [key, source_class(key) || source_type(key)] }
        cleared_keys.each do |key|
          result[key] ||= source_class(key) || :cleared
        end
        result
      end
      alias_method :provenance, :sources
      alias_method :origins, :sources

      def overrides
        local
      end

      # Returns a JSON-safe snapshot of the effective configuration. Values
      # that cannot be represented without losing their Ruby meaning (procs,
      # symbols used as method dependencies, and objects) are marked dynamic so
      # the delivery job can fall back to the class configuration for those.
      def snapshot
        values = {}
        dynamic = []

        to_h.each do |key, value|
          if self.class.snapshot_safe?(value)
            values[key.to_s] = value
          else
            dynamic << key.to_s
          end
        end

        {"values" => values, "dynamic" => dynamic, "sources" => sources.transform_keys(&:to_s).transform_values(&:to_s)}
      end

      def inspect
        "#<#{self.class.name} #{to_h.inspect}>"
      end

      def pretty_print(printer)
        printer.pp_hash(to_h)
      end

      def ==(other)
        other.is_a?(Hash) && to_h == other.to_h
      end

      def self.snapshot_safe?(value)
        case value
        when String, Numeric, true, false, nil
          true
        when Array
          value.all? { |entry| snapshot_safe?(entry) }
        when Hash
          value.all? { |key, entry| (key.is_a?(String) || key.is_a?(Symbol)) && snapshot_safe?(entry) }
        else
          false
        end
      end

      def self.merge_layer(base, local)
        result = deep_copy_hash(base || {})

        raw_each(local || {}) do |key, value|
          if value.nil?
            result.delete(key)
          elsif value.is_a?(Hash)
            existing = result[key]
            existing = {} unless existing.is_a?(Hash)
            result[key] = merge_layer(existing, value)
          else
            result[key] = deep_copy(value)
          end
        end

        result
      end

      # Merges declaration hashes while preserving explicit nil entries as
      # tombstones. The tombstones are applied when the layer is resolved
      # against its parent.
      def self.merge_local(base, local)
        result = deep_copy_hash(base || {})

        raw_each(local || {}) do |key, value|
          if value.is_a?(Hash)
            existing = result[key]
            existing = {} unless existing.is_a?(Hash)
            result[key] = merge_local(existing, value)
          else
            result[key] = value
          end
        end

        result
      end

      def self.deep_copy_hash(hash)
        hash.each_with_object({}) do |(key, value), result|
          result[key] = deep_copy(value)
        end
      end

      def self.deep_copy_array(array)
        array.map { |entry| deep_copy(entry) }
      end

      def self.deep_copy(value)
        case value
        when Hash
          deep_copy_hash(value)
        when Array
          deep_copy_array(value)
        else
          value
        end
      end

      def self.raw_each(hash, &block)
        if hash.is_a?(Config)
          hash.local.each(&block)
        else
          hash.each(&block)
        end
      end

      private

      def normalize_key(key)
        key.respond_to?(:to_sym) ? key.to_sym : key
      end

      def raw_each(hash, &block)
        self.class.raw_each(hash, &block)
      end

      def raw_keys
        result = []
        Hash.instance_method(:each).bind_call(self) do |key, _value|
          result << key
        end
        result
      end

      def raw_delete(hash, key)
        if raw_key?(hash, key)
          Hash.instance_method(:delete).bind_call(hash, key)
        end
      end

      def raw_key?(hash, key)
        return false unless hash.is_a?(Hash)

        candidate_keys(key).any? { |candidate| Hash.instance_method(:key?).bind_call(hash, candidate) }
      end

      def raw_get(hash, key)
        candidate_keys(key).each do |candidate|
          if Hash.instance_method(:key?).bind_call(hash, candidate)
            return Hash.instance_method(:[]).bind_call(hash, candidate)
          end
        end
        nil
      end

      def raw_set(hash, key, value)
        candidate_keys(key).each do |candidate|
          if Hash.instance_method(:key?).bind_call(hash, candidate)
            Hash.instance_method(:[]=).bind_call(hash, candidate, value)
            return value
          end
        end

        Hash.instance_method(:[]=).bind_call(hash, normalize_key(key), value)
      end

      def candidate_keys(key)
        normalized = normalize_key(key)
        candidates = [normalized]
        candidates << key.to_s if key.respond_to?(:to_s) && !key.is_a?(String)
        candidates << key if key.is_a?(String)
        candidates.uniq
      end

      def local_value(path)
        node = self
        path.each do |key|
          node = if node.is_a?(Array)
            key.is_a?(Integer) ? node[key] : nil
          elsif node.is_a?(Hash)
            raw_get(node, key)
          end
        end
        node
      end

      def local_path?(path)
        node = self

        path.each_with_index do |key, index|
          value = if node.is_a?(Array)
            return false unless key.is_a?(Integer) && key >= 0 && key < node.length
            node[key]
          elsif node.is_a?(Hash)
            return false unless raw_key?(node, key)
            raw_get(node, key)
          else
            return false
          end

          if index < path.length - 1
            return false unless value.is_a?(Hash) || value.is_a?(Array)
            node = value
          end
        end

        true
      end

      def effective_value(path)
        return nil if path.empty?

        key, *rest = path
        has_local = local_path?([key])
        own = has_local ? local_value([key]) : nil
        parent_value = parent&.send(:effective_value, [key])

        value = if has_local
          own.is_a?(Hash) && parent_value.is_a?(Hash) ? self.class.merge_layer(parent_value, own) : own
        else
          parent_value
        end

        return value if rest.empty? || !(value.is_a?(Hash) || value.is_a?(Array))

        dig_value(value, rest)
      end

      def effective_path?(path)
        return false if path.empty?

        key, *rest = path
        if local_path?([key])
          return false if local_value([key]).nil?
          return true if rest.empty?

          value = effective_value([key])
          return false unless value.is_a?(Hash)

          dig_path?(value, rest)
        else
          parent ? parent.send(:effective_path?, path) : false
        end
      end

      def dig_value(container, keys)
        keys.reduce(container) do |node, key|
          if node.is_a?(Array)
            return nil unless key.is_a?(Integer) && key >= 0 && key < node.length
            node[key]
          elsif node.is_a?(Hash)
            raw_get(node, key)
          else
            return nil
          end
        end
      end

      def dig_path?(container, keys)
        keys.each do |key|
          if container.is_a?(Array)
            return false unless key.is_a?(Integer) && key >= 0 && key < container.length
            container = container[key]
          elsif container.is_a?(Hash)
            return false unless raw_key?(container, key)
            container = raw_get(container, key)
          else
            return false
          end
        end
        !container.nil?
      end

      def write_path(path, value)
        node = self
        path[0...-1].each_with_index do |key, index|
          if node.is_a?(Array)
            unless key.is_a?(Integer)
              raise ArgumentError, "Array configuration paths require integer indexes"
            end
            child = node[key]
            unless child.is_a?(Hash) || child.is_a?(Array)
              child = path[index + 1].is_a?(Integer) ? [] : {}
              node[key] = child
            end
            node = child
          else
            child = local_path?([key]) ? local_value([key]) : nil
            unless child.is_a?(Hash) || child.is_a?(Array)
              child = path[index + 1].is_a?(Integer) ? [] : {}
              raw_set(node, key, child)
            end
            node = child
          end
        end

        if node.is_a?(Array) && path.last.is_a?(Integer)
          node[path.last] = value
        else
          raw_set(node, path.last, value)
        end
      end

      def remove_path(path)
        return if path.empty?

        node = self
        path[0...-1].each do |key|
          node = if node.is_a?(Array)
            return unless key.is_a?(Integer) && key >= 0 && key < node.length
            node[key]
          elsif node.is_a?(Hash) && raw_key?(node, key)
            raw_get(node, key)
          else
            return
          end
        end

        if node.is_a?(Array) && path.last.is_a?(Integer)
          node.delete_at(path.last)
        elsif node.is_a?(Hash)
          raw_delete(node, path.last)
        end
      end

      def raw_to_h
        result = {}
        Hash.instance_method(:each).bind_call(self) do |key, value|
          result[key] = self.class.deep_copy(value)
        end
        result
      end

      def local_paths(path = [], hash = self)
        paths = []

        Hash.instance_method(:each).bind_call(hash) do |key, value|
          if value.is_a?(Hash)
            paths.concat(nested_paths(path + [key], value))
          else
            paths << (path + [key])
          end
        end

        paths
      end

      def wrap_value(path, value)
        if value.is_a?(Hash)
          NestedConfig.new(self, path)
        elsif value.is_a?(Array)
          ArrayConfig.new(self, path)
        else
          value
        end
      end

      def nested_paths(path, hash)
        paths = []
        Hash.instance_method(:each).bind_call(hash) do |key, value|
          if value.is_a?(Hash)
            paths.concat(nested_paths(path + [key], value))
          else
            paths << (path + [key])
          end
        end
        paths
      end

      class NestedConfig
        attr_reader :root, :path

        def initialize(root, path)
          @root = root
          @path = path
        end

        def [](key)
          key = normalize_key(key)
          full_path = path + [key]
          value = root.send(:effective_value, full_path)
          root.send(:wrap_value, full_path, value)
        end

        def []=(key, value)
          root.send(:write_path, path + [normalize_key(key)], value)
        end

        def key?(key)
          root.send(:effective_path?, path + [normalize_key(key)])
        end
        alias_method :has_key?, :key?
        alias_method :include?, :key?
        alias_method :member?, :key?

        def fetch(key, *defaults, &block)
          key = normalize_key(key)
          return self[key] if key?(key)
          return defaults.first unless defaults.empty?
          return block.call(key) if block

          raise KeyError.new("key not found: #{key.inspect}")
        end

        def dig(key, *identifiers)
          value = self[key]
          identifiers.reduce(value) { |memo, identifier| memo.nil? ? nil : memo[identifier] }
        end

        def delete(key)
          key = normalize_key(key)
          previous = self[key]
          full_path = path + [key]
          if root.send(:local_path?, full_path)
            root.send(:remove_path, full_path)
          else
            root.send(:write_path, full_path, nil)
          end
          previous
        end

        def remove_override(key)
          root.send(:remove_path, path + [normalize_key(key)])
          self
        end

        def clear_option(key)
          root.send(:write_path, path + [normalize_key(key)], nil)
          self
        end

        def merge(other)
          to_h.merge(other)
        end

        def each(&block)
          to_h.each(&block)
          self
        end

        def keys
          to_h.keys
        end

        def values
          to_h.values
        end

        def size
          to_h.size
        end

        def empty?
          to_h.empty?
        end

        def to_h
          value = root.send(:effective_value, path)
          value.is_a?(Hash) ? value : {}
        end
        alias_method :to_hash, :to_h

        def to_json(*args)
          to_h.to_json(*args)
        end

        def as_json(*args)
          to_h.as_json(*args)
        end

        def overridden?(*keys)
          root.overridden?(*(path + keys.map { |key| normalize_key(key) }))
        end

        def cleared?(*keys)
          root.cleared?(*(path + keys.map { |key| normalize_key(key) }))
        end

        def source(*keys)
          root.source(*(path + keys.map { |key| normalize_key(key) }))
        end

        def source_type(*keys)
          root.source_type(*(path + keys.map { |key| normalize_key(key) }))
        end

        def source_class(*keys)
          root.source_class(*(path + keys.map { |key| normalize_key(key) }))
        end

        def inspect
          "#<#{self.class.name} #{to_h.inspect}>"
        end

        def pretty_print(printer)
          printer.pp_hash(to_h)
        end

        def ==(other)
          other.is_a?(Hash) && to_h == other.to_h
        end

        def method_missing(method, *args, &block)
          if method.end_with?("=")
            self[method.name.chomp("=")] = args.first
          elsif method.end_with?("!")
            name_string = method.name.chomp("!")
            self[name_string].presence || raise(KeyError.new(":#{name_string} is blank"))
          elsif to_h.respond_to?(method)
            to_h.send(method, *args, &block)
          else
            self[method.name]
          end
        end

        def respond_to_missing?(name, include_private)
          true
        end

        private

        def normalize_key(key)
          key.respond_to?(:to_sym) ? key.to_sym : key
        end
      end

      class ArrayConfig
        attr_reader :root, :path

        def initialize(root, path)
          @root = root
          @path = path
        end

        def [](index, length = nil)
          if length
            to_a[index, length]
          else
            root.send(:wrap_value, path + [index], to_a[index])
          end
        end

        def []=(index, value)
          update { |array| array[index] = value }
        end

        def <<(value)
          update { |array| array << value }
          self
        end

        def push(*values)
          update { |array| array.push(*values) }
          self
        end
        alias_method :append, :push

        def concat(values)
          update { |array| array.concat(values) }
          self
        end

        def delete(value)
          update { |array| array.delete(value) }
        end

        def delete_at(index)
          update { |array| array.delete_at(index) }
        end

        def pop
          update { |array| array.pop }
        end

        def shift
          update { |array| array.shift }
        end

        def unshift(*values)
          update { |array| array.unshift(*values) }
          self
        end
        alias_method :prepend, :unshift

        def clear
          update { |array| array.clear }
          self
        end

        def each(&block)
          to_a.each(&block)
          self
        end

        def map(&block)
          to_a.map(&block)
        end
        alias_method :collect, :map

        def select(&block)
          to_a.select(&block)
        end
        alias_method :filter, :select

        def reject(&block)
          to_a.reject(&block)
        end

        def include?(value)
          to_a.include?(value)
        end

        def first
          to_a.first
        end

        def last
          to_a.last
        end

        def size
          to_a.size
        end
        alias_method :length, :size

        def empty?
          to_a.empty?
        end

        def to_a
          value = root.send(:effective_value, path)
          value.is_a?(Array) ? Config.deep_copy_array(value) : []
        end
        alias_method :to_ary, :to_a

        def to_h
          to_a
        end

        def overridden?
          root.overridden?(*path)
        end

        def cleared?
          root.cleared?(*path)
        end

        def source
          root.source(*path)
        end

        def source_type
          root.source_type(*path)
        end

        def source_class
          root.source_class(*path)
        end

        def ==(other)
          to_a == other
        end

        def inspect
          "#<#{self.class.name} #{to_a.inspect}>"
        end

        def method_missing(method, *args, &block)
          if to_a.respond_to?(method)
            to_a.send(method, *args, &block)
          else
            super
          end
        end

        def respond_to_missing?(name, include_private)
          to_a.respond_to?(name, include_private) || super
        end

        private

        def update
          array = to_a
          result = yield array
          root.send(:write_path, path, array)
          result
        end
      end
    end
  end
end
