# frozen_string_literal: true

module ActiveRecordExtended
  module QueryMethods
    module Either
      XOR_FIELD_SQL          = "(CASE WHEN %<t1>s.%<c1>s IS NULL THEN %<t2>s.%<c2>s ELSE %<t1>s.%<c1>s END) "
      XOR_PRIMARY_EXISTS_SQL = "(CASE WHEN %<t1>s.%<e1>s IS NULL THEN %<t2>s.%<c2>s ELSE %<t1>s.%<c1>s END) "
      XOR_FIELD_KEYS         = [:t1, :c1, :t2, :c2].freeze

      # Default policy: a NULL column on the primary association falls back to
      # the fallback association's column (the historical XOR behavior).
      NULL_STRATEGY_FALLBACK = :fallback

      # Preserve the primary association's column value (including NULL); the
      # fallback column is only used when the primary association row is missing.
      NULL_STRATEGY_KEEP     = :keep

      NULL_STRATEGIES = {
        "fallback"      => NULL_STRATEGY_FALLBACK,
        "coalesce"      => NULL_STRATEGY_FALLBACK,
        "use_fallback"  => NULL_STRATEGY_FALLBACK,
        "backup"        => NULL_STRATEGY_FALLBACK,
        "use_backup"    => NULL_STRATEGY_FALLBACK,
        "xor"           => NULL_STRATEGY_FALLBACK,
        "default"       => NULL_STRATEGY_FALLBACK,
        "keep"          => NULL_STRATEGY_KEEP,
        "keep_null"     => NULL_STRATEGY_KEEP,
        "keep_primary"  => NULL_STRATEGY_KEEP,
        "preserve"      => NULL_STRATEGY_KEEP,
        "preserve_null" => NULL_STRATEGY_KEEP,
        "null"          => NULL_STRATEGY_KEEP,
        "as_null"       => NULL_STRATEGY_KEEP,
        "retain"        => NULL_STRATEGY_KEEP,
        "primary"       => NULL_STRATEGY_KEEP,
        "strict"        => NULL_STRATEGY_KEEP
      }.freeze

      def either_join(initial_association, fallback_association)
        associations        = [initial_association, fallback_association]
        association_options = xor_field_options_for_associations(associations)
        condition__query    = xor_field_sql(association_options) + "= #{table_name}.#{primary_key}"
        left_outer_joins(associations).where(Arel.sql(condition__query))
      end
      alias either_joins either_join

      def either_order(direction, **associations_and_columns)
        null_strategy = extract_null_strategy!(associations_and_columns)
        joined        = left_outer_joins(*associations_and_columns.keys)
        case_query    = either_order_case_sql(joined, associations_and_columns, null_strategy)

        joined.order(Arel.sql(case_query + sort_order_sql(direction)))
      end
      alias either_orders either_order

      private

      # Any option that does not name an association is treated as a null
      # handling strategy directive (e.g. `null_strategy: :keep`).
      def extract_null_strategy!(options)
        option_keys = options.keys.reject { |key| reflect_on_association(key) }
        return NULL_STRATEGY_FALLBACK if option_keys.empty?

        option_key = option_keys.first
        normalize_null_strategy(option_key, options.delete(option_key))
      end

      def normalize_null_strategy(key, value)
        return NULL_STRATEGY_FALLBACK if value.nil? || value == false
        return NULL_STRATEGIES.fetch(key.to_s.downcase, NULL_STRATEGY_KEEP) if value == true

        NULL_STRATEGIES.fetch(value.to_s.downcase) do
          raise ArgumentError, "Unknown either_order null_strategy: #{value.inspect} (expected :fallback or :keep)"
        end
      end

      def either_order_case_sql(relation, associations_and_columns, null_strategy)
        primary, fallback = resolve_either_order_paths(relation, associations_and_columns)
        fallback        ||= primary
        options           = { t1: primary[:table], c1: primary[:column], t2: fallback[:table], c2: fallback[:column] }

        if null_strategy == NULL_STRATEGY_KEEP
          XOR_PRIMARY_EXISTS_SQL % options.merge(e1: primary[:existence_column])
        else
          XOR_FIELD_SQL % options
        end
      end

      # Association identity is the reflection path, never the physical table
      # name, so two associations sharing one table keep distinct references.
      def resolve_either_order_paths(relation, associations_and_columns)
        aliases = either_join_aliases(relation)

        associations_and_columns.map do |association, column|
          reflection = reflect_on_association(association)
          {
            table: (aliases[association.to_sym] || reflection.table_name).to_s,
            column: column.to_s,
            existence_column: association_existence_column(reflection)
          }
        end
      end

      def association_existence_column(reflection)
        key = reflection.association_primary_key if reflection.respond_to?(:association_primary_key)
        key = key.first if key.is_a?(Array)
        key.presence || "id"
      end

      # Replays Active Record's own join construction to read the final table
      # reference (table name or alias) each association compiles to on the
      # current relation, including joins already present on the chain.
      def either_join_aliases(relation)
        buckets, join_type = relation.send(:build_join_buckets)
        alias_tracker      = relation.alias_tracker(buckets[:leading_join] + buckets[:join_node])
        join_dependency    = relation.construct_join_dependency(buckets[:named_join], join_type)

        join_dependency.join_constraints(buckets[:stashed_join], alias_tracker, relation.references_values)

        [join_dependency, *buckets[:stashed_join]].each_with_object({}) do |dependency, aliases|
          next unless dependency.is_a?(ActiveRecord::Associations::JoinDependency)

          collect_either_join_aliases(dependency, aliases)
        end
      rescue StandardError
        {}
      end

      def collect_either_join_aliases(join_dependency, aliases)
        join_dependency.each do |join_part|
          next unless join_part.is_a?(ActiveRecord::Associations::JoinDependency::JoinAssociation)

          table = join_part.table
          aliases[join_part.reflection.name.to_sym] ||= table.name.to_s if table
        end
      end

      def xor_field_sql(options)
        XOR_FIELD_SQL % xor_field_options(options).to_h
      end

      def sort_order_sql(dir)
        ["asc", "desc"].include?(dir.to_s) ? dir.to_s : "asc"
      end

      def xor_field_options(options)
        str_args = options.flatten.take(XOR_FIELD_KEYS.size).map(&:to_s)
        XOR_FIELD_KEYS.zip(str_args).to_h
      end

      def xor_field_options_for_associations(associations)
        associations.each_with_object({}) do |association_name, options|
          reflection = reflect_on_association(association_name)
          reflection = reflection.through_reflection if reflection.through_reflection?
          options[reflection.table_name] = reflection.foreign_key
        end
      end
    end
  end
end

ActiveRecord::Relation.prepend(ActiveRecordExtended::QueryMethods::Either)
