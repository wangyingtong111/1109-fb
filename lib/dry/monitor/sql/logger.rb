# frozen_string_literal: true

require "dry/monitor/sql/binding"
require "dry/monitor/sql/record"

module Dry
  module Monitor
    Notifications.register_event(:sql)

    module SQL
      class Logger
        extend Dry::Core::Extensions
        extend Dry::Configurable

        # rubocop:disable Lint/ConstantDefinitionInBlock
        register_extension(:default_colorizer) do
          require "dry/monitor/sql/colorizers/default"

          module DefaultColorizer
            def colorizer
              @colorizer ||= Colorizers::Default.new(config.theme)
            end
          end

          Logger.include(DefaultColorizer)
        end

        register_extension(:rouge_colorizer) do
          require "dry/monitor/sql/colorizers/rouge"

          module RougeColorizer
            def colorizer
              @colorizer ||= Colorizers::Rouge.new(config.theme)
            end
          end

          Logger.include(RougeColorizer)
        end
        # rubocop:enable Lint/ConstantDefinitionInBlock

        setting :theme
        setting :message_template, default: %(  Loaded %s in %sms %s)

        attr_reader :config, :logger, :template, :bindings, :records

        load_extensions(:default_colorizer)

        def initialize(logger, config = self.class.config)
          @logger = logger
          @config = config
          @template = config.message_template
          @bindings = []
          @records = []
          @binding_count = 0
        end

        # Subscribe to SQL notifications coming from the given publisher.
        #
        # Re-subscribing to the currently active publisher is a no-op, so
        # repeated initialization hooks do not register duplicate listeners.
        # When registration raises, the previously active binding keeps serving
        # events and the failed attempt is never promoted.
        #
        # @return [Dry::Monitor::SQL::Binding]
        def subscribe(notifications)
          binding = current_binding

          return binding if binding && binding.notifications.equal?(notifications)

          binding = build_binding(notifications)

          begin
            notifications.subscribe(:sql, &binding.callback)
          rescue StandardError => error
            binding.fail
            raise error
          end

          current_binding&.close
          binding.activate
          binding
        end

        # Remove the currently active binding from its publisher.
        #
        # Only this logger's own listener is detached, so independent
        # subscriptions installed on the same publisher keep their lifecycle.
        #
        # @return [Dry::Monitor::SQL::Binding, nil]
        def unsubscribe
          binding = current_binding
          return if binding.nil?

          detach(binding)
          binding.close
          binding
        end

        def current_binding
          @bindings.find(&:active?)
        end

        def subscribed?(notifications = nil)
          binding = current_binding
          return !binding.nil? if notifications.nil?

          !binding.nil? && binding.notifications.equal?(notifications)
        end

        def log_query(time:, name:, query:)
          binding = current_binding
          return if binding.nil?

          write_query(binding, time: time, name: name, query: query)
        end

        private

        def write_query(binding, time:, name:, query:)
          return if binding.nil?

          message = template % [name.inspect, time, colorizer.call(query)]
          logger.info message
          @records << Record.new(
            time: time,
            name: name,
            query: query,
            message: message,
            binding: binding
          )
          message
        end

        def build_binding(notifications)
          @binding_count += 1
          binding = Binding.new(@binding_count, notifications) do |params|
            deliver(binding, params)
          end
          @bindings << binding
          binding
        end

        def deliver(binding, params)
          write_query(binding, **params) if binding.active?
        end

        def detach(binding)
          notifications = binding.notifications
          return unless notifications.respond_to?(:unsubscribe)

          notifications.unsubscribe(binding.callback)
        rescue StandardError
          nil
        end
      end
    end
  end
end
