module Dentaku
  module AST
    class FunctionRegistry < Hash
      def get(name)
        get_version(name, @rule_version)
      end

      # resolve a name against an explicit rule version. The newest binding
      # not newer than the requested version wins, so a calculator pinned to
      # an old rule never sees a function published after that rule.
      def get_version(name, version = nil)
        name = function_name(name)
        candidates = versions(name)
        candidates.concat(default.versions(name)) unless equal?(default)
        if candidates.empty?
          # class-registered functions (e.g. Ruby Math methods) are not
          # version-tracked but remain available at every rule boundary
          return has_key?(name) ? self[name] : default_hash_entry(name)
        end

        version = normalize_version(version)
        eligible = version.nil? ? candidates : candidates.select { |v, _| v <= version }

        if eligible.empty?
          # only newer versioned bindings exist; an older pinned rule still
          # sees an unversioned class-registered binding
          return has_key?(name) && !versions(name).any? ? self[name] : default_hash_entry(name)
        end

        eligible.max_by(&:first).last
      end

      def register(name, type, implementation, callback = nil, volatile: false)
        register_version(name, type, implementation, callback, volatile: volatile, version: nil)
      end

      # register a binding that becomes current at `version`. Older bindings
      # for the same name are retained so saved formulas can still be replayed
      # against their original rule version.
      def register_version(name, type, implementation, callback = nil, volatile: false, version: nil)
        key = function_name(name)
        version = next_version(key) if version.nil?
        version = normalize_version(version)

        function = build_function(name, type, implementation, callback, volatile)
        define_class(name, function)
        function.rule_version = version

        @versions ||= {}
        @versions[key] ||= {}
        @versions[key][version] = function

        self[key] = function
        function
      end

      # ordered [version, function] pairs registered directly on this registry
      def versions(name)
        key = function_name(name)
        own = (@versions && @versions[key]) || {}
        own.map { |version, function| [version, function] }.sort_by(&:first)
      end

      # every rule version that carries a binding for the name, including
      # bindings inherited from the global registry
      def versions_for(name)
        key = function_name(name)
        list = versions(key).map(&:first)
        list.concat(default.versions_for(key)) unless equal?(default)
        list.uniq.sort
      end

      def current_version(name)
        key = function_name(name)
        own = (@versions && @versions[key]) || {}
        return own.keys.max unless own.empty?

        default.current_version(key) unless equal?(default)
      end

      def rule_version
        @rule_version
      end

      # pin lookups without a per-parse version to a rule boundary. `nil`
      # restores the default of always resolving to the newest binding.
      def rule_version=(version)
        @rule_version = normalize_version(version)
      end

      # remove a single versioned binding while leaving every other version
      # and the rest of the registry untouched
      def unregister_version(name, version)
        key = function_name(name)
        version = normalize_version(version)
        return unless @versions && @versions[key]

        removed = @versions[key].delete(version)
        @versions.delete(key) if @versions[key].empty?

        if has_key?(key) && (self[key].nil? || self[key].rule_version == version)
          newest = @versions[key] && @versions[key].max_by(&:first)
          newest ? self[key] = newest.last : delete(key)
        end
        removed
      end

      def normalize_version(version)
        version.nil? ? nil : Integer(version)
      end

      def default_hash_entry(name)
        return nil if equal?(default)

        default.has_key?(name) && default.versions(name).empty? ? default[name] : nil
      end

      def register_class(name, function_class)
        self[function_name(name)] = function_class
      end

      def default
        self.class.default
      end

      def self.default
        Dentaku::AST::Function.registry
      end

      private

      def function_name(name)
        name.to_s.downcase
      end

      def next_version(name)
        taken = versions_for(name)
        taken.empty? ? 1 : taken.last + 1
      end

      def build_function(name, type, implementation, callback, volatile)
        function = Class.new(Function) do
          def self.name=(name)
            @name = name.to_s
          end

          def self.name
            @name
          end

          # only the first registration of a given name claims the constant
          # under Dentaku::AST::Function, so later ones stay anonymous and
          # would otherwise render as "#<Class:0x...>" in error messages
          def self.display_name=(display_name)
            @display_name = display_name
          end

          def self.to_s
            @display_name || super
          end

          def self.inspect
            to_s
          end

          def self.implementation=(impl)
            @implementation = impl
          end

          def self.implementation
            @implementation
          end

          def self.type=(type)
            @type = type
          end

          def self.type
            @type
          end

          def self.callback=(callback)
            @callback = callback
          end

          def self.callback
            @callback
          end

          def self.volatile=(volatile)
            @volatile = volatile
          end

          def self.volatile?
            @volatile
          end

          def self.rule_version=(version)
            @rule_version = version
          end

          def self.rule_version
            @rule_version
          end

          def self.arity
            @implementation.arity < 0 ? nil : @implementation.arity
          end

          def self.min_param_count
            @implementation.parameters.select { |type, _name| type == :req }.count
          end

          def self.max_param_count
            @implementation.parameters.select { |type, _name| type == :rest }.any? ? Float::INFINITY : @implementation.parameters.count
          end

          def value(context = {})
            args = @args.map { |a| a.value(context) }
            self.class.implementation.call(*args)
          end
        end

        function.name = name
        function.display_name = "#{Function}::#{normalize_name(name)}"
        function.type = type
        function.implementation = implementation
        function.callback = callback
        function.volatile = volatile
        function
      end

      def normalize_name(function_name)
        function_name.to_s.capitalize.gsub(/\W/, '_')
      end

      def define_class(function_name, function)
        class_name = normalize_name(function_name)
        return if Dentaku::AST::Function.const_defined?(class_name)

        Dentaku::AST::Function.const_set(class_name, function)
      end
    end
  end
end
