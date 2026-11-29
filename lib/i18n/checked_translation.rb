# frozen_string_literal: true

module I18n
  # The result of checking a single translation key via I18n.translate_checked.
  #
  # The +status+ attribute is one of:
  #
  # * +:ok+ - the translation exists and all interpolation variables were given
  # * +:missing_translation+ - no translation exists for the key
  # * +:empty_translation+ - the translation exists but is an empty string
  # * +:missing_interpolation_argument+ - the translation references
  #   interpolation variables that were not passed in the options
  #
  # For the failure statuses the +error+ attribute holds the exception that
  # would have been raised by a regular translate call (an
  # I18n::MissingTranslation or I18n::MissingInterpolationArgument).
  class CheckedTranslation
    STATUSES = %i[
      ok
      missing_translation
      empty_translation
      missing_interpolation_argument
    ].freeze

    attr_reader :key, :status, :translation, :error

    def initialize(key, status, translation: nil, error: nil)
      raise ArgumentError, "unknown status: #{status.inspect}" unless STATUSES.include?(status)

      @key = key
      @status = status
      @translation = translation
      @error = error
    end

    def ok?
      status == :ok
    end
  end
end
