# frozen_string_literal: true

module ActiveInteraction
  class Base # rubocop:disable Lint/EmptyClass
    # @!method self.date(*attributes, options = {})
    #   Creates accessors for the attributes and ensures that values passed to
    #     the attributes are Dates. String values are processed using `parse`
    #     unless the format option is given, in which case they will be
    #     processed with `strptime`. Blank strings are treated as a `nil` value.
    #
    #   @!macro filter_method_params
    #   @option options [String] :format parse strings using this format string
    #   @option options [Object, Proc] :base value used to fill in grouped
    #     fragments that were not submitted. Providing this option switches the
    #     filter into partial mode where missing fragments are inherited
    #     instead of causing an error.
    #
    #   @example
    #     date :birthday
    #   @example
    #     date :birthday, format: '%Y-%m-%d'
  end

  # @private
  class DateFilter < AbstractDateTimeFilter
    register :date
  end
end
