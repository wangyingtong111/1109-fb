# frozen_string_literal: true

require 'active_support'
require 'active_support/concern'
require 'digest/sha1'

module FastJsonapi
  MandatoryField = Class.new(StandardError)

  module SerializationCore
    extend ActiveSupport::Concern

    included do
      class << self
        attr_accessor :attributes_to_serialize,
                      :relationships_to_serialize,
                      :cachable_relationships_to_serialize,
                      :uncachable_relationships_to_serialize,
                      :transform_method,
                      :record_type,
                      :record_id,
                      :cache_store_instance,
                      :cache_store_options,
                      :cache_params,
                      :data_links,
                      :meta_to_serialize
      end
    end

    class_methods do
      def id_hash(id, record_type, default_return = false)
        if id.present?
          { id: id.to_s, type: record_type }
        else
          default_return ? { id: nil, type: record_type } : nil
        end
      end

      def links_hash(record, params = {})
        data_links.each_with_object({}) do |(_k, link), hash|
          link.serialize(record, params, hash)
        end
      end

      def attributes_hash(record, fieldset = nil, params = {})
        attributes = attributes_to_serialize
        attributes = attributes.slice(*fieldset) if fieldset.present?
        attributes = {} if fieldset == []

        attributes.each_with_object({}) do |(_k, attribute), hash|
          attribute.serialize(record, params, hash)
        end
      end

      def relationships_hash(record, relationships = nil, fieldset = nil, includes_list = nil, params = {})
        relationships = relationships_to_serialize if relationships.nil?
        relationships = relationships.slice(*fieldset) if fieldset.present?
        relationships = {} if fieldset == []

        relationships.each_with_object({}) do |(key, relationship), hash|
          included = includes_list.present? && includes_list.include?(key)
          relationship.serialize(record, included, params, hash)
        end
      end

      def meta_hash(record, params = {})
        FastJsonapi.call_proc(meta_to_serialize, record, params)
      end

      def record_hash(record, fieldset, includes_list, params = {})
        if cache_store_instance
          cache_opts = record_cache_options(cache_store_options, fieldset, includes_list, params)
          record_hash = cache_store_instance.fetch(record, **cache_opts) do
            temp_hash = id_hash(id_from_record(record, params), record_type, true)
            temp_hash[:attributes] = attributes_hash(record, fieldset, params) if attributes_to_serialize.present?
            temp_hash[:relationships] = relationships_hash(record, cachable_relationships_to_serialize, fieldset, includes_list, params) if cachable_relationships_to_serialize.present?
            temp_hash[:links] = links_hash(record, params) if data_links.present?
            temp_hash
          end
          if uncachable_relationships_to_serialize.present?
            # Never write the per-call, uncachable relationships back into the
            # cached fragment. Dup the cached hash so the object held by the
            # cache backend stays untouched even when it returns the same
            # object it stores.
            record_hash = record_hash.dup
            uncached_relationships = relationships_hash(
              record,
              uncachable_relationships_to_serialize,
              fieldset,
              includes_list,
              params
            )
            record_hash[:relationships] = (record_hash[:relationships] || {}).merge(uncached_relationships)
          end
        else
          record_hash = id_hash(id_from_record(record, params), record_type, true)
          record_hash[:attributes] = attributes_hash(record, fieldset, params) if attributes_to_serialize.present?
          record_hash[:relationships] = relationships_hash(record, nil, fieldset, includes_list, params) if relationships_to_serialize.present?
          record_hash[:links] = links_hash(record, params) if data_links.present?
        end

        record_hash[:meta] = meta_hash(record, params) if meta_to_serialize.present?
        record_hash
      end

      # Cache options helper. Builds the cache namespace from the projection
      # boundary of the current request.
      #
      # The reusable fragment is only shared by requests with the same sparse
      # fieldset, the same active include paths and the same values for the
      # params explicitly declared as part of the projection. Temporary params
      # that were not declared are ignored so they cannot invalidate a
      # reusable fragment.
      #
      # @param options [Hash] default cache options
      # @param fieldset [Array, nil] passed fieldset values
      # @param includes_list [Array, nil] passed included values
      # @param params [Hash] the serializer params
      #
      # @return [Hash] processed options hash
      def record_cache_options(options, fieldset, includes_list, params)
        options = options ? options.dup : {}
        namespace = [options[:namespace] || 'jsonapi-serializer']

        projection = projection_namespace_segments(fieldset, includes_list, params)
        namespace.concat(projection)

        options[:namespace] = namespace.join('-')
        options
      end

      # Builds the ordered, value-stable list of namespace segments that
      # describe the current projection. Fieldset ordering is normalized so
      # equivalent fields, regardless of input order, map to the same cache
      # entry.
      #
      # @param fieldset [Array, nil] passed fieldset values
      # @param includes_list [Array, nil] passed included values
      # @param params [Hash] the serializer params
      #
      # @return [Array<String>] namespace segments describing the projection
      def projection_namespace_segments(fieldset, includes_list, params)
        segments = []

        unless fieldset.nil?
          fieldset_key = stable_key(fieldset.map(&:to_s).sort)
          segments << "fieldset:#{fieldset_key}"
        end

        if includes_list.present?
          include_key = stable_key(include_segments(includes_list))
          segments << "include:#{include_key}"
        end

        params_key = params_projection_key(params)
        segments << "params:#{params_key}" unless params_key.nil?

        segments
      end

      # Reduces the declared projection params to a stable, order-independent
      # key. Returns nil when no params participate in the projection.
      #
      # @param params [Hash] the serializer params
      #
      # @return [String, nil]
      def params_projection_key(params)
        declared = cache_params
        return nil if declared.blank? || params.blank?

        values = declared.each_with_object([]) do |name, result|
          result << "#{name}:#{params[name].inspect}" if params.key?(name)
        end

        return nil if values.empty?

        stable_key(values.sort)
      end

      # Produces a deterministic, length-bounded key for a list of string
      # segments.
      #
      # @param segments [Array<String>]
      #
      # @return [String]
      def stable_key(segments)
        joined = segments.join('_')
        return Digest::SHA1.hexdigest(joined) if joined.length > 40

        joined
      end

      # Normalizes the include paths that are active for the current record.
      # Top-level records receive an Array of include symbols; records reached
      # through `get_included_records` receive the parsed Hash whose keys are
      # the active root includes.
      #
      # @param includes_list [Array, Hash, nil]
      #
      # @return [Array<String>] sorted, unique include path strings
      def include_segments(includes_list)
        return [] if includes_list.blank?

        list = includes_list.is_a?(Hash) ? includes_list.keys : includes_list
        list.map(&:to_s).uniq.sort
      end

      def id_from_record(record, params)
        return FastJsonapi.call_proc(record_id, record, params) if record_id.is_a?(Proc)
        return record.send(record_id) if record_id
        raise MandatoryField, 'id is a mandatory field in the jsonapi spec' unless record.respond_to?(:id)

        record.id
      end

      # It chops out the root association (first part) from each include.
      #
      # It keeps an unique list and collects all of the rest of the include
      # value to hand it off to the next related to include serializer.
      #
      # This method will turn that include array into a Hash that looks like:
      #
      #   {
      #       authors: Set.new([
      #         'books',
      #         'books.genre',
      #         'books.genre.books',
      #         'books.genre.books.authors',
      #         'books.genre.books.genre'
      #       ]),
      #       genre: Set.new(['books'])
      #   }
      #
      # Because the serializer only cares about the root associations
      # included, it only needs the first segment of each include
      # (for books, it's the "authors" and "genre") and it doesn't need to
      # waste cycles parsing the rest of the include value. That will be done
      # by the next serializer in line.
      #
      # @param includes_list [List] to be parsed
      # @return [Hash]
      def parse_includes_list(includes_list)
        includes_list.each_with_object({}) do |include_item, include_sets|
          include_base, include_remainder = include_item.to_s.split('.', 2)
          include_sets[include_base.to_sym] ||= Set.new
          include_sets[include_base.to_sym] << include_remainder if include_remainder
        end
      end

      # includes handler
      def get_included_records(record, includes_list, known_included_objects, fieldsets, params = {})
        return unless includes_list.present?
        return [] unless relationships_to_serialize

        includes_list = parse_includes_list(includes_list)

        includes_list.each_with_object([]) do |include_item, included_records|
          relationship_item = relationships_to_serialize[include_item.first]

          next unless relationship_item&.include_relationship?(record, params)

          included_objects = Array(relationship_item.fetch_associated_object(record, params))
          next if included_objects.empty?

          static_serializer = relationship_item.static_serializer
          static_record_type = relationship_item.static_record_type

          included_objects.each do |inc_obj|
            serializer = static_serializer || relationship_item.serializer_for(inc_obj, params)
            record_type = static_record_type || serializer.record_type

            if include_item.last.any?
              serializer_records = serializer.get_included_records(inc_obj, include_item.last, known_included_objects, fieldsets, params)
              included_records.concat(serializer_records) unless serializer_records.empty?
            end

            code = "#{record_type}_#{serializer.id_from_record(inc_obj, params)}"
            next if known_included_objects.include?(code)

            known_included_objects << code

            included_records << serializer.record_hash(inc_obj, fieldsets[record_type], includes_list, params)
          end
        end
      end
    end
  end
end
