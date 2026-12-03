require_relative "config"

module Noticed
  module Deliverable
    class DeliverBy
      attr_reader :name, :config, :bulk, :parent
      attr_accessor :declared_by

      def initialize(name, config = {}, bulk: false, parent: nil, owner: nil, declared_by: nil)
        @name, @bulk = name, bulk
        @parent = parent
        @declared_by = declared_by || owner
        @config = if config.is_a?(Config)
          config
        else
          Config.new(config, parent: parent&.config, owner: owner)
        end
      end

      def inherited_for(owner)
        self.class.new(name, {}, bulk: bulk, parent: self, owner: owner, declared_by: declared_by)
      end

      def redeclare!(owner, options = {})
        config.merge!(options)
        yield config if block_given?
        self.declared_by = owner
        self
      end

      def owner
        config.owner
      end

      def overridden?(*key)
        config.overridden?(*key)
      end

      def overridden_keys
        config.overridden_keys
      end

      def overridden_paths
        config.overridden_paths
      end

      def cleared?(*key)
        config.cleared?(*key)
      end

      def cleared_paths
        config.cleared_paths
      end

      def cleared_keys
        config.cleared_keys
      end

      def local_keys
        config.local_keys
      end

      def inherited_keys
        config.inherited_keys
      end

      def source(*key)
        config.source(*key)
      end

      def source_type(*key)
        config.source_type(*key)
      end

      def source_class(*key)
        config.source_class(*key)
      end

      def sources
        config.sources
      end

      def overrides
        config.overrides
      end

      def effective_config
        config.to_h
      end

      def snapshot
        config.snapshot
      end

      def constant
        namespace = bulk ? "Noticed::BulkDeliveryMethods" : "Noticed::DeliveryMethods"
        config.fetch(:class, [namespace, name.to_s.camelize].join("::")).constantize
      end

      def validate!
        constant.required_option_names.each do |option|
          raise ValidationError, "option `#{option}` must be set for `deliver_by :#{name}`" if config[option].nil?
        end
      end

      # Builds the delivery job without enqueuing it, so jobs can be enqueued in bulk
      def job(event_or_notification, options = {})
        delivery = constant.new(name, event_or_notification).set(computed_options(options, event_or_notification))
        delivery.noticed_config_snapshot = snapshot if delivery.respond_to?(:noticed_config_snapshot=)
        delivery
      end

      def perform_later(event_or_notification, options = {})
        job(event_or_notification, options).enqueue
      end

      # Ephemeral notifiers aren't persisted, so the notifier name, recipient(s), and params are passed to the job instead.
      # Options like `wait` are evaluated against `context` (the ephemeral Event or Notification), matching the persisted path.
      def ephemeral_perform_later(notifier, recipient, params, options, context:)
        constant.set(computed_options(options, context))
          .perform_later(name, "#{notifier}::Notification", recipient: recipient, params: params)
      end

      def evaluate_option(name, context)
        option = config[name]

        if option.respond_to?(:call)
          context.instance_exec(&option)
        elsif option.is_a?(Symbol) && context.respond_to?(option, true)
          context.send(option)
        else
          option
        end
      end

      def perform?(notification)
        return true unless config.key?(:before_enqueue)

        perform = false
        catch(:abort) {
          evaluate_option(:before_enqueue, notification)
          perform = true
        }
        perform
      end

      private

      def computed_options(options, context)
        options = options.dup
        options[:wait] ||= evaluate_option(:wait, context) if config.has_key?(:wait)
        options[:wait_until] ||= evaluate_option(:wait_until, context) if config.has_key?(:wait_until)
        options[:queue] ||= evaluate_option(:queue, context) if config.has_key?(:queue)
        options[:priority] ||= evaluate_option(:priority, context) if config.has_key?(:priority)
        options
      end
    end
  end
end
