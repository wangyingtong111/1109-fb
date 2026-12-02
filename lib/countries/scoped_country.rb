# frozen_string_literal: true

module ISO3166
  # A {Country} resolved through an {ISO3166::Scope}. It behaves like a regular
  # country but remembers the scope revision and override rules that produced
  # its data so lookups stay auditable after the scope changes.
  class ScopedCountry < Country
    WITHDRAWN = :iso3166_withdrawn

    attr_reader :scope, :source_revision, :source_rule_id, :overridden_fields, :withdrawn_fields

    # Bypasses {CountryClassMethods#new}, which only accepts a single argument
    # and validates codes against the global directory.
    def self.new(data, **options)
      allocate.tap { |instance| instance.send(:initialize, data, **options) }
    end

    # :reek:LongParameterList
    def initialize(data, scope:, revision:, rule_id:, overridden_fields:, withdrawn_fields:)
      @country_data_or_code = data
      @scope = scope
      @source_revision = revision
      @source_rule_id = rule_id
      @overridden_fields = overridden_fields
      @withdrawn_fields = withdrawn_fields
      @data = data
      @subdivisions = nil
    end

    # @return [Hash] the provenance describing which configuration produced this country.
    def source
      {
        scope: scope.name,
        revision: source_revision,
        rule_id: source_rule_id,
        alpha2: alpha2,
        overridden_fields: overridden_fields,
        withdrawn_fields: withdrawn_fields
      }
    end

    # @return [Symbol] +:override+ when the country was customized by the scope, otherwise +:base+.
    def data_source
      overridden_fields.any? ? :override : :base
    end

    # Fields explicitly withdrawn by the scope never silently fall back to the
    # base directory; accessing them reports a missing field.
    ISO3166::DEFAULT_COUNTRY_HASH.each_key do |method_name|
      class_eval <<-RUBY, __FILE__, __LINE__ + 1
        def #{method_name}
          raise MissingFieldError.new(alpha2, :#{method_name}) if withdrawn_fields.include?('#{method_name}')

          super()
        end
      RUBY
    end

    def [](key)
      key = key.to_s if key.is_a?(Symbol)
      raise MissingFieldError.new(alpha2, key) if withdrawn_fields.include?(key)

      super
    end

    def to_s
      raise MissingFieldError.new(alpha2, :iso_short_name) if withdrawn_fields.include?('iso_short_name')

      super
    end

    def subdivisions
      @subdivisions ||= scope.subdivisions_for(alpha2, source_revision)
    end

    def reload
      @data = @country_data_or_code
    end
  end
end
