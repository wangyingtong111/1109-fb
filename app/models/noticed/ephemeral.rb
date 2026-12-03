module Noticed
  class Ephemeral
    include ActiveModel::Model
    include ActiveModel::Attributes
    include Noticed::Deliverable
    include Noticed::Translation
    include Rails.application.routes.url_helpers

    attribute :params, default: {}

    class Notification
      include ActiveModel::Model
      include ActiveModel::Attributes
      include Noticed::Translation
      include Rails.application.routes.url_helpers

      attribute :recipient
      attribute :event

      delegate :params, :record, to: :event

      def recipient_sources
        event.recipient_sources_for(recipient)
      end
      alias_method :sources, :recipient_sources

      def delivery_channels
        event.delivery_channels_for(recipient)
      end
      alias_method :channels, :delivery_channels

      def self.new_with_params(recipient, params)
        instance = new(recipient: recipient)
        instance.event = module_parent.new(params: params)
        instance
      end
    end

    # Dynamically define Notification on each Ephemeral Notifier, inheriting from the parent Notifier's Notification
    def self.inherited(notifier)
      super
      notifier.const_set :Notification, Class.new(const_defined?(:Notification, false) ? const_get(:Notification, false) : Noticed::Ephemeral::Notification)
    end

    def self.notification_methods(&block)
      const_get(:Notification, false).class_eval(&block)
    end

    # EphemeralNotifier.with(message: "test").deliver(User.all, wait: 5.minutes)
    def deliver(recipients = nil, normalize_recipients: nil, normalize: nil, deduplicate: nil,
      dedupe: nil, unique: nil, recipient_plan: nil, plan: nil, sources: nil, preview: false, **options)
      recipients ||= evaluate_recipients

      normalization = [normalize_recipients, normalize, deduplicate, dedupe, unique].compact.first
      normalization_options = normalization.is_a?(Hash) ? normalization : {}
      explicit = preview ? true : (normalization.is_a?(Hash) ? true : normalization)
      plan = build_recipient_plan(recipient_plan || plan || sources || recipients,
        explicit: explicit, preview: preview, **normalization_options)
      return plan if preview && plan

      entries = plan ? plan.publish.final : Array.wrap(recipients)
      members = entries.map { |entry| entry.respond_to?(:recipient) ? entry.recipient : entry }

      validate!

      bulk_delivery_methods.each_value do |deliver_by|
        deliver_by.ephemeral_perform_later(self.class.name, members, params, options, context: self) if deliver_by.perform?(self)
      end

      members.each do |recipient|
        notification = self.class::Notification.new(recipient: recipient, event: self)
        channels = plan&.channels_for(recipient)

        delivery_methods.each_value do |deliver_by|
          next unless channels.nil? || channels.any? { |channel| channel.to_s == deliver_by.name.to_s }

          deliver_by.ephemeral_perform_later(self.class.name, recipient, params, options, context: notification) if deliver_by.perform?(notification)
        end
      end

      @recipient_plan = plan
      self
    end

    def recipient_sources_for(recipient)
      @recipient_plan ? @recipient_plan.sources_for(recipient) : []
    end

    def delivery_channels_for(recipient)
      @recipient_plan&.channels_for(recipient)
    end

    def record
      params[:record]
    end
  end
end

ActiveSupport.run_load_hooks :noticed_ephemeral, Noticed::Ephemeral
