# frozen_string_literal: true

require_relative "versioned_reader"

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Mixed into models that call +acts_as_list+ to expose the two
        # pagination entry points as class methods.
        #
        # Both entry points accept the same +scope+ and +filter+ arguments, so
        # a queue's existing list-filtering habit is shared between continuing
        # an old ordering and jumping to the current one.
        module ListPaginator
          # Continue (or open) an immutable ordering.
          def paginate_list_version(scope: {}, filter: nil, cursor_token: nil, per_page: 25)
            reader(scope, filter).read_page(
              mode: :version,
              cursor_token: cursor_token,
              per_page: per_page
            )
          end

          # Read from the queue's present ordering, switching versions when the
          # live ordering has advanced beyond the cursor.
          def paginate_list_current(scope: {}, filter: nil, cursor_token: nil, per_page: 25)
            reader(scope, filter).read_page(
              mode: :current,
              cursor_token: cursor_token,
              per_page: per_page
            )
          end

          # Publish a fresh immutable ordering, normally called inside the same
          # transaction as a reordering operation.
          def publish_list_version!(scope: {}, filter: nil)
            reader(scope, filter).publish_version!
          end

          private

          def reader(scope, filter)
            VersionedReader.new(self, scope: scope, filter: filter)
          end
        end
      end
    end
  end
end
