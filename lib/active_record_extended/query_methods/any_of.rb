# frozen_string_literal: true

module ActiveRecordExtended
  module QueryMethods
    module AnyOf
      def any_of(*queries)
        queries = hash_map_queries(queries)
        build_query(queries) do |arel_query|
          @scope.where(arel_query)
        end
      end

      def none_of(*queries)
        queries = hash_map_queries(queries)
        build_query(queries) do |arel_query|
          @scope.where.not(arel_query)
        end
      end

      private

      def hash_map_queries(queries)
        if queries.size == 1 && queries.first.is_a?(Hash)
          queries.first.each_pair.map { |attr, predicate| { attr => predicate } }
        else
          queries
        end
      end

      def build_query(queries)
        query_map = construct_query_mappings(queries)
        query     = yield(query_map[:arel_query])
        query = query.distinct if query_map[:distinct]
        query
          .joins(query_map[:joins].to_a)
          .includes(query_map[:includes].to_a)
          .references(query_map[:references].to_a)
      end

      def construct_query_mappings(queries)
        empty_map = {
          joins: Set.new, references: Set.new, includes: Set.new,
          arel_query: nil, binds: [], distinct: false
        }
        empty_map.tap do |query_map|
          query_map[:arel_query] = queries.map do |raw_query|
            query = generate_where_clause(raw_query)
            collect_eager_load_values(query_map, query)
            build_branch_predicate(query)
          end.reduce(:or)
        end
      end

      def collect_eager_load_values(query_map, query)
        if !association_branch?(query) && query.joins_values.any?
          query_map[:joins] << translate_reference(query.joins_values)
        end
        query_map[:includes]   << translate_reference(query.includes_values)   if query.includes_values.any?
        query_map[:references] << translate_reference(query.references_values) if query.references_values.any?
        query_map[:distinct] = true if collection_association_eager_loaded?(query)
      end

      # Branches that rely on an association join are evaluated independently inside a
      # correlated `primary_key IN (...)` subquery. This keeps each branch's existence
      # semantics isolated (a missing association on one branch no longer drops records
      # matched by another) while the `IN` predicate guarantees a parent row is returned
      # at most once, regardless of how many associated rows match.
      def build_branch_predicate(query)
        if association_branch?(query)
          build_association_predicate(query)
        else
          query.arel.constraints.reduce(:and)
        end
      end

      def association_branch?(query)
        query.joins_values.any? || query.left_outer_joins_values.any? || query.references_values.any?
      end

      def build_association_predicate(query)
        subquery = association_subquery(query)
        @scope.arel_table[@scope.primary_key].in(subquery.arel)
      end

      def association_subquery(query)
        relation = query.except(:includes, :eager_load, :preload, :references)
        relation = relation.joins(referenced_associations(query)) if query.references_values.any?
        relation
          .except(:order, :lock)
          .select(query.model.arel_table[query.model.primary_key])
      end

      def referenced_associations(query)
        query.references_values.map(&:to_sym).uniq.filter_map do |reference|
          reference if query.model.reflect_on_association(reference)
        end
      end

      def collection_association_eager_loaded?(query)
        associations = referenced_associations(query) | query.eager_load_values.map(&:to_sym)
        associations.any? do |association|
          reflection = query.model.reflect_on_association(association)
          reflection&.collection?
        end
      end

      def translate_reference(reference)
        reference.filter_map { |ref| ref.try(:to_sql) || ref }
      end

      def generate_where_clause(query)
        case query
        when String, Hash
          @scope.unscoped.where(query)
        when Array
          @scope.unscoped.where(*query)
        else
          query
        end
      end
    end
  end
end

ActiveRecord::QueryMethods::WhereChain.prepend(ActiveRecordExtended::QueryMethods::AnyOf)
