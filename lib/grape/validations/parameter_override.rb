# frozen_string_literal: true

module Grape
  module Validations
    # One parameter declaration that replaces an earlier declaration of the
    # same parameter path in the current scope. The declaration's validators,
    # declared-param entries and documentation are kept together so readers can
    # hide the earlier declaration without touching the scope it came from.
    ParameterOverride = Data.define(:target, :validators, :declared_params, :documentation) do
      def self.documentation_key(path)
        path = Array(path)
        path.drop(1).reduce(path.first.to_s) { |key, part| "#{key}[#{part}]" }
      end
    end
  end
end
