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
  # ### Temporal Reads
  #
  # Each history row represents one effective occurrence, so a slug that is
  # reused after being replaced is retained as a separate entry.
  #
  #     record.slug_history                 # all occurrences, oldest first
  #     record.slug_at(time)                # slug effective at that time
  #     record.slug_history_at(time)        # occurrences active at that time
  #     record.slugs.at(time)               # same temporal read through the association
  #     Post.friendly.find("old", at: time) # point-in-time friendly find
  #
  # For legacy rows, `created_at` is used as the start of the occurrence and the
  # next occurrence supplies the end. Pass the serialized history scope (or a
  # Hash matching the configured scope columns) to `scope:` when a record has
  # moved between scopes. Rows without enough timing information report a
  # `:missing_start` or `:missing_end` `temporal_status` rather than inventing
  # an effective range.
  #
  # Because the same slug can now occur more than once for one record, new
  # installations create the history table without a unique index on
  # `slug`/`sluggable_type`/`scope`. Existing installations should remove that
  # unique index before relying on reused-slug history.
  #
  # @guide end
  module History
    # Adds temporal reads to the regular slug association without changing the
    # existing finder behavior.
    module SlugAssociation
      def at(time, scope: nil)
        proxy_association.owner.slug_history_at(time, scope: scope)
      end

      def timeline
        proxy_association.owner.slug_history
      end
    end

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
          class_name: Slug.to_s,
          extend: FriendlyId::History::SlugAssociation
        }

        after_save :create_slug
      end
    end

    module FinderMethods
      include ::FriendlyId::FinderMethods

      def find(*args, allow_nil: false, at: nil, as_of: nil, scope: nil)
        time = at || as_of
        return super(*args, allow_nil: allow_nil) if time.nil?

        id = args.first
        return super(*args, allow_nil: allow_nil) if args.count != 1 || FriendlyId.unfriendly_id?(id)

        first_by_friendly_id(id, at: time, scope: scope).tap { |result| return result unless result.nil? }
        return super(*args, allow_nil: allow_nil) if potential_primary_key?(id)

        raise_not_found_exception(id) unless allow_nil
      rescue ActiveRecord::RecordNotFound => exception
        raise exception unless allow_nil
      end

      def exists?(conditions = :none, at: nil, as_of: nil, scope: nil)
        time = at || as_of
        return super(conditions) if time.nil? || FriendlyId.unfriendly_id?(conditions)

        exists_by_friendly_id?(conditions, at: time, scope: scope) || super(conditions)
      end

      def find_by_friendly_id(id, at: nil, as_of: nil, scope: nil)
        time = at || as_of
        first_by_friendly_id(id, at: time, scope: scope) or raise_not_found_exception(id)
      end

      def exists_by_friendly_id?(id, at: nil, as_of: nil, scope: nil)
        time = at || as_of
        if time
          !first_by_friendly_id(id, at: time, scope: scope).nil?
        else
          super(id) || joins(:slugs).where(slug_history_clause(parse_friendly_id(id))).exists?
        end
      end

      private

      def first_by_friendly_id(id, at: nil, scope: nil)
        if at
          temporal_slug_record(parse_friendly_id(id), at, scope)
        else
          super(id) || slug_table_record(parse_friendly_id(id))
        end
      end

      def slug_table_record(id)
        select(quoted_table_name + ".*").joins(:slugs).where(slug_history_clause(id)).order(Slug.arel_table[:id].desc).first
      end

      def slug_history_clause(id)
        Slug.arel_table[:sluggable_type].eq(base_class.to_s).and(Slug.arel_table[:slug].eq(id))
      end

      def temporal_slug_record(id, time, scope)
        rows = Slug.where(slug_history_clause(id))
        scope_value = history_scope_value(scope)
        rows = rows.where(scope: scope_value) unless scope_value.nil?

        relation = scope_value.nil? ? self : base_class.unscoped
        rows.order(Slug.arel_table[:id].desc).each do |row|
          owner = row.sluggable
          next unless owner && owner.respond_to?(:slug_history)

          occurrence = owner.slug_history.find { |entry| entry.id == row.id }
          next unless occurrence && occurrence.effective_at?(time)

          record = relation.where(base_class.primary_key => row.sluggable_id).first
          return record if record
        end

        nil
      end

      def history_scope_value(scope)
        return nil if scope.nil?
        return scope.to_s unless scope.is_a?(Hash)

        scope.sort_by { |column, _| column.to_s }.map { |column, value| "#{column}:#{value}" }.join(",")
      end
    end

    # Return every recorded occurrence in chronological order.
    #
    # The records are FriendlyId::Slug instances, so callers can inspect
    # `slug`, `scope`, `effective_from` and `effective_until` directly.
    def slug_history
      entries = slugs.reorder(:id).to_a
      entries.sort_by! { |entry| [entry.effective_from ? entry.effective_from.to_f : 0, entry.id || 0] }

      entries.each_with_index do |entry, index|
        following = entries[index + 1]
        if following.nil?
          entry.assign_history_window(nil, known: true, terminal: true)
        elsif following.effective_from
          entry.assign_history_window(following.effective_from, known: true, terminal: false)
        else
          entry.assign_history_window(nil, known: false, terminal: false)
        end
      end

      entries
    end

    # Return the history occurrences that were effective at the supplied time.
    #
    # When a scope is supplied it must be the serialized scope stored in the
    # history table (for example, `"city_id:1"`). A Hash is also accepted and
    # will be serialized in the same column order FriendlyId uses.
    def slug_history_at(time, scope: nil)
      scope_value = normalized_history_scope(scope)
      slug_history.select do |entry|
        (scope_value.nil? || entry.scope == scope_value) && entry.effective_at?(time)
      end
    end

    # Return the friendly id that was effective at the supplied time.
    def slug_at(time, scope: nil)
      entry = slug_history_at(time, scope: scope).last
      entry && entry.slug
    end
    alias friendly_id_at slug_at

    # Return the specific address occurrence effective at the supplied time.
    def slug_state_at(slug, time, scope: nil)
      slug_history_at(time, scope: scope).reverse.find { |entry| entry.slug == slug }
    end

    # Return all occurrences of a particular address, in chronological order.
    def slug_occurrences(slug)
      slug_history.each_with_object([]) do |entry, occurrences|
        occurrences << entry if entry.slug == slug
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
      return true if check
      return false if scope_changed_in_last_save?

      relation = slugs.where(slug: friendly_id)
      relation = relation.where(scope: serialized_scope) if friendly_id_config.uses?(:scoped)
      return false unless relation.exists?

      previous_slug = previous_slug_in_last_save
      return true if previous_slug.nil? || previous_slug == friendly_id

      # If the slug we are leaving was a real recorded occurrence, this is a
      # new effective window even when the target slug was used before. If it
      # was never recorded (for example, after a history repair), keep the
      # existing occurrence rather than inventing a duplicate window.
      !slugs.where(slug: previous_slug).exists?
    end

    def scope_changed_in_last_save?
      return false unless friendly_id_config.uses?(:scoped)

      changes =
        if respond_to?(:saved_changes)
          saved_changes
        elsif respond_to?(:previous_changes)
          previous_changes
        else
          {}
        end

      friendly_id_config.scope_columns.any? { |column| changes.key?(column.to_s) }
    end

    def previous_slug_in_last_save
      field = friendly_id_config.query_field.to_s
      change =
        if respond_to?(:saved_change_to_attribute?)
          saved_change_to_attribute(field)
        elsif respond_to?(:saved_changes)
          saved_changes[field]
        elsif respond_to?(:previous_changes)
          previous_changes[field]
        end

      change && change.first
    end

    def normalized_history_scope(scope)
      return nil if scope.nil?
      return serialized_scope if scope == :current && friendly_id_config.uses?(:scoped)
      return scope.to_s unless scope.is_a?(Hash)

      scope.sort_by { |column, _| column.to_s }.map { |column, value| "#{column}:#{value}" }.join(",")
    end
  end
end
