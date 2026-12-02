# frozen_string_literal: true

module ISO3166
  module Historical
    # Batch importer with a non-destructive preview. Rows that map the same
    # literal to two regions during an overlapping period are accepted (the
    # already published protocol stays reverse-readable) but their broken
    # interval is surfaced in the preview instead of being silently overwritten.
    class Import
      # A structured preview of a batch import.
      class Preview
        attr_reader :applied_count, :errors, :warnings

        def initialize
          @applied_count = 0
          @errors = []
          @warnings = []
        end

        def ok?
          errors.empty?
        end

        def ambiguous?
          !warnings.empty?
        end

        def increment_applied!
          @applied_count += 1
        end

        # Human-readable preview lines, including every problematic interval.
        #
        # @return [Array<String>]
        def lines
          error_lines = errors.map { |error| "ERROR: #{error}" }
          warning_lines = warnings.map do |warning|
            "WARNING: #{warning[:message]} (interval #{warning[:interval]})"
          end
          summary = "applied #{applied_count} mapping(s), " \
                    "#{warnings.length} warning(s), #{errors.length} error(s)"
          error_lines + warning_lines + [summary]
        end
      end

      # @param registry [Registry]
      # @param rows [Array<Hash>] mapping rows (string or symbol keys)
      def initialize(registry:, rows: [])
        @registry = registry
        @rows = rows
      end

      # Validates and applies the rows, returning a structured preview.
      #
      # @return [Preview]
      def call
        preview = Preview.new
        @rows.each_with_index do |row, index|
          apply_row(symbolize(row), index, preview)
        end
        record_ambiguities(preview)
        preview
      end
      alias preview call

      private

      # :reek:FeatureEnvy
      def apply_row(row, index, preview)
        identifier = row[:protocol]
        literal = row[:literal]
        target = row[:canonical_code] || row[:region]
        if identifier.nil? || literal.nil? || target.nil?
          preview.errors << "row #{index}: missing :protocol, :literal or :canonical_code"
          return
        end

        register_mapping(identifier, literal, target, row)
        preview.increment_applied!
      end

      def register_mapping(identifier, literal, target, row)
        protocol = @registry.register_protocol(identifier, adopted_on: row[:adopted_on])
        region_attrs = row.slice(:name, :active, :directory, :comments)
        region_attrs[:name] ||= target.to_s
        protocol.map(
          literal: literal,
          target: target,
          effective_on: row[:effective_on],
          ineffective_on: row[:ineffective_on],
          **region_attrs
        )
      end

      def record_ambiguities(preview)
        @registry.ambiguities.each do |issue|
          preview.warnings << {
            protocol: issue[:protocol],
            literal: issue[:literal],
            interval: issue[:interval],
            regions: issue[:regions].map(&:canonical_code),
            message: "literal #{issue[:literal].inspect} maps to multiple regions " \
                     "(#{issue[:regions].map(&:canonical_code).join(', ')}) in protocol " \
                     "#{issue[:protocol].inspect}"
          }
        end
      end

      # :reek:UtilityFunction
      def symbolize(row)
        row.transform_keys(&:to_sym)
      end
    end
  end
end
