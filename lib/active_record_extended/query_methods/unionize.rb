# frozen_string_literal: true

module ActiveRecordExtended
  module QueryMethods
    module Unionize
      UNION_RELATION_METHODS  = [:order_union, :reorder_union, :union_as].freeze
      UNIONIZE_METHODS        = [:union, :union_all, :union_except, :union_intersect].freeze
      UNION_GROUP_METHODS     = [:union_group, :union_groups, :group_union].freeze
      DEFAULT_STORAGE_VALUE   = proc { [] }

      class UnionGroup
        attr_reader :operand_count

        def initialize(node, operand_count)
          @node           = node
          @operand_count  = operand_count
        end

        def to_arel
          Arel::Nodes::Grouping.new(@node)
        end
      end

      class UnionChain
        include ActiveRecordExtended::Utilities::Support
        include ActiveRecordExtended::Utilities::OrderBy

        def initialize(scope)
          @scope = scope
        end

        def as(from_clause_name)
          @scope.unionized_name = from_clause_name.to_s
          @scope
        end
        alias union_as as

        def order(*ordering_args)
          process_ordering_arguments!(ordering_args)
          @scope.union_ordering_values += ordering_args
          @scope
        end
        alias order_union order

        def reorder(*ordering_args)
          @scope.union_ordering_values.clear
          order(*ordering_args)
        end
        alias reorder_union reorder

        def union(*args)
          append_union_order!(:union, args)
          @scope
        end

        def all(*args)
          append_union_order!(:union_all, args)
          @scope
        end
        alias union_all all

        def except(*args)
          append_union_order!(:except, args)
          @scope
        end
        alias union_except except

        def intersect(*args)
          append_union_order!(:intersect, args)
          @scope
        end
        alias union_intersect intersect

        def union_group(*args)
          if args.empty?
            @scope.union_grouped = true
          else
            append_union_group!(args)
          end
          @scope
        end
        alias group union_group
        alias group_union union_group
        alias union_groups union_group

        protected

        def append_union_order!(union_type, args)
          args.each { |arg| pipe_cte_with!(arg) }
          flatten_scopes       = flatten_to_sql(args)
          flatten_scopes.each do |scope_value|
            @scope.union_operations += [union_type] if @scope.union_values?
            @scope.union_values     += [scope_value]
          end
        end

        def append_union_group!(args)
          args.each { |arg| pipe_cte_with!(arg) }

          if args.size == 1 && union_relation?(args.first)
            append_grouped_union_relation!(args.first)
            return
          end

          group_relation = @scope.spawn.reset_unionize_storage!
          group_relation.union!(*args, chain_method: :union)

          union_group = UnionGroup.new(
            group_relation.to_union_node,
            group_relation.union_operand_count
          )

          append_union_group_operand!(union_group)
        end

        def append_grouped_union_relation!(relation)
          union_group = UnionGroup.new(
            relation.to_union_node(false),
            relation.union_operand_count
          )

          append_union_group_operand!(union_group)
        end

        def append_union_group_operand!(union_group)
          @scope.union_operations += [:union] if @scope.union_values?
          @scope.union_values     += [union_group]
        end

        def union_relation?(value)
          value.is_a?(ActiveRecord::Relation) && value.union_values?
        end
      end

      def unionize_storage
        @values.fetch(:unionize, {})
      end

      def unionize_storage!
        @values[:unionize] ||= {
          union_values:          [],
          union_operations:      [],
          union_ordering_values: [],
          unionized_name:        nil,
          union_grouped:         false
        }
      end

      {
        union_values:          DEFAULT_STORAGE_VALUE,
        union_operations:      DEFAULT_STORAGE_VALUE,
        union_ordering_values: DEFAULT_STORAGE_VALUE,
        unionized_name:        proc { arel_table.name },
        union_grouped:         proc { false }
      }.each_pair do |method_name, default|
        define_method(method_name) do
          if send(:"#{method_name}?")
            unionize_storage[method_name]
          else
            instance_eval(&default)
          end
        end

        define_method(:"#{method_name}?") do
          unionize_storage.key?(method_name) && !unionize_storage[method_name].presence.nil?
        end

        define_method(:"#{method_name}=") do |value|
          unionize_storage![method_name] = value
        end
      end

      def union(opts = :chain, *args)
        return UnionChain.new(spawn) if :chain == opts

        opts.nil? ? self : spawn.union!(opts, *args, chain_method: __callee__)
      end

      def union_group(opts = :chain, *args)
        if :chain == opts
          return UnionChain.new(spawn) unless args.empty? && union_values?

          return spawn.tap { |relation| relation.union_grouped = true }
        end

        opts.nil? ? self : spawn.union_group!(opts, *args)
      end
      alias union_groups union_group
      alias group_union union_group

      (UNIONIZE_METHODS + UNION_RELATION_METHODS).each do |union_method|
        next if union_method == :union

        alias_method union_method, :union
      end

      def union!(opts = :chain, *args, chain_method: :union)
        union_chain    = UnionChain.new(self)
        chain_method ||= :union
        return union_chain if :chain == opts

        union_chain.public_send(chain_method, *([opts] + args))
      end

      def union_group!(opts = :chain, *args)
        union_chain = UnionChain.new(self)
        return union_chain if :chain == opts

        union_chain.union_group(*([opts] + args))
      end

      def reset_unionize_storage!
        @values[:unionize] = {
          union_values:          [],
          union_operations:      [],
          union_ordering_values: [],
          unionized_name:        nil,
          union_grouped:         false
        }
        self
      end

      def union_operand_count
        union_values.sum do |union_value|
          union_value.respond_to?(:operand_count) ? union_value.operand_count : 1
        end
      end

      # Will construct *Just* the union SQL statement that was been built thus far
      def to_union_sql
        to_union_node(false)&.to_sql
      end

      def to_union_node(raise_error = true)
        return unless union_values?

        apply_union_ordering(build_union_nodes!(raise_error))
      end

      def to_nice_union_sql(color = true)
        return to_union_sql unless defined?(::Niceql)

        ::Niceql::Prettifier.prettify_sql(to_union_sql, color)
      end

      protected

      def build_unions(arel)
        return unless union_values?

        union_nodes      = apply_union_ordering(build_union_nodes!)
        table_name       = Arel.sql(unionized_name)
        table_alias      = arel.create_table_alias(arel.grouping(union_nodes), table_name)
        arel.from(table_alias)
      end

      # Builds a set of nested nodes that union each other's results
      #
      # Note: Order of chained unions *DOES* matter
      #
      # Example:
      #
      #   User.union(User.select(:id).where(id: 8))
      #       .union(User.select(:id).where(id: 50))
      #       .union.except(User.select(:id).where(id: 8))
      #
      #   #=> [<#User id: 50]]
      #
      #   ```sql
      #   SELECT users.*
      #   FROM(
      #       (
      #         (SELECT users.id FROM users WHERE id = 8)
      #         UNION
      #         (SELECT users.id FROM users WHERE id = 50)
      #       )
      #       EXCEPT
      #       (SELECT users.id FROM users WHERE id = 8)
      #    ) users;
      #   ```

      def build_union_nodes!(raise_error = true)
        unionize_error_or_warn!(raise_error)
        union_node = union_values.each_with_index.reduce(nil) do |node, (relation_node, index)|
          next resolve_relation_node(relation_node) if node.nil? # rubocop:disable Lint/UnmodifiedReduceAccumulator

          operation = union_operations.fetch(index - 1, :union)
          left      = node
          right     = resolve_relation_node(relation_node)

          case operation
          when :union_all
            Arel::Nodes::UnionAll.new(left, right)
          when :except
            Arel::Nodes::Except.new(left, right)
          when :intersect
            Arel::Nodes::Intersect.new(left, right)
          else
            Arel::Nodes::Union.new(left, right)
          end
        end

        union_grouped? ? Arel::Nodes::Grouping.new(union_node) : union_node
      end

      # Apply's the allowed ORDER BY to the end of the final union statement
      #
      # Note: This will only apply at the very end of the union statements. Not nested ones.
      #       (I guess you could double nest a union and apply it, but that would be dumb)
      #
      # Example:
      #   User.union(User.select(:id).where(id: 8))
      #       .union(User.select(:id).where(id: 50))
      #       .union.order(id: :desc)
      #  #=> [<#User id: 50>, <#User id: 8>]
      #
      #   ```sql
      #   SELECT users.*
      #   FROM(
      #       (SELECT users.id FROM users WHERE id = 8)
      #       UNION
      #       (SELECT users.id FROM users WHERE id = 50)
      #       ORDER BY id DESC
      #    ) users;
      #   ```
      #
      def apply_union_ordering(union_nodes)
        return union_nodes unless union_ordering_values?

        UnionChain.new(self).inline_order_by(union_nodes, union_ordering_values)
      end

      private

      def unionize_error_or_warn!(raise_error = true)
        operand_count = union_operand_count
        if raise_error && operand_count <= 1
          raise ArgumentError.new("You are required to provide 2 or more unions to join!")
        elsif !raise_error && operand_count <= 1
          warn("Warning: You are required to provide 2 or more unions to join.")
        end
      end

      def resolve_relation_node(relation_node)
        case relation_node
        when UnionGroup
          relation_node.to_arel
        when Arel::Nodes::Node
          relation_node
        when String
          Arel::Nodes::Grouping.new(Arel.sql(relation_node))
        else
          relation_node.arel
        end
      end
    end
  end
end

ActiveRecord::Relation.prepend(ActiveRecordExtended::QueryMethods::Unionize)
