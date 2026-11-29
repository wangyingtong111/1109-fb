# frozen_string_literal: true

module Discard
  # Handles soft deletes of records.
  #
  # Options:
  #
  # - :discard_column - The columns used to track soft delete, defaults to `:discarded_at`.
  module Model
    extend ActiveSupport::Concern

    included do
      class_attribute :discard_column
      self.discard_column = :discarded_at

      scope :kept, ->(*associations, **options) {
        relation = undiscarded
        associations.empty? && options.empty? ? relation : relation.with_discarded(*associations, **options)
      }
      scope :undiscarded, ->{ where(discard_column => nil) }
      scope :discarded, ->{ where.not(discard_column => nil) }
      scope :with_discarded, ->(*associations, **options) {
        Discard::Model.with_discarded_scope(self, associations, options)
      }
      scope :joins_with_discarded, ->(*associations, **options) {
        with_discarded(*associations, **options)
      }
      scope :with_discarded_associations, ->(*associations, **options) {
        with_discarded(*associations, **options)
      }

      define_model_callbacks :discard
      define_model_callbacks :undiscard
    end

    # :nodoc:
    module ClassMethods
      # Discards the records by instantiating each
      # record and calling its {#discard} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were discarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're discarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to discard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all(discarded_at: Time.current) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).discard_all
      def discard_all
        kept.each(&:discard)
      end

      # Discards the records by instantiating each
      # record and calling its {#discard!} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were discarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're discarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to discard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all!(discarded_at: Time.current) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).discard_all!
      def discard_all!
        kept.each(&:discard!)
      end

      # Undiscards the records by instantiating each
      # record and calling its {#undiscard} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were undiscarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're undiscarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to undiscard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all(discarded_at: nil) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).undiscard_all
      def undiscard_all
        discarded.each(&:undiscard)
      end

      # Undiscards the records by instantiating each
      # record and calling its {#undiscard!} method.
      # Each object's callbacks are executed.
      # Returns the collection of objects that were undiscarded.
      #
      # Note: Instantiation, callback execution, and update of each
      # record can be time consuming when you're undiscarding many records at
      # once. It generates at least one SQL +UPDATE+ query per record (or
      # possibly more, to enforce your callbacks). If you want to undiscard many
      # rows quickly, without concern for their associations or callbacks, use
      # #update_all!(discarded_at: nil) instead.
      #
      # ==== Examples
      #
      #   Person.where(age: 0..18).undiscard_all!
      def undiscard_all!
        discarded.each(&:undiscard!)
      end
    end

    class << self
      # Applies the `with_discarded` scope.
      #
      # Without arguments this removes the condition on the model's own discard
      # column. With arguments, each argument is treated as an association name
      # when possible; otherwise it is treated as a table name or join alias.
      # Association targets are joined without their discard condition while all
      # other association conditions are preserved.
      def with_discarded_scope(relation, associations, options)
        selectors = normalize_discarded_selectors(associations, options)

        if selectors.empty?
          relation.unscope(where: { relation.table_name => relation.klass.discard_column })
        else
          selectors.inject(relation) do |scope, selector|
            with_discarded_selector(scope, selector)
          end
        end
      end

      private

        DISCARD_SELECTOR_OPTIONS = %i[
          association associations association_alias association_aliases
          alias aliases table tables table_name only for on join joins
          with_discarded including_discarded
        ].freeze

        def normalize_discarded_selectors(associations, options)
          associations = associations.dup
          associations << options if !options.empty? && associations.empty?

          if associations.last.is_a?(Hash)
            options = associations.pop.merge(options)
          end

          selectors = associations.flatten.compact

          options.each do |key, value|
            if DISCARD_SELECTOR_OPTIONS.include?(key.to_sym)
              selectors.concat(selectors_from_option(value))
            elsif value
              selectors << key
            end
          end

          selectors.map { |selector| selector.respond_to?(:name) && !selector.is_a?(String) && !selector.is_a?(Symbol) ? selector.name : selector }.uniq
        end

        def selectors_from_option(value)
          if value.is_a?(Hash)
            value.select { |_, enabled| enabled }.keys
          else
            Array(value).flatten.compact
          end
        end

        def with_discarded_selector(relation, selector)
          if (reflection = relation.klass.reflect_on_association(selector))
            with_discarded_association(relation, reflection)
          elsif selector.to_s == relation.klass.table_name.to_s
            relation.unscope(where: { selector => relation.klass.discard_column })
          elsif (reflection = joined_association_for_selector(relation, selector))
            with_discarded_association(relation, reflection)
          elsif (reflection = unique_association_for_table(relation.klass, selector))
            with_discarded_association(relation, reflection)
          else
            relation.unscope(where: { selector => relation.klass.discard_column })
          end
        end

        def joined_association_for_selector(relation, selector)
          join_sources = relation.arel.join_sources

          relation.klass.reflect_on_all_associations.find do |reflection|
            target_join_sources(join_sources, reflection, relation).any? do |join_source|
              join_alias_name(join_source.left).to_s == selector.to_s
            end
          end
        end

        def unique_association_for_table(klass, selector)
          reflections = klass.reflect_on_all_associations.select do |reflection|
            reflection.klass.table_name.to_s == selector.to_s
          end

          reflections.one? ? reflections.first : nil
        end

        def with_discarded_association(relation, reflection)
          join_sources = relation.arel.join_sources
          target_sources = target_join_sources(join_sources, reflection, relation)

          if target_sources.empty? && !association_joined?(relation, reflection.name)
            relation = relation.joins(reflection.name)
            join_sources = relation.arel.join_sources
            target_sources = target_join_sources(join_sources, reflection, relation)
          end

          target_sources.each do |join_source|
            table_name = join_alias_name(join_source.left)
            discard_column = discard_column_for(reflection.klass)
            on = join_source.right
            on.expr = remove_discard_constraints(on.expr, table_name, discard_column)
          end

          relation = relation.except(:joins, :left_outer_joins).joins(*join_sources) unless target_sources.empty?

          target_sources.map { |join_source| join_alias_name(join_source.left) }.uniq.inject(relation) do |scope, table_name|
            scope.unscope(where: { table_name => discard_column_for(reflection.klass) })
          end
        end

        def association_joined?(relation, name)
          joins = relation.joins_values + relation.left_outer_joins_values
          joins.any? do |join|
            if join.is_a?(Hash)
              join.key?(name)
            else
              join.to_s == name.to_s
            end
          end
        end

        def target_join_sources(join_sources, reflection, relation)
          matching_tables = join_sources.select do |join_source|
            join_source_targets_table?(join_source, reflection.klass.table_name)
          end

          matching_alias = []

          if reflection.respond_to?(:alias_candidate)
            alias_candidate = reflection.alias_candidate(relation.table_name).to_s
            matching_alias = matching_tables.select do |join_source|
              alias_name = join_alias_name(join_source.left).to_s
              alias_name == alias_candidate || alias_name.start_with?("#{alias_candidate}_")
            end
          end

          return matching_alias unless matching_alias.empty?

          matching_foreign_keys = matching_tables.select do |join_source|
            on = join_source.right.expr

            if reflection.belongs_to?
              references_attribute?(on, reflection.active_record.table_name, reflection.foreign_key)
            else
              references_attribute?(on, join_alias_name(join_source.left), reflection.foreign_key)
            end
          end

          return matching_foreign_keys unless matching_foreign_keys.empty?

          matching_tables.one? ? matching_tables : []
        end

        def join_source_targets_table?(join_source, table_name)
          table = join_source.left
          table = table.left if table.is_a?(Arel::Nodes::TableAlias)

          table.respond_to?(:name) && table.name.to_s == table_name.to_s
        end

        def join_alias_name(table)
          case table
          when Arel::Nodes::TableAlias, Arel::Table
            table.name
          else
            table.respond_to?(:name) ? table.name : table.to_s
          end
        end

        def references_attribute?(node, table_name, attribute_name)
          return false if node.nil?

          if node.is_a?(Arel::Attributes::Attribute)
            return join_alias_name(node.relation).to_s == table_name.to_s &&
              node.name.to_s == attribute_name.to_s
          end

          each_arel_child(node).any? do |child|
            references_attribute?(child, table_name, attribute_name)
          end
        end

        def remove_discard_constraints(node, table_name, discard_column)
          return if node.nil?

          if node.is_a?(Arel::Nodes::And)
            children = node.children.filter_map do |child|
              remove_discard_constraints(child, table_name, discard_column)
            end

            return if children.empty?
            return children.first if children.one?

            node.class.new(children)
          elsif references_attribute?(node, table_name, discard_column)
            nil
          else
            node
          end
        end

        def each_arel_child(node)
          if node.respond_to?(:children)
            node.children
          elsif node.respond_to?(:left) && node.respond_to?(:right)
            [node.left, node.right]
          elsif node.respond_to?(:expr)
            [node.expr]
          else
            []
          end
        end

        def discard_column_for(klass)
          klass.respond_to?(:discard_column) ? klass.discard_column : :discarded_at
        end
    end

    # @return [Boolean] true if this record has been discarded, otherwise false
    def discarded?
      self[self.class.discard_column].present?
    end

    # @return [Boolean] false if this record has been discarded, otherwise true
    def undiscarded?
      !discarded?
    end
    alias kept? undiscarded?

    # Discard the record in the database
    #
    # @return [Boolean] true if successful, otherwise false
    def discard
      return false if discarded?

      with_transaction_returning_status do
        run_callbacks(:discard) do
          update_attribute(self.class.discard_column, Time.current)
        end
      end
    end

    # Discard the record in the database
    #
    # There's a series of callbacks associated with #discard!. If the
    # <tt>before_discard</tt> callback throws +:abort+ the action is cancelled
    # and #discard! raises {Discard::RecordNotDiscarded}.
    #
    # @return [Boolean] true if successful
    # @raise {Discard::RecordNotDiscarded}
    def discard!
      discard || _raise_record_not_discarded
    end

    # Undiscard the record in the database
    #
    # @return [Boolean] true if successful, otherwise false
    def undiscard
      return false unless discarded?

      with_transaction_returning_status do
        run_callbacks(:undiscard) do
          update_attribute(self.class.discard_column, nil)
        end
      end
    end

    # Undiscard the record in the database
    #
    # There's a series of callbacks associated with #undiscard!. If the
    # <tt>before_undiscard</tt> callback throws +:abort+ the action is cancelled
    # and #undiscard! raises {Discard::RecordNotUndiscarded}.
    #
    # @return [Boolean] true if successful
    # @raise {Discard::RecordNotUndiscarded}
    def undiscard!
      undiscard || _raise_record_not_undiscarded
    end

    private

    def _raise_record_not_discarded
      raise ::Discard::RecordNotDiscarded.new(discarded_fail_message, self)
    end

    def _raise_record_not_undiscarded
      raise ::Discard::RecordNotUndiscarded.new(undiscarded_fail_message, self)
    end

    def discarded_fail_message
      return "A discarded record cannot be discarded" if discarded?

      "Failed to discard the record"
    end

    def undiscarded_fail_message
      return "An undiscarded record cannot be undiscarded" if undiscarded?

      "Failed to undiscard the record"
    end
  end
end
