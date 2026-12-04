# frozen_string_literal: true

module ActiveRecordExtended
  module QueryMethods
    module Window # rubocop:disable Metrics/ModuleLength
      class DefineWindowChain
        include ActiveRecordExtended::Utilities::Support
        include ActiveRecordExtended::Utilities::OrderBy

        def initialize(scope, window_name)
          @scope        = scope
          @window_name  = window_name
        end

        def partition_by(*partitions, order_by: nil)
          @scope.window_values! << {
            window_name:  to_arel_sql(@window_name),
            partition_by: flatten_to_sql(partitions),
            order_by:     order_by_expression(order_by)
          }

          @scope
        end
      end

      class WindowSelectBuilder
        include ActiveRecordExtended::Utilities::Support

        def initialize(window_function, args, window_name)
          @window_function = window_function
          @win_args        = to_sql_array(args)
          @over            = to_arel_sql(window_name)
        end

        def build_select(alias_name = nil)
          window_arel = generate_named_function(@window_function, *@win_args).over(@over)

          if alias_name.nil?
            window_arel
          else
            nested_alias_escape(window_arel, alias_name)
          end
        end
      end

      def window_values
        @values.fetch(:window, [])
      end

      def window_values!
        @values[:window] ||= []
      end

      def window_values?
        !window_values.empty?
      end

      def window_values=(*values)
        @values[:window] = values.flatten(1)
      end

      # Merges another relation's window definitions into this relation.
      #
      # Identical definitions are reused as-is. When the other relation
      # defines a different window under an already taken name, the incoming
      # window is renamed so each definition keeps its own partition/order.
      #
      # Returns a mapping of any renamed windows (original name => new name).
      def merge_window_values!(other_window_values)
        renames       = {}
        merged_values = window_values.dup

        other_window_values.each do |window_value|
          existing = merged_values.find { |value| value[:window_name] == window_value[:window_name] }

          if existing.nil?
            merged_values << window_value
          elsif existing != window_value
            new_name = generate_unique_window_name(window_value[:window_name], merged_values)
            merged_values << window_value.merge(window_name: new_name)
            renames[window_value[:window_name]] = new_name
          end
        end

        self.window_values = merged_values
        renames
      end

      # Rewrites OVER references within this relation's select values that point
      # to renamed windows. Only select values originating from +incoming_selects+
      # are considered, so this relation's own projections are left untouched.
      def rewrite_window_references!(incoming_selects, renames)
        return if renames.blank? || incoming_selects.blank?

        self.select_values = select_values.map do |select_value|
          if incoming_selects.any? { |node| node.equal?(select_value) }
            rename_window_over_references(select_value, renames)
          else
            select_value
          end
        end
      end

      def define_window(name)
        spawn.define_window!(name)
      end

      def define_window!(name)
        DefineWindowChain.new(self, name)
      end

      def select_window(window_function, *args, over:, as: nil)
        spawn.select_window!(window_function, args, over: over, as: as)
      end

      def select_window!(window_function, *args, over:, as: nil)
        args.flatten!
        args.compact!

        select_statement = WindowSelectBuilder.new(window_function, args, over).build_select(as)
        _select!(select_statement)
      end

      def build_windows(arel)
        declared_window_names = []

        window_values.each do |window_value|
          next if declared_window_names.include?(window_value[:window_name])

          declared_window_names << window_value[:window_name]

          window = arel.window(window_value[:window_name])
          window = window.partition(window_value[:partition_by]) if window_value[:partition_by].present?
          window.order(window_value[:order_by])                  if window_value[:order_by]
        end
      end

      private

      def generate_unique_window_name(window_name, existing_values)
        base_name = window_name.to_s
        taken     = existing_values.map { |value| value[:window_name].to_s }
        counter   = 0
        counter  += 1 while taken.include?("#{base_name}_#{counter + 1}")
        Arel.sql("#{base_name}_#{counter + 1}")
      end

      def rename_window_over_references(node, renames)
        case node
        when Arel::Nodes::Over
          new_name = renames[node.right]
          new_name ? Arel::Nodes::Over.new(node.left, new_name) : node
        when Arel::Nodes::Grouping
          Arel::Nodes::Grouping.new(rename_window_over_references(node.expr, renames))
        when Arel::Nodes::As
          Arel::Nodes::As.new(rename_window_over_references(node.left, renames), node.right)
        else
          node
        end
      end
    end
  end
end

ActiveRecord::Relation.prepend(ActiveRecordExtended::QueryMethods::Window)
