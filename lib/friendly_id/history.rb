module FriendlyId
  # @guide begin
  #
  # ## History: Avoiding 404's When Slugs Change
  #
  # FriendlyId's {FriendlyId::History History} module adds the ability to store a
  # log of a model's slugs, so that when its friendly id changes, it's still
  # possible to perform finds by the old id.
  #
  # The primary use case for this is avoiding broken URLs.
  #
  # ### Setup
  #
  # In order to use this module, you must add a table to your database schema to
  # store the slug records. FriendlyId provides a generator for this purpose:
  #
  #     rails generate friendly_id
  #     rake db:migrate
  #
  # This will add a table named `friendly_id_slugs`, used by the {FriendlyId::Slug}
  # model.
  #
  # ### Considerations
  #
  # Because recording slug history requires creating additional database records,
  # this module has an impact on the performance of the associated model's `create`
  # method.
  #
  # ### Example
  #
  #     class Post < ActiveRecord::Base
  #       extend FriendlyId
  #       friendly_id :title, :use => :history
  #     end
  #
  #     class PostsController < ApplicationController
  #
  #       before_filter :find_post
  #
  #       ...
  #
  #       def find_post
  #         @post = Post.friendly.find params[:id]
  #
  #         # If an old id or a numeric id was used to find the record, then
  #         # the request slug will not match the current slug, and we should do
  #         # a 301 redirect to the new path
  #         if params[:id] != @post.slug
  #           return redirect_to @post, :status => :moved_permanently
  #         end
  #       end
  #     end
  #
  # ### Dependent
  #
  # This module adds a polymorphic `has_many :slugs, ...` association to the model class.
  # By default slugs will be destroyed when the record is destroyed.
  # You can change this behavior with the `dependent` configuration option in
  # `initializers/friendly_id.rb`.
  #
# ### Reviewing Historical Addresses
#
# The regular friendly finders only look up records by the slug they
# *currently* use (within the current relation, if any). When you need to
# explain where an *old* address used to point - for example, to audit stale
# links after a record moved to another scope - use
# {FriendlyId::History::FinderMethods#find_by_historical_friendly_id} as a
# separate entry point:
#
#     class Restaurant < ActiveRecord::Base
#       extend FriendlyId
#       belongs_to :city
#       friendly_id :name, :use => [:scoped, :history], :scope => :city
#     end
#
#     restaurant = Restaurant.friendly.find_by_historical_friendly_id("joes-diner", :scope => seattle)
#     restaurant.slug # => "joes-diner-and-pizza" (the *current* slug)
#     restaurant.city # => #<City name: "Portland"> (the *current* scope)
#
# The lookup searches the slug history for the most recent record that used
# the given slug, optionally narrowed to a serialized scope, without
# restricting the record's current slug or scope. It never changes the
# record: the returned record keeps its current scope and slug, so links
# regenerated from it (for example via `to_param`) point at the current
# address. When several scopes used the same slug, the record that used it
# most recently is returned, so pass `:scope` to disambiguate addresses that
# were reused in different directories.
#
  # @guide end
  module History
    module Configuration
      def dependent_value
        dependent.nil? ? :destroy : dependent
      end
    end

    def self.setup(model_class)
      model_class.instance_eval do
        friendly_id_config.use :slugged
        friendly_id_config.class.send :include, History::Configuration
        friendly_id_config.finder_methods = FriendlyId::History::FinderMethods
        FriendlyId::Finders.setup(model_class) if friendly_id_config.uses? :finders
      end
    end

    # Configures the model instance to use the History add-on.
    def self.included(model_class)
      model_class.class_eval do
        has_many :slugs, -> { order(id: :desc) }, **{
          as: :sluggable,
          dependent: @friendly_id_config.dependent_value,
          class_name: Slug.to_s
        }

        after_save :create_slug
      end
    end

    module FinderMethods
      include ::FriendlyId::FinderMethods

      def exists_by_friendly_id?(id)
        super || joins(:slugs).where(slug_history_clause(parse_friendly_id(id))).exists?
      end

      # Finds the record that most recently used the given friendly id,
      # regardless of the slug or scope the record currently uses.
      #
      # This is a dedicated entry point for reviewing historical addresses;
      # it does not change the behavior of the regular finders, which only
      # match the record's current slug within the current relation.
      #
      # When the model uses the `:scoped` addon, pass the `:scope` option to
      # look up the address within a specific scope. The option accepts the
      # same shapes as the scope itself: a record or raw value for a single
      # scope column, an array of values for multiple scope columns, or a
      # hash keyed by scope column (or relation) name. When `:scope` is
      # omitted, the history of all scopes is searched.
      #
      # Returns nil when no record ever used the given id. The returned
      # record always reflects its *current* scope and slug.
      def find_by_historical_friendly_id(id, scope: nil)
        historical_slug_record(parse_friendly_id(id), scope)
      end

      private

      def first_by_friendly_id(id)
        super || slug_table_record(parse_friendly_id(id))
      end

      def slug_table_record(id)
        select(quoted_table_name + ".*").joins(:slugs).where(slug_history_clause(id)).order(Slug.arel_table[:id].desc).first
      end

      def slug_history_clause(id)
        Slug.arel_table[:sluggable_type].eq(base_class.to_s).and(Slug.arel_table[:slug].eq(id))
      end

      def historical_slug_record(id, scope)
        clause = slug_history_clause(id)
        if friendly_id_config.uses?(:scoped)
          unless scope.nil?
            clause = clause.and(Slug.arel_table[:scope].eq(serialized_historical_scope(scope)))
          end
        elsif !scope.nil?
          raise ArgumentError, "the :scope option can only be used with models that use the :scoped addon"
        end
        select(quoted_table_name + ".*").joins(:slugs).where(clause).order(Slug.arel_table[:id].desc).first
      end

      # Serializes a scope value the same way {FriendlyId::Scoped#serialized_scope}
      # does for a record, so it can be matched against stored slug history.
      def serialized_historical_scope(scope)
        columns = friendly_id_config.scope_columns.sort
        values =
          case scope
          when Hash
            columns.map { |column| historical_scope_hash_value(scope, column) }
          when Array
            scope
          else
            [scope]
          end
        unless values.size == columns.size
          raise ArgumentError, "expected #{columns.size} scope value(s) for #{columns.join(", ")}, but got #{values.size}"
        end
        columns.zip(values).map { |column, value| "#{column}:#{historical_scope_value_id(value)}" }.join(",")
      end

      def historical_scope_hash_value(hash, column)
        keys = [column.to_sym, column.to_s]
        Array(friendly_id_config.scope).each do |name|
          foreign_key = friendly_id_config.send(:reflection_foreign_key, name)
          keys.concat([name.to_sym, name.to_s]) if (foreign_key || name).to_s == column
        end
        key = keys.find { |candidate| hash.key?(candidate) }
        hash[key] unless key.nil?
      end

      def historical_scope_value_id(value)
        value.respond_to?(:id) ? value.id : value
      end
    end

    private

    # If we're updating, don't consider historic slugs for the same record
    # to be conflicts. This will allow a record to revert to a previously
    # used slug.
    def scope_for_slug_generator
      relation = super.joins(:slugs)
      unless new_record?
        relation = relation.merge(Slug.where("sluggable_id <> ?", id))
      end
      if friendly_id_config.uses?(:scoped)
        relation = relation.where(Slug.arel_table[:scope].eq(serialized_scope))
      end
      relation
    end

    def create_slug
      return unless friendly_id
      return if history_is_up_to_date?
      # Allow reversion back to a previously used slug
      relation = slugs.where(slug: friendly_id)
      if friendly_id_config.uses?(:scoped)
        relation = relation.where(scope: serialized_scope)
      end
      relation.destroy_all unless relation.empty?
      slugs.create! do |record|
        record.slug = friendly_id
        record.scope = serialized_scope if friendly_id_config.uses?(:scoped)
      end
    end

    def history_is_up_to_date?
      latest_history = slugs.first
      check = latest_history.try(:slug) == friendly_id
      if friendly_id_config.uses?(:scoped)
        check &&= latest_history.scope == serialized_scope
      end
      check
    end
  end
end
