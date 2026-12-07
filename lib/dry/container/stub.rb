# frozen_string_literal: true

module Dry
  class Container
    module Stub
      # Overrides resolve to look into stubbed keys first
      #
      # @api public
      def resolve(key)
        key = key.to_s
        stubs = _stubs_for(key)

        if stubs.empty?
          _stubs.fetch(key) { super }
        else
          stubs.last.first
        end
      end

      # Add a stub to the container
      def stub(key, value, &block)
        unless key?(key)
          raise ArgumentError, "cannot stub #{key.to_s.inspect} - no such key in container"
        end

        if block
          key = key.to_s
          frame = [value]
          stack = (_local_stubs[key] ||= [])
          stack.push(frame)

          begin
            yield
          ensure
            stack.delete_if { |entry| entry.equal?(frame) }
            _delete_local_stubs(key, stack) if stack.empty?
          end
        else
          _stubs[key.to_s] = value
        end

        self
      end

      # Remove stubbed keys from the container
      def unstub(*keys)
        keys = (_stubs.keys | _local_stub_keys) if keys.empty?

        keys.each do |key|
          key = key.to_s
          _stubs.delete(key)
          _delete_local_stubs(key)
        end
      end

      # Stubs have already been enabled turning this into a noop
      def enable_stubs!
        # DO NOTHING
      end

      private

      # Persistently stubbed keys
      def _stubs
        @_stubs ||= {}
      end

      # Temporarily stubbed keys for the current fiber
      def _local_stubs
        stash = ::Thread.current[:_dry_container_stubs] ||= {}.compare_by_identity
        stash[self] ||= {}
      end

      # Existing temporary stubs for the current fiber, if any
      def _existing_local_stubs
        stash = ::Thread.current[:_dry_container_stubs]
        stash && stash[self]
      end

      # Stack of temporary stubs for the given key
      def _stubs_for(key)
        (_existing_local_stubs || EMPTY_LOCAL_STUBS_HASH).fetch(key, EMPTY_LOCAL_STUBS)
      end

      # Keys temporarily stubbed in the current fiber
      def _local_stub_keys
        local_stubs = _existing_local_stubs
        local_stubs ? local_stubs.keys : EMPTY_LOCAL_STUBS
      end

      # Remove temporary stubs for the given key, optionally only when it
      # matches the stack that was pushed by the current block
      def _delete_local_stubs(key, stack = nil)
        stash = ::Thread.current[:_dry_container_stubs]
        return unless stash

        local_stubs = stash[self]
        return unless local_stubs
        return if stack && !local_stubs[key].equal?(stack)

        local_stubs.delete(key)
        return unless local_stubs.empty?

        stash.delete(self)
        ::Thread.current[:_dry_container_stubs] = nil if stash.empty?
      end

      EMPTY_LOCAL_STUBS = [].freeze
      EMPTY_LOCAL_STUBS_HASH = {}.freeze
    end

    module Mixin
      # Enable stubbing functionality into the current container
      def enable_stubs!
        extend ::Dry::Container::Stub
      end
    end
  end
end
