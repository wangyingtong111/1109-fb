module Geocoder
  ##
  # Helpers for deciding whether two address strings describe the same place.
  # This is deliberately more forgiving than a lookup query: punctuation,
  # whitespace (including line breaks), and letter case are presentation
  # details, not a new business address.
  module AddressIdentity
    PUNCTUATION_AND_SYMBOLS = /[^\p{L}\p{N}\s]/u

    module_function

    ##
    # Return a stable identity for an address-like value.
    def normalize(value)
      return nil if value.nil?

      text = value.to_s
      if text.respond_to?(:unicode_normalize)
        begin
          text = text.unicode_normalize(:nfkc)
        rescue ArgumentError, Encoding::CompatibilityError
          # Some strings in non-Unicode encodings cannot be normalized.
        end
      end
      text = text.downcase
      text = text.gsub(PUNCTUATION_AND_SYMBOLS, " ")
      text.gsub(/\s+/, " ").strip
    end

    alias_method :canonical, :normalize

    def same?(one, two)
      normalize(one) == normalize(two)
    end

    ##
    # Build an identity from an arbitrary identity specification.
    #
    # The specification may be:
    # * nil - use +address+
    # * a Symbol - call that method on the record (or on the address)
    # * an Array of Symbols - join those methods on the record
    # * a Proc/lambda - call it with the record (and the address, if accepted)
    # * anything else - convert it to a string
    def resolve(object, address, specification = nil)
      value =
        case specification
        when nil
          address
        when Symbol, String
          if object && object.respond_to?(specification)
            object.__send__(specification)
          elsif address.respond_to?(specification)
            address.__send__(specification)
          else
            specification
          end
        when Array
          if object
            specification.map { |part| object.__send__(part) }.join(" ")
          else
            specification.join(" ")
          end
        else
          if specification.respond_to?(:call)
            call_identity_proc(specification, object, address)
          else
            specification
          end
        end
      normalize(value)
    end

    def call_identity_proc(callable, object, address)
      arity = callable.arity
      if arity == 0
        callable.call
      elsif arity == 1
        target = object || address
        begin
          callable.call(target)
        rescue NoMethodError
          raise if target.equal?(address)
          callable.call(address)
        end
      else
        callable.call(object, address)
      end
    end
    private_class_method :call_identity_proc
  end
end
