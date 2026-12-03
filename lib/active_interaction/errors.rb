# frozen_string_literal: true

module ActiveInteraction
  # An extension that provides the ability to merge other errors into itself.
  class Errors < ActiveModel::Errors
    attr_accessor :backtrace

    # Merge other errors into this one.
    #
    # @param other [Errors]
    # @param map [Hash{Symbol, String => Symbol, String}, nil] An optional
    #   mapping of attribute names on `other` to attribute paths on the
    #   caller. Errors on mapped attributes are added to the mapped path
    #   (which may be nested, like `:"external.hours"` or
    #   `:"items[0].hours"`) instead of falling back to `base`. The original
    #   attribute name is kept in the error details under `:from`.
    #
    # @return [Errors]
    def merge!(other, map: nil)
      map = normalize_map(map)

      other.messages.each do |attribute, messages|
        messages.zip(other.details[attribute]) do |message, detail|
          if map.key?(attribute)
            merge_mapped!(map[attribute], attribute, detail, message)
          elsif detailed_error?(detail)
            merge_detail!(attribute, detail, message)
          else
            merge_message!(attribute, detail, message)
          end
        end
      end

      self
    end

    # @private
    def local_attribute(attribute)
      attribute.to_s.sub(/\A([^.\[]*).*\z/, '\1').to_sym
    end

    private

    def attribute?(attribute)
      @base.respond_to?(local_attribute(attribute))
    end

    def detailed_error?(detail)
      detail[:error].is_a?(Symbol)
    end

    # @param map [Hash{Symbol, String => Symbol, String}, nil]
    #
    # @return [Hash{Symbol => Symbol}]
    def normalize_map(map)
      return {} if map.nil?

      map.to_h { |attribute, path| [attribute.to_sym, path.to_sym] }
    end

    # @param attribute [Symbol] The mapped path on the caller.
    # @param source [Symbol] The original attribute on the merged errors.
    # @param detail [Hash]
    # @param message [String]
    def merge_mapped!(attribute, source, detail, message)
      options = detail.dup
      options[:from] = source

      if detailed_error?(detail)
        error = options.delete(:error)

        add(attribute, error, **options, message: message) unless added?(attribute, error, **options)
      else
        options.delete(:error)

        add(attribute, message, **options) unless added?(attribute, message, **options)
      end
    end

    def merge_message!(attribute, detail, message)
      options = detail.dup
      options.delete(:error)

      unless attribute?(attribute)
        message = full_message(attribute, message)
        attribute = :base
      end

      add(attribute, message, **options) unless added?(attribute, message, **options)
    end

    def merge_detail!(attribute, detail, message)
      if attribute?(attribute) || attribute == :base
        options = detail.dup
        error = options.delete(:error)

        add(attribute, error, **options, message: message) unless added?(attribute, error, **options)
      else
        merge_message!(attribute, detail, message)
      end
    end
  end
end
