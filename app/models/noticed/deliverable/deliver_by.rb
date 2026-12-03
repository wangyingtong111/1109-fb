module Noticed
  module Deliverable
    class DeliverBy
      attr_reader :name, :config, :bulk

      def initialize(name, config, bulk: false)
        @name, @config, @bulk = name, config, bulk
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
        constant.new(name, event_or_notification).set(computed_options(options, event_or_notification))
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

      # Resolves an option for a given context (Event or Notification), returning
      # the value and where it was selected from.
      #
      # Per-recipient selections (a Hash keyed by recipient, optionally nested under
      # a delivery method name) take precedence over the delivery method's config.
      # A +nil+ selection means "deliver immediately" and prevents any fallback to
      # the configured default.
      #
      # Returns [value, source] where source is :options, :recipient, :config, or nil.
      def resolve_option(name, context, options = {})
        if options.key?(name) && !options[name].nil?
          option = options[name]
          if option.is_a?(Hash)
            selected, found = select_per_recipient(option, context)
            return [selected, :recipient] if found
          else
            return [option, :options]
          end
        end

        if config.has_key?(name)
          option = config[name]
          if option.is_a?(Hash)
            selected, found = select_per_recipient(option, context)
            found ? [selected, :config] : [nil, nil]
          else
            [evaluate_option(name, context), :config]
          end
        else
          [nil, nil]
        end
      end

      private

      def computed_options(options, context)
        options = options.dup

        wait, wait_source = resolve_option(:wait, context, options)
        wait_until, wait_until_source = resolve_option(:wait_until, context, options)

        # A per-recipient scheduling selection takes over both wait options, so a
        # configured default can't override a confirmed selection (like "deliver immediately")
        wait_until = nil if wait_source == :recipient && wait_until_source == :config
        wait = nil if wait_until_source == :recipient && wait_source == :config

        {wait: wait, wait_until: wait_until}.each do |name, value|
          if value.nil?
            options.delete(name)
          else
            options[name] = value
          end
        end

        options[:queue] ||= evaluate_option(:queue, context) if config.has_key?(:queue)
        options[:priority] ||= evaluate_option(:priority, context) if config.has_key?(:priority)
        options
      end

      # Looks up per-recipient and per-delivery-method selections in a Hash.
      # Returns [value, true] when a selection applies (a nil value means deliver
      # immediately), or [nil, false] when the Hash has no selection for the context.
      def select_per_recipient(selections, context)
        [name, name.to_s].uniq.each do |key|
          next unless selections.key?(key)
          scoped = selections[key]
          if scoped.is_a?(Hash)
            selected, found = recipient_lookup(scoped, context)
            return [selected, true] if found
          else
            return [scoped, true]
          end
        end

        recipient_lookup(selections, context)
      end

      def recipient_lookup(selections, context)
        return [nil, false] unless context.respond_to?(:recipient)

        recipient = context.recipient
        return [nil, false] if recipient.nil?

        if recipient.respond_to?(:to_gid_param)
          gid = recipient.to_gid_param
          return [selections[gid], true] if selections.key?(gid)
        end

        return [selections[recipient], true] if selections.key?(recipient)

        [nil, false]
      end
    end
  end
end
