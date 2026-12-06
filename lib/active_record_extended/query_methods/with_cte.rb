# frozen_string_literal: true

require "forwardable"
require "set"

module ActiveRecordExtended
  module QueryMethods
    module WithCTE
      # Raised when an opted-in dependency plan cannot be resolved against the
      # declarations of the current outer WITH.
      class CTEDependencyError < StandardError
        attr_reader :issues

        def initialize(message = nil, issues: [])
          super(message)
          @issues = issues
        end
      end

      class CTECycleError < CTEDependencyError
      end

      # The single relationship graph shared by CTE compilation and the
      # dependency checks. Nodes are the declarations of the current outer
      # WITH; an edge points from a CTE to a CTE it depends on (the dependency
      # must be emitted first). Nested, same-named CTEs that live inside a
      # CTE expression are not outer nodes and keep their own scoping.
      class DependencyGraph
        Node = Struct.new(:key, :name, :expression, :materialized, :index, keyword_init: true)

        def initialize(cte, infer_references: false)
          @cte = cte
          @infer_references = infer_references
          @nodes = build_nodes
          @known_names = @nodes.map(&:name).to_set
          @declared_edges = build_declared_edges
          @reference_edges = infer_references ? build_reference_edges : {}
          @edges = merge_edges
          @issues = []
          @order = plan_order
        end

        attr_reader :nodes, :edges, :issues, :order

        def ordered_keys
          @order.map(&:key)
        end

        def ordered_names
          @order.map(&:name)
        end

        def ordered_entries
          @order.map { |node| [node.key, node.expression] }
        end

        def valid?
          @issues.empty?
        end

        # Raises a descriptive error from the normal query entry point so a
        # missing dependency reports the CTE (usage site) that references it.
        def validate! # rubocop:disable Metrics/AbcSize
          return if valid?

          ordering_issues = @issues.reject { |issue| issue[:type] == :cycle }
          if ordering_issues.any?
            details = ordering_issues.map do |issue|
              case issue[:type]
              when :missing_dependency
                site = issue[:declared_at] ? " Declaration supplied at #{issue[:declared_at]}." : ""
                "CTE `#{issue[:dependent]}` depends on `#{issue[:dependency]}`, " \
                  "but no outer CTE with that name is provided. The reference is used " \
                  "inside the `#{issue[:dependent]}` CTE definition.#{site}"
              when :unknown_dependent
                "Dependencies were declared for `#{issue[:dependent]}`, but no outer CTE " \
                  "with that name is declared in this WITH."
              end
            end
            message = "Unable to order CTE dependencies:\n  #{details.compact.join("\n  ")}"
            raise CTEDependencyError.new(message, issues: @issues)
          end

          cycles = @issues.select { |issue| issue[:type] == :cycle }
          message = "Circular CTE dependency detected: " \
                    "#{cycles.map { |issue| issue[:cycle].join(" -> ") }.join("; ")}"
          raise CTECycleError.new(message, issues: @issues)
        end

        private

        def build_nodes
          @cte.registration_keys.each_with_index.map do |key, index|
            Node.new(
              key: key,
              name: normalize_name(key),
              expression: @cte.with_values[key],
              materialized: @cte.materialized_key?(key),
              index: index
            )
          end
        end

        def build_declared_edges
          edges = {}
          @cte.dependencies.each_pair do |dependent, dependencies|
            edges[normalize_name(dependent)] = Set.new(dependencies.map { |dependency| normalize_name(dependency) })
          end
          edges
        end

        def build_reference_edges
          edges = Hash.new { |hash, key| hash[key] = Set.new }
          @nodes.each do |node|
            sql = expression_sql(node.expression)
            next if sql.nil?

            @nodes.each do |candidate|
              next if candidate.name == node.name
              edges[node.name].add(candidate.name) if references_name?(sql, candidate.name)
            end
          end
          edges
        end

        def merge_edges
          merged = @nodes.to_h { |node| [node.name, Set.new] }
          @declared_edges.each { |dependent, deps| (merged[dependent] ||= Set.new).merge(deps) }
          @reference_edges.each { |dependent, deps| (merged[dependent] ||= Set.new).merge(deps) }
          merged
        end

        def plan_order
          # Recursive WITH statements may reference their own member; keep the
          # registration order and let RECURSIVE semantics handle the cycle.
          return @nodes.dup if @cte.recursive?

          validate_declarations
          return @nodes.dup if @issues.any?

          topological_order || @nodes.dup
        end

        def validate_declarations
          @declared_edges.each do |dependent, dependencies|
            unless @known_names.include?(dependent)
              @issues << { type: :unknown_dependent, dependent: dependent }
            end

            dependencies.each do |dependency|
              next if @known_names.include?(dependency)
              @issues << {
                type: :missing_dependency,
                dependent: dependent,
                dependency: dependency,
                declared_at: @cte.dependency_sites[dependent]
              }
            end
          end
        end

        # Stable Kahn topological sort; nodes that are simultaneously ready
        # keep their original registration order.
        def topological_order # rubocop:disable Metrics/AbcSize
          resolved = Set.new
          remaining = @nodes.map(&:name)
          ordered = []

          while remaining.any?
            ready = remaining.select do |name|
              (@edges[name] || Set.new).all? { |dependency| resolved.include?(dependency) }
            end
            ready.sort_by! { |name| node_index(name) }
            break if ready.empty?

            chosen = ready.first
            ordered << node_for(chosen)
            resolved.add(chosen)
            remaining.delete(chosen)
          end

          if remaining.any?
            @issues << { type: :cycle, names: remaining.dup, cycle: remaining.dup + [remaining.first] }
            return nil
          end

          ordered
        end

        def node_for(name)
          @nodes.find { |node| node.name == name }
        end

        def node_index(name)
          node_for(name)&.index || Float::INFINITY
        end

        def expression_sql(expression)
          case expression
          when ActiveRecord::Relation
            expression.spawn.to_sql
          when Arel::Nodes::Node, Arel::Nodes::SqlLiteral
            expression.to_sql
          else
            expression.respond_to?(:to_sql) ? expression.to_sql : expression.to_s
          end
        rescue StandardError
          nil
        end

        def references_name?(sql, name)
          escaped = Regexp.escape(name.to_s)
          sql.to_s.match?(/(?<![A-Za-z0-9_])"?#{escaped}"?(?![A-Za-z0-9_])/)
        end

        def normalize_name(value)
          base = value.to_s.strip.sub(/\A"(.+)"\z/, '\1')
          base.split(/[(.]/).first.to_s.to_sym
        end
      end

      class WithCTE
        include ActiveRecordExtended::Utilities::Support
        include Enumerable
        extend  Forwardable

        def_delegators :@with_values, :empty?, :blank?, :present?
        attr_reader :with_values, :materialized_keys, :not_materialized_keys,
                    :dependencies, :dependency_sites

        # @param [ActiveRecord::Relation] scope
        def initialize(scope)
          @scope = scope
          reset!
        end

        # @return [Enumerable] Returns the order for which CTE's were imported as.
        def each
          return to_enum(:each) unless block_given?

          with_keys.each do |key|
            yield(key, with_values[key])
          end
        end
        alias each_pair each

        # @param [Hash, WithCTE] value
        def with_values=(value)
          reset!
          pipe_cte_with!(value)
        end

        # @return [Boolean]
        def materialized_key?(key)
          materialized_keys.include?(key.to_sym)
        end

        # @return [Boolean]
        def not_materialized_key?(key)
          not_materialized_keys.include?(key.to_sym)
        end

        # @return [Boolean] Whether this WITH opted into dependency-aware ordering.
        def dependency_planning?
          @dependency_planning == true
        end

        # @return [Boolean] Whether edges are also inferred from compiled references.
        def infer_references?
          @infer_references == true
        end

        # Recursive WITH statements may reference their own member and keep order.
        def recursive?
          @recursive == true || (@scope.respond_to?(:recursive_value?) && @scope.recursive_value?)
        end

        def mark_recursive!
          @recursive = true
        end

        # The original FIFO registration order of the outer CTE declarations.
        def registration_keys
          @with_keys.dup
        end

        # Effective declaration order: the dependency plan when opted in,
        # otherwise the original FIFO registration order.
        def with_keys
          dependency_planning? ? ordered_keys : @with_keys
        end

        def ordered_keys
          dependency_graph.ordered_keys
        end
        alias planned_keys ordered_keys
        alias dependency_order ordered_keys

        # The single relationship graph used by both compilation and checks.
        def dependency_graph
          @dependency_graph ||= DependencyGraph.new(self, infer_references: @infer_references)
        end

        def dependency_issues
          dependency_graph.issues
        end

        # Validate the shared graph and raise a descriptive error for missing
        # or cyclic dependencies.
        def validate_dependencies!
          dependency_graph.validate! if dependency_planning?
          self
        end

        # Hook used by SQL compilation so `to_sql` and an explicit check resolve
        # the exact same relationship graph.
        def prepare_for_compilation!
          validate_dependencies!
          self
        end

        def invalidate_dependency_graph!
          @dependency_graph = nil
        end

        # Declare actual dependency edges for the combined CTEs, e.g.
        # `add_dependencies(alpha: [:z_source])`, and opt into planning.
        #
        # @param [Hash] dependencies Mapping of CTE name to dependency name(s).
        def add_dependencies(dependencies)
          dependencies.each_pair do |name, deps|
            dependent = normalize_dependency_name(name)
            @dependencies[dependent] ||= Set.new
            Array(deps).each do |dependency|
              @dependencies[dependent].add(normalize_dependency_name(dependency))
            end
            @dependency_sites[dependent] ||= capture_declaration_site
          end
          enable_dependency_planning!
        end
        alias declare_dependencies! add_dependencies

        def dependencies=(dependencies)
          @dependencies = {}
          @dependency_sites = {}
          add_dependencies(dependencies) if dependencies.present?
        end

        # Opt into planning without explicit edges; the graph infers edges from
        # the references found in each compiled CTE expression.
        def enable_dependency_planning!(infer_references: false)
          @dependency_planning = true
          @infer_references = infer_references
          invalidate_dependency_graph!
          self
        end

        # Carry dependency declarations from a fragment merged into this WITH.
        def merge_dependencies!(other_cte)
          return self unless other_cte.respond_to?(:dependencies)

          other_cte.dependencies.each_pair do |name, deps|
            add_dependencies(name => deps.to_a)
          end
          if other_cte.dependency_planning?
            enable_dependency_planning!(infer_references: other_cte.infer_references?)
          end
          self
        end

        # @param [Hash, WithCTE] value
        def pipe_cte_with!(value) # rubocop:disable Metrics/AbcSize, Metrics/PerceivedComplexity
          return if value.nil? || value.empty?

          absorb_dependency_metadata!(value) if value.is_a?(WithCTE)

          value.each_pair do |name, expression|
            sym_name = name.to_sym
            next if with_values.key?(sym_name)

            # Ensure we follow FIFO pattern.
            # If the parent has similar CTE alias keys, we want to favor the parent's expressions over its children's.
            if expression.is_a?(ActiveRecord::Relation) && expression.with_values?
              expression.cte = expression.cte.dup if expression.cte

              # Add child's materialized keys to the parent
              @materialized_keys += expression.cte.materialized_keys
              @not_materialized_keys += expression.cte.not_materialized_keys

              pipe_cte_with!(expression.cte)
              expression.cte.reset!
            end

            @with_keys            |= [sym_name]
            @with_values[sym_name] = expression
          end

          invalidate_dependency_graph!
          value.reset! if value.is_a?(WithCTE)
        end

        def reset!
          @with_keys = []
          @with_values = {}
          @materialized_keys = Set.new
          @not_materialized_keys = Set.new
          @dependencies = {}
          @dependency_sites = {}
          @dependency_planning = false
          @infer_references = false
          @recursive = false
          @dependency_graph = nil
        end

        private

        def absorb_dependency_metadata!(other)
          merge_dependencies!(other)
          @recursive = true if other.recursive? && !@recursive
        end

        def normalize_dependency_name(value)
          value.to_s.strip.sub(/\A"(.+)"\z/, '\1').split(/[(.]/).first.to_s.to_sym
        end

        def capture_declaration_site
          site = caller_locations(1, 12)&.find do |location|
            location.path && !location.path.downcase.include?("active_record_extended")
          end
          site ? "#{site.path}:#{site.lineno}" : nil
        end
      end

      class WithChain
        # @param [ActiveRecord::Relation] scope
        def initialize(scope)
          @scope       = scope
          @scope.cte ||= WithCTE.new(scope)
        end

        # @param [Hash, WithCTE] args
        def recursive(args)
          @scope.tap do |scope|
            scope.recursive_value = true
            scope.cte.mark_recursive!
            scope.cte.pipe_cte_with!(args)
          end
        end

        # Opt into dependency-aware CTE ordering and declare the actual
        # dependency edges, e.g. `with.dependencies(alpha: [:z_source])`.
        # Returns the relation so the remaining CTE modifiers can be chained.
        #
        # @param [Hash] args Mapping of CTE name to dependency name(s).
        def dependencies(args)
          @scope.tap do |scope|
            scope.cte ||= WithCTE.new(scope)
            scope.cte.add_dependencies(args)
          end
        end

        # Opt into dependency-aware ordering without an explicit map; the
        # relationship graph infers edges from references in each CTE body.
        def plan_dependencies(infer_references: true)
          @scope.tap do |scope|
            scope.cte ||= WithCTE.new(scope)
            scope.cte.enable_dependency_planning!(infer_references: infer_references)
          end
        end

        # @param [Hash, WithCTE] args
        def materialized(args)
          @scope.tap do |scope|
            args.each_pair do |name, _expression|
              sym_name = name.to_sym
              raise ArgumentError.new("CTE already set as not_materialized") if scope.cte.not_materialized_key?(sym_name)

              scope.cte.materialized_keys << sym_name
            end
            scope.cte.pipe_cte_with!(args)
          end
        end

        # @param [Hash, WithCTE] args
        def not_materialized(args)
          @scope.tap do |scope|
            args.each_pair do |name, _expression|
              sym_name = name.to_sym
              raise ArgumentError.new("CTE already set as materialized") if scope.cte.materialized_key?(sym_name)

              scope.cte.not_materialized_keys << sym_name
            end
            scope.cte.pipe_cte_with!(args)
          end
        end
      end

      # @return [WithCTE]
      def cte
        @values[:cte]
      end

      # @param [WithCTE] cte
      def cte=(cte)
        raise TypeError.new("Must be a WithCTE class type") unless cte.is_a?(WithCTE)

        @values[:cte] = cte
      end

      # @return [Boolean]
      def with_values?
        !(cte.nil? || cte.empty?)
      end

      # @return [Array<Hash>]
      def with_values
        with_values? ? [cte.with_values] : []
      end

      # @param [Hash, WithCTE] values
      def with_values=(values)
        cte.with_values = values
      end

      # @param [Boolean] value
      def recursive_value=(value)
        raise ImmutableRelation if @loaded

        @values[:recursive] = value
      end

      # @return [Boolean]
      def recursive_value?
        !(!@values[:recursive])
      end

      # @param [Hash, WithCTE] opts
      def with(opts = :chain, *rest)
        return WithChain.new(spawn) if opts == :chain

        opts.blank? ? self : spawn.with!(opts, *rest)
      end

      # @param [Hash, WithCTE] opts
      def with!(opts = :chain, *rest)
        case opts
        when :chain
          WithChain.new(self)
        when :recursive
          WithChain.new(self).recursive(*rest)
        else
          tap do |scope|
            scope.cte ||= WithCTE.new(self)
            scope.cte.pipe_cte_with!(opts)
          end
        end
      end

      # Opt into dependency-aware CTE ordering for this query and declare the
      # dependency edges for its outer CTEs. The plan is resolved lazily from
      # the complete merged graph at compile/check time, so fragments may be
      # registered in any order.
      #
      # @param [Hash] dependencies Mapping of CTE name to dependency name(s).
      # @return [ActiveRecord::Relation]
      def with_dependencies(dependencies = {})
        spawn.tap do |scope|
          scope.cte ||= WithCTE.new(scope)
          scope.cte.add_dependencies(dependencies)
        end
      end

      # Validate the shared CTE relationship graph without compiling SQL.
      # Raises `CTEDependencyError` (with the usage site) for unresolved edges.
      #
      # @return [ActiveRecord::Relation]
      def validate_cte_dependencies!
        cte&.validate_dependencies!
        self
      end

      # The relationship graph that `build_with` compiles against.
      #
      # @return [DependencyGraph, nil]
      def cte_dependency_graph
        cte&.dependency_graph
      end

      def build_with(arel)
        return unless with_values?

        # Resolve and validate the same graph that the check entry exposes.
        cte.prepare_for_compilation!

        cte_statements = cte.map do |name, expression|
          grouped_expression = cte.generate_grouping(expression)
          cte_name           = cte.to_arel_sql(cte.double_quote(name.to_s))
          grouped_expression = add_materialized_modifier(grouped_expression, cte, name)

          Arel::Nodes::As.new(cte_name, grouped_expression)
        end

        if recursive_value?
          arel.with(:recursive, cte_statements)
        else
          arel.with(cte_statements)
        end
      end

      private

      def add_materialized_modifier(expression, cte, name)
        if cte.materialized_key?(name)
          Arel.sql("MATERIALIZED #{expression.to_sql}")
        elsif cte.not_materialized_key?(name)
          Arel.sql("NOT MATERIALIZED #{expression.to_sql}")
        else
          expression
        end
      end
    end
  end
end

ActiveRecord::Relation.prepend(ActiveRecordExtended::QueryMethods::WithCTE)

module ActiveRecordExtended
  CTEDependencyError = QueryMethods::WithCTE::CTEDependencyError
  CTECycleError      = QueryMethods::WithCTE::CTECycleError
  CteDependencyGraph = QueryMethods::WithCTE::DependencyGraph
end
