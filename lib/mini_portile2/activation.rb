class MiniPortile
  # Tracks the environment entries contributed by a single `MiniPortile#activate`
  # call. A normal `activate` without a block remains long-lived; a block-scoped
  # activation, or an explicit call to `deactivate`, releases only the entries
  # that activation actually inserted.
  class Activation
    Contribution = Struct.new(:variable, :value, :identity, :kind, :inserted) do
      def path?
        kind == :path
      end

      def flag?
        kind == :flag
      end
    end

    # Identifies one owner of an environment entry for provenance queries.
    Source = Struct.new(:activation_id, :label, :recipe_name, :recipe_version) do
      def to_h
        {
          "activation_id" => activation_id,
          "source" => label.to_s,
          "label" => label.to_s,
          "recipe" => recipe_name,
          "version" => recipe_version,
        }
      end

      def [](key)
        case key.to_s
        when "recipe_name" then recipe_name
        when "recipe_version" then recipe_version
        else to_h[key.to_s]
        end
      end

      def recipe
        recipe_name
      end

      def version
        recipe_version
      end

      def to_s
        label.to_s
      end
    end

    class Entry
      attr_reader :variable, :identity, :owners
      attr_accessor :inserted

      def initialize(variable, identity)
        @variable = variable
        @identity = identity
        @owners = {}
        @inserted = false
      end
    end

    # Process-wide ownership registry keyed by [variable, path identity].
    class Registry
      def initialize
        @entries = {}
        @mutex = Mutex.new
      end

      def add_owner(variable, identity, source, inserted)
        synchronize do
          entry = @entries[[variable, identity]] ||= Entry.new(variable, identity)
          entry.inserted = true if inserted
          entry.owners[source.activation_id] = source
          entry
        end
      end

      # Removes one owner and returns the entry only when it has become unused.
      def remove_owner(variable, identity, activation_id)
        synchronize do
          key = [variable, identity]
          entry = @entries[key]
          return nil unless entry

          entry.owners.delete(activation_id)
          if entry.owners.empty?
            @entries.delete(key)
            entry
          else
            nil
          end
        end
      end

      def sources(variable, path)
        synchronize do
          entry = @entries[[variable, Activation.normalize_identity(path)]]
          entry ? entry.owners.values : []
        end
      end

      def describe(variable)
        synchronize do
          Activation.split_segments(ENV[variable]).map do |segment|
            identity = Activation.normalize_identity(segment)
            entry = @entries[[variable, identity]]
            {
              "variable" => variable,
              "segment" => segment,
              "path" => segment,
              "identity" => identity,
              "managed" => !entry.nil?,
              "sources" => entry ? entry.owners.values.map(&:to_h) : [],
            }
          end
        end
      end

      def release(activation)
        path_removals = Hash.new { |hash, key| hash[key] = [] }
        flag_removals = Hash.new { |hash, key| hash[key] = [] }

        activation.contributions.each do |contribution|
          entry = remove_owner(contribution.variable, contribution.identity, activation.id)
          next unless entry && entry.inserted

          if contribution.path?
            path_removals[contribution.variable] << contribution
          else
            flag_removals[contribution.variable] << contribution
          end
        end

        path_removals.each do |variable, contributions|
          remove_path_segments(variable, contributions)
        end
        flag_removals.each do |variable, contributions|
          remove_flag_tokens(variable, contributions)
        end
      end

      def reset!
        synchronize { @entries.clear }
      end

      private

      def synchronize(&block)
        @mutex.synchronize(&block)
      end

      def remove_path_segments(variable, contributions)
        current = ENV[variable]
        return if current.nil?

        segments = Activation.split_segments(current)
        contributions.each do |contribution|
          index = segments.index { |segment| segment == contribution.value }
          index ||= segments.index do |segment|
            Activation.normalize_identity(segment) == contribution.identity
          end
          segments.delete_at(index) if index
        end

        write_variable(variable, segments.join(File::PATH_SEPARATOR))
      end

      def remove_flag_tokens(variable, contributions)
        current = ENV[variable]
        return if current.nil?

        flags = current.to_s.split(/\s+/)
        contributions.each do |contribution|
          index = flags.index(contribution.value)
          index ||= flags.index do |flag|
            flag.start_with?("-L") &&
              Activation.normalize_identity(flag[2..-1]) == contribution.identity
          end
          flags.delete_at(index) if index
        end

        write_variable(variable, flags.join(" "))
      end

      def write_variable(variable, value)
        if value.nil? || value.empty?
          ENV.delete(variable)
        else
          ENV[variable] = value
        end
      end
    end

    class << self
      def registry
        @registry ||= Registry.new
      end

      def reset_registry!
        @registry = Registry.new
      end

      def release(activation)
        if activation.respond_to?(:deactivate)
          activation.deactivate
        else
          registry.release(activation)
        end
      end

      # Absolute expansion lets an activation be released after Dir.chdir.
      # On Windows, slash spellings and case are folded because the platform
      # treats those paths as the same file.
      def normalize_identity(path)
        expanded = File.expand_path(path.to_s)
        if File::ALT_SEPARATOR
          expanded = expanded.tr("\\/", "/").downcase
        end
        expanded
      end

      alias_method :normalize_path, :normalize_identity

      def split_segments(value)
        value.to_s.split(File::PATH_SEPARATOR)
      end

      def sources(variable, path)
        registry.sources(variable, path)
      end

      alias_method :sources_for, :sources
      alias_method :path_sources, :sources

      def describe(variable)
        registry.describe(variable)
      end

      alias_method :describe_environment, :describe
    end

    attr_reader :id, :recipe, :label, :contributions

    def initialize(recipe, label = nil)
      @recipe = recipe
      @id = object_id
      @label = label || default_label(recipe)
      @contributions = []
      @released = false
    end

    def source
      Source.new(@id, @label, recipe&.name, recipe&.version)
    end

    def add_path(variable, path)
      identity = Activation.normalize_identity(path)
      token = MiniPortile.native_path(path)
      segments = Activation.split_segments(ENV[variable])
      present = segments.any? do |segment|
        Activation.normalize_identity(segment) == identity
      end

      inserted = false
      unless present
        ENV[variable] = [token, *segments].join(File::PATH_SEPARATOR)
        inserted = true
      end

      registry.add_owner(variable, identity, source, inserted)
      @contributions << Contribution.new(variable, token, identity, :path, inserted)
      self
    end

    def add_library_flag(variable, lib_path, prefix: "-L")
      identity = Activation.normalize_identity(lib_path)
      token = "#{prefix}#{MiniPortile.native_path(lib_path)}"
      old_value = ENV.fetch(variable, "")
      flags = old_value.to_s.split(/\s+/)
      present = flags.any? do |flag|
        flag.start_with?(prefix) &&
          Activation.normalize_identity(flag[prefix.length..-1]) == identity
      end

      inserted = false
      unless present
        ENV[variable] = [token, old_value].reject { |value| value.nil? || value.empty? }.join(" ").strip
        inserted = true
      end

      registry.add_owner(variable, identity, source, inserted)
      @contributions << Contribution.new(variable, token, identity, :flag, inserted)
      self
    end

    def deactivate
      return self if @released

      @released = true
      registry.release(self)
      self
    end

    alias_method :release, :deactivate
    alias_method :deactivate!, :deactivate
    alias_method :release!, :deactivate
    alias_method :close, :deactivate

    def released?
      @released
    end

    def active?
      !@released
    end

    def sources(variable, path)
      registry.sources(variable, path)
    end
    alias_method :sources_for, :sources
    alias_method :path_sources, :sources

    private

    def registry
      Activation.registry
    end

    def default_label(recipe)
      return "mini_portile activation" unless recipe

      [recipe.name, recipe.version].compact.reject(&:empty?).join(" ")
    end
  end
end
