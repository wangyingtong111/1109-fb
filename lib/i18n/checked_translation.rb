# frozen_string_literal: true

module I18n
  # The result of checking one translation request with
  # I18n.translate_checked.
  class CheckedTranslation
    STATUSES = %i[
      ok
      missing_translation
      empty_translation
      missing_interpolation_argument
    ].freeze

    attr_reader :key, :status, :translation, :error

    def initialize(key, status, translation: nil, error: nil)
      unless STATUSES.include?(status)
        raise ArgumentError, "unknown checked translation status: #{status.inspect}"
      end

      @key = key
      @status = status
      @translation = translation
      @error = error
    end

    def ok?
      status == :ok
    end

    def missing_translation?
      status == :missing_translation
    end

    def empty_translation?
      status == :empty_translation
    end

    def missing_interpolation_argument?
      status == :missing_interpolation_argument
    end

    def to_h
      { key: key, status: status, translation: translation, error: error }
    end
  end
end
