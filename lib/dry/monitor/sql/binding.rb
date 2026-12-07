# frozen_string_literal: true

module Dry
  module Monitor
    module SQL
      class Binding
        attr_reader :number, :notifications, :state

        def initialize(number, notifications, &callback)
          @number = number
          @notifications = notifications
          @callback = callback
          @state = :pending
        end

        def callback
          @callback
        end

        def activate
          @state = :active
          self
        end

        def close
          @state = :closed
          self
        end

        def fail
          @state = :failed
          self
        end

        def active?
          @state.equal?(:active)
        end

        def source
          notifications.id
        end

        def label
          "binding-#{number}(#{source})"
        end
      end
    end
  end
end
