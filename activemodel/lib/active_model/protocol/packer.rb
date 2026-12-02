# frozen_string_literal: true

require "active_model/protocol"

module ActiveModel
  module Protocol
    # Packs records for one outbound protocol and reads them back.
    #
    # A single export can carry records in two kinds of section:
    #
    # * +:internal+ - an internal review section. It keeps the model's common
    #   name (ActiveModel::Name#name) and its internal +param_key+. Protocol
    #   aliases are never applied or recognized here.
    # * +:archive+ - an external archive section bound to +protocol+. It is
    #   encoded uniformly with the issued protocol alias, while the internal
    #   +param_key+ and validation errors keep the model's real identity.
    #
    # The packer is stateless: packing a record never mutates its class or
    # ActiveModel::Name, and no per-record mapping is cached as a global name.
    class Packer
      INTERNAL_SECTION = :internal
      ARCHIVE_SECTION = :archive
      SECTIONS = [INTERNAL_SECTION, ARCHIVE_SECTION].freeze

      attr_reader :protocol

      def initialize(protocol)
        @protocol = ActiveModel::Protocol.normalize(protocol)
      end

      # Encodes +record+ for +section+. +associations+ names list-like
      # attributes that may reference the record itself (self-referential
      # lists are allowed in the archive contract); repeats are emitted as
      # references instead of being walked again.
      def pack(record, section:, associations: [])
        unless SECTIONS.include?(section)
          raise ArgumentError, "unknown section #{section.inspect}; expected one of #{SECTIONS.inspect}"
        end

        visiting = {}
        packed = pack_record(record, section, associations.map(&:to_s), visiting)
        visiting.clear
        packed
      end

      # Reads a packed payload back. The alias is only honored when the
      # payload belongs to this packer's protocol and to the archive section;
      # an internal payload resolves through the real class name only.
      def read(payload = nil, section: nil, type: nil, attributes: nil)
        payload ||= {}
        section ||= payload[:section] || payload["section"]
        type ||= payload[:type] || payload["type"]
        attributes ||= payload[:attributes] || payload["attributes"] || {}
        section = section.to_sym

        model_class =
          if section == ARCHIVE_SECTION
            ActiveModel::Protocol.resolve(@protocol, type)
          else
            resolve_internal(type)
          end

        {
          protocol: section == ARCHIVE_SECTION ? @protocol : nil,
          section: section,
          type: type,
          model: model_class,
          param_key: model_class.model_name.param_key,
          attributes: deep_dup(attributes)
        }
      end

      private
        def pack_record(record, section, association_names, visiting = nil)
          visiting ||= {}
          model_name = record.model_name
          external =
            if section == ARCHIVE_SECTION
              archive_type(record)
            else
              model_name.name
            end

          packed = {
            protocol: section == ARCHIVE_SECTION ? @protocol : nil,
            section: section,
            type: external,
            # The internal param key is always the model's real one, in
            # every section, so forms and error lookups stay consistent.
            param_key: model_name.param_key,
            attributes: pack_attributes(record, section, association_names, visiting)
          }

          errors = pack_errors(record)
          packed[:errors] = errors if errors
          packed
        end

        def archive_type(record)
          external = ActiveModel::Protocol.external_name_for(@protocol, record.class)
          unless external
            raise ProtocolError,
              "#{record.class} has no issued name in protocol #{@protocol.inspect} " \
              "for the archive section"
          end
          external
        end

        def pack_attributes(record, section, association_names, visiting)
          attributes = record_attributes(record)
          attribute_names = attributes.keys
          association_names.each do |name|
            attribute_names << name unless attribute_names.include?(name)
          end

          attribute_names.each_with_object({}) do |key, result|
            if association_names.include?(key)
              value = record.public_send(key)
              result[key] = pack_association(value, section, association_names, visiting)
            else
              value = attributes[key]
              result[key] = deep_dup(value)
            end
          end
        end

        def pack_association(value, section, association_names, visiting)
          records = Array(value)
          records.map do |associated|
            if associated.respond_to?(:model_name)
              pack_or_reference(associated, section, association_names, visiting)
            else
              deep_dup(associated)
            end
          end
        end

        # Self-referential lists are legal in the archive contract. Track
        # records by object identity within this pack only, so a cycle emits a
        # reference stub rather than looping or changing the model's name.
        def pack_or_reference(record, section, association_names, visiting)
          key = record.object_id

          if visiting[key]
            return { ref: visiting[key], section: section }
          end

          visiting[key] = reference_identity(record)
          packed = pack_record(record, section, association_names, visiting)
          packed
        end

        def reference_identity(record)
          ActiveModel::Protocol.external_name_for(@protocol, record.class) ||
            record.model_name.name
        end

        def record_attributes(record)
          if record.respond_to?(:attributes)
            record.attributes
          elsif record.respond_to?(:to_h)
            record.to_h
          else
            {}
          end
        end

        def pack_errors(record)
          return nil unless record.respond_to?(:errors)
          return nil if record.errors.none?

          # Errors keep the original field names and the model's real
          # identity, even inside an aliased archive payload.
          record.errors.map do |error|
            {
              model: record.class.model_name.name,
              param_key: record.class.model_name.param_key,
              attribute: error.attribute,
              type: error.type,
              message: record.errors.full_message(error.attribute, error.message)
            }
          end
        end

        def resolve_internal(type)
          model_class = type.safe_constantize
          return model_class if model_class && model_class.respond_to?(:model_name)

          raise ProtocolError,
            "#{type.inspect} cannot be resolved as a model in the #{INTERNAL_SECTION.inspect} section"
        end

        def deep_dup(value)
          value.deep_dup
        rescue NoMethodError
          value
        end
    end
  end
end
