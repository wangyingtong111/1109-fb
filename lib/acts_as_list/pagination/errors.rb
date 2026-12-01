# frozen_string_literal: true

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Base error for every failure raised by the pagination subsystem.
        class Error < StandardError; end

        # Raised when a page request does not declare one of the two supported
        # read modes (continue an existing version or start at the current list).
        class UnknownReadModeError < Error
          def initialize(mode)
            super("unknown read mode #{mode.inspect}, expected :version or :current")
          end
        end

        # Raised when an opaque token cannot be decoded into a pagination cursor.
        class InvalidCursorError < Error
          def initialize
            super("the supplied pagination cursor is malformed")
          end
        end

        # Raised when a cursor is well formed but references a sort version that
        # no longer exists. The caller must re-enter the list through the current
        # read mode instead of reusing the stale anchor.
        class StaleCursorError < Error
          def initialize(version_id)
            super("sort version #{version_id} referenced by the cursor is no longer available")
          end
        end

        # Raised when a cursor created for one list/filter combination is
        # presented to a different one. Old anchors are never borrowed across
        # ranges, so the caller has to open a fresh page for the new range.
        class CursorScopeMismatchError < Error
          def initialize
            super("the cursor belongs to a different list or filter and cannot be reused")
          end
        end
      end
    end
  end
end
