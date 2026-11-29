# frozen_string_literal: true

module Dry
  module Validation
    # Configuration for contracts
    #
    # @see Contract#config
    #
    # @api public
    class Config < Schema::Config
      setting :macros, default: Macros::Container.new, constructor: :dup.to_proc

      # When enabled, rules can derive values via `set_value`. Derived values
      # are visible to subsequent rules, tracked with their provenance and
      # exposed in the result, while the original input remains untouched
      #
      # @api public
      setting :transform_values, default: false

      # @api private
      def dup
        config = super
        config.macros = macros.dup
        config
      end
    end
  end
end
