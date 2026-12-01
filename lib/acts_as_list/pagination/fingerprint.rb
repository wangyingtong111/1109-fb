# frozen_string_literal: true

require "digest"

module ActiveRecord
  module Acts
    module List
      module Pagination
        # Deterministic fingerprints for "which queue" and "which filtered view
        # of that queue" a page belongs to.
        #
        # Fingerprints let a cursor prove it was minted for the same list and
        # the same range without embedding the (possibly sensitive) filter
        # values themselves in the opaque token.
        module Fingerprint
          module_function

          # Stable identity for a queue. The model table keeps distinct queues
          # apart even when two models happen to share scope values, and the
          # serialized scope keeps individual queues within a table apart.
          def list_key(model_class, scope)
            "list:#{model_class.table_name}:#{stable_digest(canonical(scope))}"
          end

          # Stable identity for the filtered view. Two requests share a filter
          # only when both the WHERE clause and the bound values are identical.
          def filter_digest(filter)
            stable_digest(canonical_sql(filter))
          end

          def stable_digest(string)
            Digest::SHA256.hexdigest(string)
          end

          # Recursively sort hash keys so {a: 1, b: 2} and {b: 2, a: 1}
          # produce the same fingerprint.
          def canonical(value)
            case value
            when Hash
              value.keys.map(&:to_s).sort.map do |key|
                member = value.key?(key) ? value[key] : value[key.to_sym]
                [key, canonical(member)]
              end.inspect
            when Array
              value.map { |element| canonical(element) }.inspect
            else
              value.inspect
            end
          end

          def canonical_sql(filter)
            # The rendered WHERE clause plus its bound values uniquely identify
            # a filtered view. to_sql inlines the values for every supported
            # adapter, giving a stable, order-sensitive signature without
            # touching WhereClause's private predicate objects.
            filter.to_sql
          end
        end
      end
    end
  end
end
