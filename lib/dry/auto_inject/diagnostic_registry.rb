# frozen_string_literal: true

module Dry
  module AutoInject
    # A container decorator that adds per-request resolution diagnostics on top
    # of an existing registry that only provides subscript lookup.
    #
    # Wrapping leaves the original registry untouched. Subscript lookup keeps
    # its plain, stateless semantics so existing {AutoInject} setups work
    # unchanged; opt in with {#resolve} to get a scoped run in which:
    #
    # * an entry that already resolved successfully is reused for the rest of
    #   the run (its provider is invoked at most once per run);
    # * asking for an entry that is still being resolved raises
    #   {CircularDependencyError} carrying the full dependency path;
    # * a failed run leaves nothing behind for the next run to pick up, since
    #   all in-progress state lives on the run itself, not on the registry.
    #
    # @example
    #   registry = Dry::AutoInject::DiagnosticRegistry.new(Dry::Core::Container.new)
    #   registry.register(:db, -> { DB.new })
    #   result = registry.resolve(:create_user)
    #   result.value
    #   result.completed_providers # => [:db, :create_user]
    class DiagnosticRegistry
      # Raised when a dependency asks for an entry whose factory is still being
      # resolved in the same resolution run.
      class CircularDependencyError < ::StandardError
        # @return [Array<Object>] the dependency path, from the root entry down
        #   to the entry that closes the cycle
        attr_reader :path

        # @return [Resolution] snapshot of the run, attached once it terminates
        attr_reader :resolution

        # @api private
        def initialize(path)
          @path = path
          super(build_message(path))
        end

        # @api private
        def attach_resolution(resolution)
          @resolution = resolution.snapshot
        end

        private

        def build_message(path)
          rendered = path.map(&:inspect).join(" -> ")
          "circular dependency detected while resolving #{rendered}"
        end
      end

      # A single, per-request resolution run.
      #
      # Returned from {DiagnosticRegistry#resolve}, it doubles as the
      # diagnostic report: callers can read the resolved value as well as which
      # providers actually completed during the run.
      #
      # Each call to `resolve` gets a fresh instance, so two threads resolving
      # the same key never share in-progress state and can never be reported as
      # a cycle.
      class Resolution
        # @return [Object] the entry the run started from
        attr_reader :root

        # @return [Array<Object>] entries whose provider finished, in order
        attr_reader :completed

        # @return [Hash{Object => Integer}] per-key provider invocation counts
        attr_reader :invocations

        # @return [Exception, nil] the error that terminated the run
        attr_reader :error

        # @api private
        def initialize(root)
          @root = root
          @completed = []
          @invocations = ::Hash.new(0)
          @error = nil
          @value = nil
        end

        # The value produced for the root entry
        #
        # @return [Object]
        def value
          raise error if failure?

          @value
        end

        # @return [Boolean] whether the run reached the root entry
        def success?
          error.nil?
        end

        # @return [Boolean] whether the run was aborted by an error
        def failure?
          !success?
        end

        # @return [Array<Object>] names of providers that completed, in order
        def completed_providers
          completed.dup
        end

        # @param key [Object]
        # @return [Boolean] whether the named provider finished in this run
        def completed?(key)
          completed.include?(key)
        end

        # @param key [Object]
        # @return [Integer] how many times the named provider was invoked
        def invocation_count(key)
          invocations.fetch(key, 0)
        end

        # Frozen-safe copy of the report at its current state
        #
        # @return [Resolution]
        def snapshot
          Resolution.new(root).tap { |copy| copy.copy_from(self) }
        end

        def inspect
          "#<#{self.class} root=#{root.inspect} " \
            "status=#{success? ? :success : :failure} completed=#{completed.inspect}>"
        end

        # @api private
        def copy_from(other)
          @completed = other.completed.dup
          @invocations = other.invocations.dup
          @error = other.error
          @value = other.instance_variable_get(:@value)
        end

        # @api private
        def record_invocation(key)
          invocations[key] += 1
        end

        # @api private
        def record_completion(key, value)
          completed << key unless completed.include?(key)
          @value = value if key == root
        end

        # @api private
        def fail_with(error)
          @error = error
        end

        # Attaches a self-contained diagnostic snapshot to a raised error so
        # callers rescuing it can still inspect what the run completed.
        #
        # @api private
        def attach_to(error)
          report = snapshot
          if error.respond_to?(:attach_resolution)
            error.attach_resolution(report)
          else
            error.singleton_class.send(:attr_reader, :resolution) unless error.respond_to?(:resolution)
            error.instance_variable_set(:@resolution, report)
          end
        end
      end

      # @return [#[]] the wrapped, lookup-only registry
      attr_reader :inner

      # @param inner [#[]] registry responding to subscript lookup
      def initialize(inner)
        @inner = inner
        @providers = {}
      end

      # Registers a provider for the given key.
      #
      # The provider is forwarded to the wrapped registry when it supports
      # `#register` (e.g. `Dry::Core::Container`) or subscript assignment (e.g.
      # a plain `Hash`), so the registry stays usable through plain subscript
      # lookup without diagnostics.
      #
      # @param key [Object]
      # @param provider [#call, nil] callable building the value; omit it and
      #   pass a block instead
      # @return [self]
      def register(key, provider = nil, &block)
        provider ||= block
        raise ::ArgumentError, "a provider callable or block is required" unless provider.respond_to?(:call)

        @providers[key] = provider
        forward_registration(key, provider)
        self
      end

      # Plain subscript lookup, delegated straight to the wrapped registry.
      #
      # This intentionally performs no caching or cycle tracking so registries
      # that never opt into diagnostics keep their original behavior.
      #
      # @param key [Object]
      # @return [Object]
      def [](key)
        inner[key]
      end

      # Starts a fresh, instrumented resolution run for `root`.
      #
      # The returned {Resolution} carries both the resolved value and a report
      # of which providers completed and how often they were invoked.
      #
      # @param root [Object] entry to resolve
      # @return [Resolution]
      def resolve(root)
        resolution = Resolution.new(root)
        session = Session.new(self, resolution)
        session.resolve(root)
        resolution
      end

      # @api private
      def provider_for(key)
        return @providers[key] if @providers.key?(key)

        # Fall back to the wrapped registry when an entry was registered outside
        # of this decorator. Treat its stored value as the provider.
        if !inner.respond_to?(:key?) || inner.key?(key)
          @providers[key] = inner[key]
        end
      end

      private

      def forward_registration(key, provider)
        if inner.respond_to?(:register)
          inner.register(key, provider)
        elsif inner.respond_to?(:[]=)
          inner[key] = provider
        end
      end

      # Holds the per-run state. One instance exists per {#resolve} call, so
      # concurrent runs never see each other's in-progress entries.
      #
      # @api private
      class Session
        # Entries whose provider already finished during this run
        #
        # @return [Hash{Object => Object}]
        attr_reader :ready

        # Entries whose provider is currently running, root first
        #
        # @return [Array<Object>]
        attr_reader :path

        # @return [Resolution]
        attr_reader :resolution

        def initialize(registry, resolution)
          @registry = registry
          @resolution = resolution
          @ready = {}
          @path = []
        end

        # Entry point used by {DiagnosticRegistry#resolve}.
        def resolve(key)
          value_for!(key)
        rescue ::Exception => error
          resolution.fail_with(error)
          resolution.attach_to(error)
          raise
        end

        # Resolves one entry within the run, reusing anything already ready and
        # rejecting any entry still on the active dependency path.
        def value_for!(key)
          return ready[key] if ready.key?(key)

          if path.include?(key)
            raise CircularDependencyError.new(path.dup.push(key))
          end

          provider = @registry.provider_for(key)
          if provider.nil?
            raise ::KeyError, "key not found in registry: #{key.inspect}"
          elsif !provider.respond_to?(:call)
            raise ::ArgumentError,
                  "registered value for #{key.inspect} is not callable; providers must respond to #call"
          end

          resolution.record_invocation(key)
          path.push(key)
          begin
            value = call_provider(provider)
          ensure
            # A provider that raised never reaches `ready`, so a half-built
            # object can never be reused by a later attempt.
            path.pop
          end

          ready[key] = value
          resolution.record_completion(key, value)
          value
        end

        private

        def call_provider(provider)
          # Factories with parameters receive the active run as a resolver so
          # they can request dependencies; zero-arity providers are called
          # plainly.
          accepts_arguments = provider.parameters.any? { |type, _| %i[req opt rest keyrest].include?(type) }
          if accepts_arguments
            provider.call(Resolver.new(self))
          else
            provider.call
          end
        end
      end

      # Thin handle handed to provider callables so factories can request their
      # dependencies from the active run.
      #
      # @api private
      class Resolver
        def initialize(session)
          @session = session
        end

        # @param key [Object]
        # @return [Object]
        def [](key)
          @session.value_for!(key)
        end
        alias_method :resolve, :[]

        def key?(key)
          @session.ready.key?(key) || @session.path.include?(key)
        end
      end
    end
  end
end
