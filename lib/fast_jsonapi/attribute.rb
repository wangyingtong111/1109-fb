require 'fast_jsonapi/scalar'

module FastJsonapi
  class Attribute < Scalar
    attr_reader :name

    def initialize(key:, method:, options: {})
      super
      @name = options[:name] || method
      @key_explicit = options[:key_explicit] || false
    end

    def key_explicit?
      @key_explicit
    end

    def with_key(new_key)
      self.class.new(
        key: new_key,
        method: method,
        options: {
          if: conditional_proc,
          name: name,
          key_explicit: key_explicit?
        }
      )
    end
  end
end
