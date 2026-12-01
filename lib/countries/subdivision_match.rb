# frozen_string_literal: true

module ISO3166
  # The result of a subdivision lookup that keeps every matching candidate
  # together with the source of the match, so callers can audit whether the
  # input string was a subdivision code, a base name or a translated name.
  class SubdivisionMatch
    # How the input string matched the subdivision:
    # +:code+ (exact subdivision code), +:name+ (base name) or +:translation+ (translated name).
    attr_reader :matched_by

    # The locale of the translated name that matched. Only set when +matched_by+ is +:translation+.
    attr_reader :matched_locale

    attr_reader :code, :subdivision

    def initialize(code:, subdivision:, matched_by:, matched_locale: nil)
      @code = code
      @subdivision = subdivision
      @matched_by = matched_by
      @matched_locale = matched_locale
    end

    def name
      subdivision.name
    end

    # @return [String] the administrative type of the matched subdivision (e.g. +"county"+, +"town"+)
    def type
      subdivision.type
    end

    def translations
      subdivision.translations
    end

    def ==(other)
      other.is_a?(SubdivisionMatch) &&
        other.code == code &&
        other.matched_by == matched_by &&
        other.matched_locale == matched_locale
    end

    def eql?(other)
      self == other
    end

    def hash
      [code, matched_by, matched_locale].hash
    end
  end
end
