# frozen_string_literal: true

module Dry
  module AutoInject
    DuplicateDependencyError = ::Class.new(::StandardError)
    DependencyNameInvalid = ::Class.new(::StandardError)

    VALID_NAME = /([a-z_][a-zA-Z_0-9]*)$/

    # Prefix for the private instance variables that back an isolated
    # declaration's public aliases. Each declaration gets its own token so two
    # declarations that share an alias name never occupy the same member.
    ISOLATED_IVAR_PREFIX = "@__dry_auto_inject_isolated_"

    # Prefix for the per-declaration keyword that transports resolved isolated
    # values from the generated `new` wrapper to the generated `initialize`.
    ISOLATION_CHANNEL_PREFIX = "__dry_auto_inject_isolation_channel_"

    class DependencyMap
      def initialize(*dependencies, isolated: false)
        @map = {}
        @isolated = isolated
        @scope_token = format("%012x", object_id)

        dependencies = dependencies.dup
        aliases = dependencies.last.is_a?(::Hash) ? dependencies.pop : {}

        dependencies.each do |identifier|
          name = name_for(identifier)
          add_dependency(name, identifier)
        end

        aliases.each do |name, identifier|
          add_dependency(name, identifier)
        end
      end

      def inspect = @map.inspect

      def names
        @names ||= @map.keys
      end

      def to_h = @map.dup
      alias_method :to_hash, :to_h

      # Whether this declaration keeps its dependencies in slots private to the
      # declaring injector instead of the shared public instance members.
      #
      # @api private
      def isolated? = @isolated

      # @api private
      attr_reader :scope_token

      # Private instance variable backing the isolated +name+ dependency.
      #
      # @api private
      def isolated_ivar(name)
        :"#{ISOLATED_IVAR_PREFIX}#{@scope_token}_#{name}"
      end

      # Keyword used to carry this declaration's resolved isolated values
      # through the constructor chain.
      #
      # @api private
      def isolation_channel_key
        :"#{ISOLATION_CHANNEL_PREFIX}#{@scope_token}__"
      end

      # Human-readable identity of the declaration, used by resolution
      # diagnostics to attribute a provider call to its declaring class.
      #
      # @api private
      def declaration_label(owner = nil)
        entries = @map.map { |name, identifier| "#{name}=>#{identifier.inspect}" }.join(", ")
        "#{owner || "anonymous AutoInject declaration"}[#{entries}]"
      end

      private

      def name_for(identifier)
        matched = VALID_NAME.match(identifier.to_s)
        unless matched
          raise DependencyNameInvalid, "name +#{identifier}+ is not a valid Ruby identifier"
        end

        matched[0]
      end

      def add_dependency(name, identifier)
        name = name.to_sym
        raise DuplicateDependencyError, "name +#{name}+ is already used" if @map.key?(name)

        @map[name] = identifier
      end
    end
  end
end
