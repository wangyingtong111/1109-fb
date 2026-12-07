# frozen_string_literal: true

module Dry
  module Monitor
    module SQL
      class Record
        attr_reader :time, :name, :query, :message, :binding

        def initialize(time:, name:, query:, message:, binding:)
          @time = time
          @name = name
          @query = query
          @message = message
          @binding = binding
        end

        def source
          binding.source
        end

        def binding_label
          binding.label
        end
      end
    end
  end
end
