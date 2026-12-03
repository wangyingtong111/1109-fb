# frozen_string_literal: true

require_relative "../metadata_provenance"

class Shrine
  module Plugins
    # Documentation can be found on https://shrinerb.com/docs/plugins/add_metadata
    module AddMetadata
      def self.configure(uploader, **options)
        uploader.opts[:add_metadata] ||= { definitions: [] }
        if options.key?(:metadata_contract)
          uploader.opts[:add_metadata][:metadata_contract] = options[:metadata_contract]
        end
      end

      module ClassMethods
        def add_metadata(name = nil, **options, &block)
          opts[:add_metadata][:definitions] << [name, options, block]

          metadata_method(name) if name
        end

        def metadata_method(*names)
          names.each { |name| _metadata_method(name) }
        end

        private

        def _metadata_method(name)
          self::UploadedFile.send(:define_method, name) do
            metadata[name.to_s]
          end
        end
      end

      module InstanceMethods
        def extract_metadata(io, **)
          metadata = super
          extract_custom_metadata(io, **, metadata:)
          metadata
        end

        private

        def extract_custom_metadata(io, **options)
          opts[:add_metadata][:definitions].each do |name, definition_options, block|
            result = instance_exec(io, **options, &block)

            if result.nil? && definition_options[:skip_nil]
              # Do not store this metadata
            elsif name
              options[:metadata].merge! name.to_s => result
            else
              options[:metadata].merge! result.transform_keys(&:to_s) if result
            end

            # rewind between metadata blocks
            io.rewind
          end
        end
      end

      module AttacherMethods
        def add_metadata(new_metadata, &block)
          file!.add_metadata(new_metadata, &block)
          set(file) # trigger model write
        end

        def confirm_metadata(field, value = nil, **options)
          file!.confirm_metadata(field, value, **options)
          set(file) # trigger model write
        end

        def revoke_metadata_confirmation(field, **options)
          result = file!.revoke_metadata_confirmation(field, **options)
          set(file) # trigger model write
          result
        end

        def clear_metadata(field, **options)
          result = file!.clear_metadata(field, **options)
          set(file) # trigger model write
          result
        end

        def remove_metadata(*fields, **options)
          result = file!.remove_metadata(*fields, **options)
          set(file) # trigger model write
          result
        end

        def apply_metadata_refresh(candidates = nil, **options)
          receipt = file!.apply_metadata_refresh(candidates, **options)
          set(file) # trigger model write
          receipt
        end

        def carry_metadata_from(source, **options)
          file!.carry_metadata_from(source, **options)
          set(file) # trigger model write
          file
        end

        def carry_previous_confirmed_metadata!(**options)
          previous_file = @previous&.file
          fail Shrine::Error, "no previous attachment to carry metadata from" unless previous_file

          file!.carry_metadata_from(previous_file, **options)
          set(file) # trigger model write
          file
        end
      end

      module FileMethods
        def initialize(data)
          super
          raw_provenance =
            data.is_a?(Hash) && (data[:metadata_provenance] || data["metadata_provenance"])
          @metadata_provenance = MetadataProvenance.new(raw_provenance)

          if shrine_class.respond_to?(:opts)
            contract = shrine_class.opts.dig(:add_metadata, :metadata_contract)
          end
          metadata_provenance.register_contract(contract) if contract
        end

        def data
          result = super
          result["metadata_provenance"] = metadata_provenance.to_h unless metadata_provenance.empty?
          result
        end

        def metadata_provenance
          @metadata_provenance ||= MetadataProvenance.new
        end

        def add_metadata(new_metadata, &block)
          @metadata = @metadata.merge(new_metadata, &block)
        end

        def confirm_metadata(field, value = nil, **options)
          field = field.to_s
          value = metadata[field] if value.nil? && metadata.key?(field)
          confirmation = metadata_provenance.record_confirmation(field, value, **options)
          @metadata = metadata.merge(field => value)
          confirmation
        end
        alias record_metadata_confirmation confirm_metadata

        def revoke_metadata_confirmation(field, remove_value: true, **options)
          field = field.to_s
          revocation = metadata_provenance.revoke_confirmation(field, **options)
          @metadata = metadata.reject { |key, _| key.to_s == field } if remove_value
          revocation
        end

        def clear_metadata(field, **options)
          field = field.to_s
          clear_record = metadata_provenance.clear_field(field, **options)
          @metadata = metadata.reject { |key, _| key.to_s == field }
          clear_record
        end

        def remove_metadata(*fields, **options)
          fields.map { |field| clear_metadata(field, **options) }
        end

        def blank_metadata(field, value = "", **options)
          confirm_metadata(field, value, blank: true, **options)
        end

        def metadata_reading(field)
          field = field.to_s
          current = metadata_provenance.fields.dig(field, "current") || {}
          {
            "field" => field,
            "value" => metadata[field],
            "present" => metadata.key?(field),
            "blank" => metadata[field] == "",
            "cleared" => current["status"] == MetadataProvenance::STATUS_CLEARED,
            "revoked" => current["status"] == MetadataProvenance::STATUS_REVOKED,
            "source" => current["source"],
            "status" => current["status"],
            "confirmation_id" => current["confirmation_id"],
            "confirmation_version" => current["confirmation_version"]
          }
        end

        def metadata_blank?(field)
          metadata[field.to_s] == ""
        end

        def metadata_cleared?(field)
          status = metadata_provenance.fields.dig(field.to_s, "current", "status")
          status == MetadataProvenance::STATUS_CLEARED
        end

        def metadata_confirmed?(field)
          current = metadata_provenance.fields.dig(field.to_s, "current") || {}
          %w[manual import].include?(current["source"]) &&
            %w[confirmed blank].include?(current["status"])
        end

        def apply_metadata_refresh(candidates = nil, **options)
          candidates, options = normalize_refresh_arguments(candidates, options)
          receipt = metadata_provenance.apply_candidates(candidates, **options)
          receipt["adopted"].each do |field, value|
            @metadata = metadata.merge(field => value)
          end
          receipt
        end

        def metadata_refresh_receipt
          metadata_provenance.last_receipt
        end

        def carry_metadata_from(source, fields: nil,
                                sources: [MetadataProvenance::SOURCE_MANUAL,
                                          MetadataProvenance::SOURCE_IMPORT],
                                include_all: false)
          source_ledger =
            if source.is_a?(MetadataProvenance)
              source
            elsif source.respond_to?(:metadata_provenance)
              source.metadata_provenance
            else
              raw = source.is_a?(Hash) && (source["metadata_provenance"] || source[:metadata_provenance])
              MetadataProvenance.new(raw || source)
            end

          source_file_id =
            source.respond_to?(:id) ? source.id :
              source.is_a?(Hash) && (source["id"] || source[:id])
          source_storage =
            source.respond_to?(:storage_key) ? source.storage_key :
              source.is_a?(Hash) && (source["storage"] || source[:storage])
          requested_fields = Array(fields).map(&:to_s)
          allowed_sources = Array(sources).map(&:to_s)

          selected_fields =
            if requested_fields.any?
              requested_fields
            else
              source_ledger.fields.select do |field, state|
                current = state["current"] || {}
                include_all ||
                  (allowed_sources.include?(current["source"]) &&
                   !%w[revoked cleared].include?(current["status"]))
              end.keys
            end

          selected_fields.each do |field|
            state = source_ledger.fields[field]
            next unless state

            current = state["current"] || {}
            next unless requested_fields.any? || include_all || allowed_sources.include?(current["source"])

            @metadata = metadata.merge(field => current["value"]) if current.key?("value")
            metadata_provenance.carry_field(
              field,
              state,
              origin_file_id: source_file_id,
              origin_storage: source_storage
            )
          end

          self
        end

        private

        def normalize_refresh_arguments(candidates, options)
          return [candidates, options] unless candidates.nil?

          option_keys = %w[
            contract round_id policy_version current_policy_version
            expected_versions candidate_versions at
          ]
          keyword_options = {}
          candidate_options = {}

          options.each do |key, value|
            if option_keys.include?(key.to_s)
              keyword_options[key.to_sym] = value
            else
              candidate_options[key] = value
            end
          end

          [candidate_options, keyword_options]
        end
      end
    end

    register_plugin(:add_metadata, AddMetadata)
  end
end
