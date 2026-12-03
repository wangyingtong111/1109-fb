require "json"
require "friendly_id/slugged"

module FriendlyId
  # @guide begin
  #
  # ## Unique Slugs by Scope
  #
  # The {FriendlyId::Scoped} module allows FriendlyId to generate unique slugs
  # within a scope.
  #
  # This allows, for example, two restaurants in different cities to have the slug
  # `joes-diner`:
  #
  #     class Restaurant < ActiveRecord::Base
  #       extend FriendlyId
  #       belongs_to :city
  #       friendly_id :name, :use => :scoped, :scope => :city
  #     end
  #
  #     class City < ActiveRecord::Base
  #       extend FriendlyId
  #       has_many :restaurants
  #       friendly_id :name, :use => :slugged
  #     end
  #
  #     City.friendly.find("seattle").restaurants.friendly.find("joes-diner")
  #     City.friendly.find("chicago").restaurants.friendly.find("joes-diner")
  #
  # Without :scoped in this case, one of the restaurants would have the slug
  # `joes-diner` and the other would have `joes-diner-f9f3789a-daec-4156-af1d-fab81aa16ee5`.
  #
  # The value for the `:scope` option can be the name of a `belongs_to` relation, or
  # a column.
  #
  # Additionally, the `:scope` option can receive an array of scope values:
  #
  #     class Cuisine < ActiveRecord::Base
  #       extend FriendlyId
  #       has_many :restaurants
  #       friendly_id :name, :use => :slugged
  #     end
  #
  #     class City < ActiveRecord::Base
  #       extend FriendlyId
  #       has_many :restaurants
  #       friendly_id :name, :use => :slugged
  #     end
  #
  #     class Restaurant < ActiveRecord::Base
  #       extend FriendlyId
  #       belongs_to :city
  #       friendly_id :name, :use => :scoped, :scope => [:city, :cuisine]
  #     end
  #
  # All supplied values will be used to determine scope.
  #
  # ### Scope Serialization and Legacy Records
  #
  # When the scoped feature is combined with {FriendlyId::History History}, the
  # scope of each historic slug is stored in the `friendly_id_slugs.scope`
  # column. The scope is serialized as a JSON array of `[column, value]` pairs,
  # sorted by column name:
  #
  #     [["locale","en"],["team",null]]
  #
  # This encoding is unambiguous: a `nil` value (for example a draft that has
  # not been assigned to a grouping yet) serializes differently from an empty
  # string (a record explicitly assigned to a default grouping), and values are
  # embedded literally, so text containing the legacy separators (`:` or `,`)
  # or non-ASCII characters such as Chinese is preserved as-is.
  #
  # Earlier versions of FriendlyId serialized the scope as
  # `"column:value,column:value"`. That format can not tell `nil` apart from an
  # empty string, and a value containing `:` or `,` can produce the same string
  # as a different, otherwise legal combination of field values. For history
  # records written in that legacy format, the original grouping can therefore
  # not always be determined; FriendlyId does not paper over this by mapping
  # such values onto a shared default. Instead, lookups and conflict checks
  # match both the current and the legacy serialization of the record's
  # present scope, so old slugs remain findable without rewriting existing
  # rows, and ambiguous legacy rows are treated conservatively (they may
  # report a conflict, but never merge two distinct groupings into one).
  #
  # ### Finding Records by Friendly ID
  #
  # If you are using scopes your friendly ids may not be unique, so a simple find
  # like:
  #
  #     Restaurant.friendly.find("joes-diner")
  #
  # may return the wrong record. In these cases it's best to query through the
  # relation:
  #
  #     @city.restaurants.friendly.find("joes-diner")
  #
  # Alternatively, you could pass the scope value as a query parameter:
  #
  #     Restaurant.where(:city_id => @city.id).friendly.find("joes-diner")
  #
  #
  # ### Finding All Records That Match a Scoped ID
  #
  # Query the slug column directly:
  #
  #     Restaurant.where(:slug => "joes-diner")
  #
  # ### Routes for Scoped Models
  #
  # Recall that FriendlyId is a database-centric library, and does not set up any
  # routes for scoped models. You must do this yourself in your application. Here's
  # an example of one way to set this up:
  #
  #     # in routes.rb
  #     resources :cities do
  #       resources :restaurants
  #     end
  #
  #     # in views
  #     <%= link_to 'Show', [@city, @restaurant] %>
  #
  #     # in controllers
  #     @city = City.friendly.find(params[:city_id])
  #     @restaurant = @city.restaurants.friendly.find(params[:id])
  #
  #     # URLs:
  #     http://example.org/cities/seattle/restaurants/joes-diner
  #     http://example.org/cities/chicago/restaurants/joes-diner
  #
  # @guide end
  module Scoped
    # FriendlyId::Config.use will invoke this method when present, to allow
    # loading dependent modules prior to overriding them when necessary.
    def self.setup(model_class)
      model_class.friendly_id_config.use :slugged
    end

    # Sets up behavior and configuration options for FriendlyId's scoped slugs
    # feature.
    def self.included(model_class)
      model_class.class_eval do
        friendly_id_config.class.send :include, Configuration
      end
    end

    def serialized_scope
      pairs = friendly_id_config.scope_columns.sort.map { |column| [column, send(column)] }
      JSON.generate(pairs)
    end

    # The scope serialization used by earlier versions of FriendlyId, kept
    # so that slug history records written with it remain usable.
    #
    # This format joins `column:value` pairs with commas. It can not
    # distinguish `nil` from an empty string, and values containing `:` or
    # `,` can collide with a different, otherwise legal combination of field
    # values. For such inputs the original grouping of a legacy history
    # record can not be determined from the stored string alone.
    def legacy_serialized_scope
      friendly_id_config.scope_columns.sort.map { |column| "#{column}:#{send(column)}" }.join(",")
    end

    # All scope serializations under which this record's current grouping
    # may appear in the slug history: the canonical encoding plus the
    # legacy one. Reading code uses this so that history records written
    # before the encoding change remain findable without being rewritten.
    def possible_serialized_scopes
      [serialized_scope, legacy_serialized_scope].uniq
    end

    def scope_for_slug_generator
      if friendly_id_config.uses?(:History)
        return super
      end
      relation = self.class.base_class.unscoped.friendly
      friendly_id_config.scope_columns.each do |column|
        relation = relation.where(column => send(column))
      end
      primary_key_name = self.class.primary_key
      relation.where(self.class.arel_table[primary_key_name].not_eq(send(primary_key_name)))
    end
    private :scope_for_slug_generator

    def slug_generator
      friendly_id_config.slug_generator_class.new(scope_for_slug_generator, friendly_id_config)
    end
    private :slug_generator

    def should_generate_new_friendly_id?
      (changed & friendly_id_config.scope_columns).any? || super
    end

    # This module adds the `:scope` configuration option to
    # {FriendlyId::Configuration FriendlyId::Configuration}.
    module Configuration
      # Gets the scope value.
      #
      # When setting this value, the argument should be a symbol referencing a
      # `belongs_to` relation, or a column.
      #
      # @return Symbol The scope value
      attr_accessor :scope

      # Gets the scope columns.
      #
      # Checks to see if the `:scope` option passed to
      # {FriendlyId::Base#friendly_id} refers to a relation, and if so, returns
      # the realtion's foreign key. Otherwise it assumes the option value was
      # the name of column and returns it cast to a String.
      #
      # @return String The scope column
      def scope_columns
        [@scope].flatten.map { |s| (reflection_foreign_key(s) or s).to_s }
      end

      private

      def reflection_foreign_key(scope)
        reflection = model_class.reflections[scope] || model_class.reflections[scope.to_s]
        reflection.try(:foreign_key)
      end
    end
  end
end
