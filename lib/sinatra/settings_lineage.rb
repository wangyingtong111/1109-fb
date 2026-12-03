# frozen_string_literal: true

module Sinatra
  # SettingsLineage adds versioned, inheritable and freezable settings on top
  # of the regular +set+ DSL without changing how +set+ behaves.
  #
  # Every application class keeps a lineage of immutable *revisions*. A
  # revision captures the settings that were effective at a point in time, so a
  # decision that was already published can always be reviewed against the
  # settings it was produced with, even after the defaults later change.
  #
  # When a subclass is established it receives a private copy of the parent's
  # currently effective settings. From then on it keeps reusing those defaults
  # until it either freezes its own copy or explicitly overrides a setting. A
  # subclass that still inherits adopts newer parent defaults the next time it
  # is established, while a frozen subclass stays isolated from parent updates.
  #
  # Each request runs against a snapshot taken when the request starts, so a
  # lazily evaluated parent setting cannot change the plan half way through a
  # request that is already in flight.
  module SettingsLineage
    # Recursively freeze a value so revisions and snapshots cannot be mutated
    # through nested arrays or hashes.
    def self.deep_freeze(value)
      case value
      when Hash
        value.each { |key, val| deep_freeze(key); deep_freeze(val) }
        value.freeze
      when Array
        value.each { |entry| deep_freeze(entry) }
        value.freeze
      else
        value.freeze rescue value
      end
    end

    # Recursively duplicate mutable containers so frozen captures never alias
    # the live setting objects an application may still mutate.
    def self.deep_copy(value)
      case value
      when Hash
        value.each_with_object(value.dup) { |(key, val), memo| memo[key] = deep_copy(val) }
      when Array
        value.map { |entry| deep_copy(entry) }
      else
        value.dup rescue value
      end
    end

    # An immutable, numbered capture of the settings effective at one point.
    class Revision
      attr_reader :number, :values

      def initialize(number, values)
        @number = number
        @values = SettingsLineage.deep_freeze(SettingsLineage.deep_copy(values))
      end

      def key?(name)
        @values.key?(name.to_sym)
      end

      def [](name)
        @values[name.to_sym]
      end

      def to_h
        @values.dup
      end
    end

    # The settings a single request runs against. Values, including lazily
    # evaluated procs, are materialized once and then never change again.
    class Snapshot
      def initialize(values)
        @values = SettingsLineage.deep_freeze(SettingsLineage.deep_copy(values))
      end

      def key?(name)
        @values.key?(name.to_sym)
      end

      def [](name)
        @values[name.to_sym]
      end

      def to_h
        @values.dup
      end
    end

    # Prepended onto the application's singleton class so the original +set+
    # keeps working unchanged through +super+ while lineage bookkeeping happens
    # around it.
    module ClassMethods
      def set(option, value = (not_set = true), ignore_setter = false, &block)
        init_settings_lineage
        unless @lineage_reapplying
          if block
            remember_setting(option, block)
            value = block
            not_set = false
          elsif not_set
            raise ArgumentError unless option.respond_to?(:each)

            option.each { |key, val| remember_setting(key, val) }
          else
            remember_setting(option, value || block)
          end
        end
        if block
          # Match the original's `value = (not_set = true)` slot: passing the
          # proc as the second argument makes not_set false inside the parent.
          super(option, value, ignore_setter, &block)
        else
          super
        end
      end

      # Resolve settings inherited from the parent the first time they are
      # read, after which a concrete accessor exists on this class and the
      # parent can no longer change the value underneath an established child.
      def method_missing(name, *args)
        if args.empty? && !block_given?
          ensure_lineage_baseline
          return @lineage_baseline[name] if @lineage_baseline.key?(name)
        end
        super
      end

      def respond_to_missing?(name, include_private = false)
        ensure_lineage_baseline
        @lineage_baseline.key?(name) || super
      end
    end

    def self.extended(base)
      base.singleton_class.prepend(ClassMethods)
      base.include(InstanceMethods)
      base.init_settings_lineage
    end

    module InstanceMethods
      # Snapshot bound to the current request. Falls back to a fresh snapshot
      # when the object is exercised outside of the request lifecycle.
      def settings_snapshot
        @settings_snapshot ||= self.class.request_snapshot
      end

      # Read a setting from the request snapshot, keeping the request stable
      # even if the class-level default changes while it is being served.
      def setting(name)
        settings_snapshot[name]
      end
    end

    # ---- class level -----------------------------------------------------

    # Initialize lineage bookkeeping. Idempotent: it only fills in state that
    # is still missing, so repeated calls never reset an existing lineage.
    def init_settings_lineage
      @lineage_baseline     ||= {}
      @lineage_overrides    ||= {}
      @lineage_revisions    ||= []
      @lineage_revision_no  ||= 0
      @lineage_inherits = true unless instance_variable_defined?(:@lineage_inherits)
      @lineage_frozen = false unless instance_variable_defined?(:@lineage_frozen)
      @lineage_reapplying = false unless instance_variable_defined?(:@lineage_reapplying)
      @lineage_baseline_loaded = true unless instance_variable_defined?(:@lineage_baseline_loaded)
      self
    end

    # Give a freshly created subclass an empty lineage. Its baseline is then
    # populated lazily from the parent's current effective settings the first
    # time the subclass is read or established.
    def setup_lineage_for_subclass(subclass)
      subclass.instance_variable_set(:@lineage_baseline, {})
      subclass.instance_variable_set(:@lineage_overrides, {})
      subclass.instance_variable_set(:@lineage_revisions, [])
      subclass.instance_variable_set(:@lineage_revision_no, 0)
      subclass.instance_variable_set(:@lineage_inherits, true)
      subclass.instance_variable_set(:@lineage_frozen, false)
      subclass.instance_variable_set(:@lineage_reapplying, false)
      subclass.instance_variable_set(:@lineage_baseline_loaded, false)
    end

    # Called once, after the subclass's own configuration block has run, so the
    # baseline reflects any settings the parent already exposes while local
    # overrides defined by the subclass win.
    def establish_initial_lineage!
      init_settings_lineage
      sync_lineage_baseline
      reapply_local_overrides!
      @lineage_baseline_loaded = true
      self
    end

    # Materialize the parent's current settings into this class's own baseline
    # the first time they are needed, defining concrete accessors so the
    # subclass stops observing live parent mutations until its next
    # establishment. Later establishments re-sync only while still inheriting.
    def ensure_lineage_baseline
      init_settings_lineage
      return if @lineage_baseline_loaded

      @lineage_baseline_loaded = true
      sync_lineage_baseline
    end

    def sync_lineage_baseline(force: false)
      parent = lineage_parent
      return unless parent

      parent.effective_settings.each do |name, value|
        copied = isolated_copy(value)
        @lineage_baseline[name] = copied
        next if !force && local_override?(name)

        define_materialized_setting(name, copied)
      end
    end

    # Settings explicitly assigned on this class, regardless of inheritance.
    def local_overrides
      init_settings_lineage
      @lineage_overrides.dup
    end

    def local_override?(name)
      init_settings_lineage
      @lineage_overrides.key?(name.to_sym)
    end

    # True once this class adopted a fixed baseline and stops following parent
    # defaults.
    def frozen_lineage?
      init_settings_lineage
      @lineage_frozen
    end

    # True while this class still adopts newer parent defaults on its next
    # establishment. This is the default contract for a fresh subclass.
    def inherits_lineage?
      init_settings_lineage
      @lineage_inherits
    end

    # Opt in to inheriting parent defaults at the next establishment. Existing
    # parent updates are not forced onto an already established class.
    def inherit_lineage!
      init_settings_lineage
      @lineage_inherits = true
      self
    end

    # Capture the currently effective settings as an immutable baseline and
    # stop following parent defaults. Local overrides are retained.
    def freeze_lineage!
      init_settings_lineage
      @lineage_frozen = true
      @lineage_inherits = false
      @lineage_freeze_revision = publish_lineage_revision!
    end

    # The revision captured when the lineage was frozen.
    attr_reader :lineage_freeze_revision

    # Store an immutable revision of the currently effective settings and
    # return it. An optional block receives the revision, allowing a decision
    # to be tagged with the settings it was produced under.
    def publish!
      init_settings_lineage
      revision = publish_lineage_revision!
      yield revision if block_given?
      revision
    end

    def revisions
      init_settings_lineage
      @lineage_revisions.dup
    end

    def revision(number)
      init_settings_lineage
      return number if number.is_a?(Revision)

      @lineage_revisions.find { |candidate| candidate.number == Integer(number) }
    end

    # Re-establish the class against the current parent defaults. An
    # inheriting subclass adopts newer parent values; a frozen subclass keeps
    # its baseline and only reapplies its own overrides, so it never changes
    # merely because the parent did.
    def establish_lineage!
      init_settings_lineage
      ensure_lineage_baseline
      if frozen_lineage?
        # A frozen lineage never moves with the parent; only its own explicit
        # overrides are re-applied on top of its captured baseline.
        reapply_local_overrides!
      else
        # An inheriting lineage adopts the parent's current defaults. Overrides
        # for settings the parent itself defines are superseded, while purely
        # local settings (with no parent default) are retained.
        sync_lineage_baseline(force: true)
        reapply_purely_local_overrides!
      end
      self
    end

    # Remove a local override and restore the value this class actually
    # inherited for the option. Parent defaults and other classes' revisions
    # are never touched.
    def discard_override(name)
      init_settings_lineage
      name = name.to_sym
      return self unless @lineage_overrides.delete(name)

      if @lineage_baseline.key?(name)
        define_materialized_setting(name, @lineage_baseline[name])
      else
        remove_singleton_setting(name)
      end
      self
    end

    # Materialize every reachable setting, evaluating procs against this class
    # so the result is plain data safe to freeze into a revision or snapshot.
    def effective_settings
      init_settings_lineage
      ensure_lineage_baseline
      names = (@lineage_baseline.keys + @lineage_overrides.keys).uniq
      names.each_with_object({}) do |name, memo|
        memo[name] = materialize_setting(name)
      end
    end

    # Build the immutable snapshot the next request will run against.
    def request_snapshot
      Snapshot.new(effective_settings)
    end

    # Read a setting as captured in a previously published revision.
    def setting_at(revision_number, name)
      found = revision(revision_number)
      raise ArgumentError, "unknown revision #{revision_number.inspect}" unless found

      found[name]
    end

    private

    def remember_setting(name, value)
      @lineage_overrides[name.to_sym] = value
    end

    def publish_lineage_revision!
      @lineage_revision_no += 1
      captured = Revision.new(@lineage_revision_no, effective_settings)
      @lineage_revisions << captured
      captured
    end

    def lineage_parent
      superclass if superclass.respond_to?(:effective_settings)
    end

    def reapply_local_overrides!
      @lineage_reapplying = true
      @lineage_overrides.each { |name, value| set(name, value) }
    ensure
      @lineage_reapplying = false
    end

    def reapply_purely_local_overrides!
      parent = lineage_parent
      parent_names = parent ? parent.effective_settings.keys : []
      @lineage_reapplying = true
      @lineage_overrides.each do |name, value|
        set(name, value) unless parent_names.include?(name)
      end
    ensure
      @lineage_reapplying = false
    end

    def define_materialized_setting(name, value)
      silence_redefinition do
        singleton_class.send(:define_method, name) { value }
        unless singleton_class.method_defined?("#{name}?")
          singleton_class.send(:define_method, "#{name}?") { !!value }
        end
      end
    end

    def remove_singleton_setting(name)
      singleton_class.send(:remove_method, name)
      predicate = "#{name}?"
      singleton_class.send(:remove_method, predicate) if singleton_class.method_defined?(predicate)
    rescue NameError
      nil
    end

    def materialize_setting(name)
      value = public_send(name)
      value.is_a?(Proc) ? value.call : value
    end

    # Return a detached copy of a materialized value so a subclass's baseline
    # cannot be mutated through the parent's original object.
    def isolated_copy(value)
      SettingsLineage.deep_copy(value)
    end

    def silence_redefinition
      previous = $VERBOSE
      $VERBOSE = nil
      yield
    ensure
      $VERBOSE = previous
    end
  end
end
