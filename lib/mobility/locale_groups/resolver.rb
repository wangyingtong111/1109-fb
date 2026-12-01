# frozen_string_literal: true

module Mobility
  module LocaleGroups
    # Selects a single locale for a whole group of fields.
    #
    # Unlike per-field fallback reads, the resolver walks the locale preference
    # order and adopts the *first* locale in which every required field is
    # complete. Required fields therefore always come from one language
    # version. Optional fields never influence eligibility and are resolved
    # afterwards using the policy declared on their {FieldContract}:
    #
    # - +:selected_locale+ — value is taken only from the adopted locale
    # - +:independent+ — value may fall back on its own through the preference
    #   order if the adopted locale has no value
    #
    # All reads go through a {Snapshot}, so the decision is reproducible and
    # immune to writes that land after the snapshot was taken.
    class Resolver
      # @param [SelectionCache] cache
      def initialize(cache: SelectionCache.new)
        @cache = cache
      end

      # @return [SelectionCache]
      attr_reader :cache

      # Resolve one group against an already-pinned snapshot.
      #
      # @param [Snapshot] snapshot
      # @param [GroupContract] contract
      # @param [Boolean] use_cache whether the version-aware cache may be used
      # @return [GroupSelection]
      def resolve(snapshot, contract, use_cache: true)
        record = snapshot.record
        record_key = record_key(record)
        contract_key = [contract.name, contract.fingerprint(record)]

        if use_cache && (cached = @cache.read(record_key, contract_key, snapshot.version))
          return mark_cache_hit(cached)
        end

        contracts = contract.field_contracts(record)
        required = contracts.select(&:required?)
        optional = contracts.reject(&:required?)
        preference = contract.locale_preference(record)

        candidates = preference.map do |locale|
          evaluate_candidate(snapshot, locale, required)
        end

        chosen = candidates.find(&:complete?)
        selected_locale = chosen&.locale

        fields = resolve_fields(snapshot, contracts, required, optional, selected_locale, preference)

        selection = GroupSelection.new(
          group: contract.name,
          selected_locale: selected_locale,
          version: snapshot.version,
          candidates: candidates,
          fields: fields
        )

        use_cache ? @cache.write(record_key, contract_key, snapshot.version, selection) : selection
      end

      private

      def evaluate_candidate(snapshot, locale, required)
        values = {}
        missing = []
        skipped_at = nil

        required.each do |contract|
          value = snapshot.read(contract.name, locale)
          values[contract.name] = value
          next if contract.complete?(value)

          skipped_at ||= contract.name
          missing << contract.name
        end

        Candidate.new(
          locale: locale,
          complete: missing.empty?,
          missing: missing,
          field_values: values,
          skipped_at: skipped_at
        )
      end

      def resolve_fields(snapshot, contracts, required, optional, selected_locale, preference)
        contracts.each_with_object({}) do |contract, result|
          result[contract.name] =
            if contract.required?
              resolve_required(snapshot, contract, selected_locale)
            else
              resolve_optional(snapshot, contract, selected_locale, preference)
            end
        end
      end

      def resolve_required(snapshot, contract, selected_locale)
        if selected_locale.nil?
          return blank_field(contract, required: true)
        end

        value = snapshot.read(contract.name, selected_locale)
        FieldValue.new(
          field: contract.name,
          value: value,
          source_locale: selected_locale,
          required: true
        )
      end

      def resolve_optional(snapshot, contract, selected_locale, preference)
        case contract.optional_policy
        when :selected_locale
          value = selected_locale.nil? ? nil : snapshot.read(contract.name, selected_locale)
          FieldValue.new(field: contract.name, value: value,
                         source_locale: value.nil? ? nil : selected_locale,
                         required: false, policy: :selected_locale)
        when :independent
          resolve_independent(snapshot, contract, selected_locale, preference)
        end
      end

      def resolve_independent(snapshot, contract, selected_locale, preference)
        order = independent_order(selected_locale, preference)
        order.each do |locale|
          value = snapshot.read(contract.name, locale)
          next unless contract.complete?(value)

          return FieldValue.new(field: contract.name, value: value,
                                source_locale: locale, required: false,
                                policy: :independent)
        end

        blank_field(contract, required: false, policy: :independent)
      end

      # Independent optional fields keep the adopted locale first when one
      # exists, then continue through the remaining preference order.
      def independent_order(selected_locale, preference)
        return preference if selected_locale.nil?
        [selected_locale, *preference.reject { |locale| locale == selected_locale }]
      end

      def blank_field(contract, required:, policy: nil)
        FieldValue.new(field: contract.name, value: nil,
                       source_locale: nil, required: required, policy: policy)
      end

      def record_key(record)
        record.respond_to?(:id) ? record.id : record.object_id
      end

      def mark_cache_hit(selection)
        GroupSelection.new(
          group: selection.group,
          selected_locale: selection.selected_locale,
          version: selection.version,
          candidates: selection.candidates,
          fields: selection.fields,
          cache_hit: true
        )
      end
    end
  end
end
