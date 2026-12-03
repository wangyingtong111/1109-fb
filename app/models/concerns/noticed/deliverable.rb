module Noticed
  module Deliverable
    extend ActiveSupport::Concern

    included do
      class_attribute :bulk_delivery_methods, instance_writer: false, default: {}
      class_attribute :delivery_methods, instance_writer: false, default: {}
      class_attribute :required_param_names, instance_writer: false, default: []
      class_attribute :_recipients, instance_writer: false
      class_attribute :recipient_normalization, instance_writer: false, default: nil
      class_attribute :recipient_normalization_options, instance_writer: false, default: {}
    end

    RECIPIENT_PLAN_PARAM_KEY = "noticed_recipient_plan"

    class_methods do
      def inherited(base)
        base.bulk_delivery_methods = bulk_delivery_methods.dup
        base.delivery_methods = delivery_methods.dup
        base.required_param_names = required_param_names.dup
        super
      end

      def bulk_deliver_by(name, options = {})
        raise ArgumentError, "#{name} has already been used for this Notifier." if bulk_delivery_methods.has_key?(name)

        config = ActiveSupport::OrderedOptions.new.merge(options)
        yield config if block_given?
        bulk_delivery_methods[name] = DeliverBy.new(name, config, bulk: true)
      end

      def deliver_by(name, options = {})
        raise ArgumentError, "#{name} has already been used for this Notifier." if delivery_methods.has_key?(name)

        if name == :database
          Noticed.deprecator.warn <<-WARNING.squish
            The :database delivery method has been deprecated and does nothing. Notifiers automatically save to the database now.
          WARNING
          return
        end

        config = ActiveSupport::OrderedOptions.new.merge(options)
        yield config if block_given?
        delivery_methods[name] = DeliverBy.new(name, config)
      end

      def recipients(option = nil, &block)
        self._recipients = block || option
      end

      # Opt a notifier into source-aware recipient normalization.
      #
      #   normalize_recipients true
      #   normalize_recipients -> { params[:staff], params[:desk] }
      def normalize_recipients(value = true, **options, &block)
        self.recipient_normalization = block || value
        self.recipient_normalization_options = options
      end

      def required_params(*names)
        required_param_names.concat names
      end
      alias_method :required_param, :required_params

      def params(*names)
        Noticed.deprecator.warn <<-WARNING.squish
          `params` is deprecated and has been renamed to `required_params`
        WARNING
        required_params(*names)
      end

      def param(*names)
        Noticed.deprecator.warn <<-WARNING.squish
          `param :name` is deprecated and has been renamed to `required_param :name`
        WARNING
        required_params(*names)
      end

      def with(params)
        if self < Ephemeral
          new(params: params)
        else
          new(params: params.except(:record), record: params[:record])
        end
      end

      def deliver(recipients = nil, **options)
        new.deliver(recipients, **options)
      end

      def deliver_later(...)
        deliver(...)
      end

      def preview(recipients = nil, **options)
        new.preview_recipients(recipients, **options)
      end

      def recipient_plan_for(recipients = nil, **options)
        new.recipient_plan_for(recipients, **options)
      end
    end

    # CommentNotifier.deliver(User.all)
    # CommentNotifier.deliver(User.all, priority: 10)
    # CommentNotifier.deliver(User.all, queue: :low_priority)
    # CommentNotifier.deliver(User.all, wait: 5.minutes)
    # CommentNotifier.deliver(User.all, wait_until: 1.hour.from_now)
    def deliver(recipients = nil, enqueue_job: true, normalize_recipients: nil, normalize: nil,
      deduplicate: nil, dedupe: nil, unique: nil, recipient_plan: nil, plan: nil, sources: nil,
      preview: false, **options)
      recipients ||= evaluate_recipients

      validate!

      normalization = [normalize_recipients, normalize, deduplicate, dedupe, unique].compact.first
      normalization_options = normalization.is_a?(Hash) ? normalization : {}
      explicit = preview ? true : (normalization.is_a?(Hash) ? true : normalization)
      plan = build_recipient_plan(recipient_plan || plan || sources || recipients,
        explicit: explicit, preview: preview, **normalization_options)

      return plan if preview && plan

      transaction do
        recipients_attributes = if plan
          normalized_recipient_attributes(plan)
        else
          Array.wrap(recipients).map { |recipient| recipient_attributes_for(recipient) }
        end

        self.notifications_count = if plan
          persisted? ? notifications.count + recipients_attributes.size : plan.count
        else
          recipients_attributes.size
        end
        self.params = params.merge(RECIPIENT_PLAN_PARAM_KEY => plan.to_h) if plan
        save!

        notifications.insert_all!(recipients_attributes, record_timestamps: true) if recipients_attributes.any?
      end

      @recipient_plan = plan

      # Enqueue delivery job
      EventJob.set(options).perform_later(self) if enqueue_job

      self
    end

    def deliver_later(...)
      deliver(...)
    end

    def evaluate_recipients
      return unless _recipients

      if _recipients.respond_to?(:call, true)
        instance_exec(&_recipients)
      else
        send(_recipients)
      end
    end

    # Build a previewable plan without persisting anything.
    def recipient_plan_for(recipients = nil, sources: nil, **options)
      evaluate_recipients if recipients.nil? && sources.nil?

      build_recipient_plan(sources || recipients || evaluate_recipients, explicit: true, **options)
    end
    alias_method :preview_recipients, :recipient_plan_for
    alias_method :preview, :recipient_plan_for

    def normalize_recipients(recipients = nil, sources: nil, **options)
      recipient_plan_for(recipients, sources: sources, **options)
    end

    def recipient_plan
      @recipient_plan || (recipient_plan_data && RecipientPlan.from_h(recipient_plan_data, notifier: self))
    end
    alias_method :delivery_plan, :recipient_plan

    # Re-resolve a live plan immediately before scheduling. A plan restored
    # from the database has no live source objects, so its confirmed snapshot
    # is used as-is.
    def refresh_recipient_plan
      plan = recipient_plan
      return unless plan
      return plan unless plan.sources.any?

      plan.publish
      self.params = params.merge(RECIPIENT_PLAN_PARAM_KEY => plan.to_h)
      self.notifications_count = notifications.count if persisted?
      save! if persisted?
      plan
    end

    def recipient_plan_data
      plan_data = params[RECIPIENT_PLAN_PARAM_KEY] || params[RECIPIENT_PLAN_PARAM_KEY.to_sym]
      return unless plan_data

      plan_data.respond_to?(:with_indifferent_access) ? plan_data.with_indifferent_access : plan_data
    end

    def recipient_plan_preview
      data = recipient_plan_data
      data ? data.fetch("preview", []) : []
    end
    alias_method :preview_plan, :recipient_plan_preview

    def recipient_plan_final
      data = recipient_plan_data
      data ? data.fetch("final", []) : []
    end
    alias_method :final_plan, :recipient_plan_final

    def recipient_sources
      recipient_plan_data&.fetch("sources", []) || []
    end

    def recipient_entry_for(recipient)
      return unless recipient_plan_data

      identity = recipient_identity_for(recipient)
      recipient_plan_final.find do |entry|
        entry["recipient_type"].to_s == identity.recipient_type &&
          entry["recipient_id"].to_s == identity.recipient_id.to_s
      end
    end

    def recipient_sources_for(recipient)
      recipient_entry_for(recipient)&.fetch("sources", []) || []
    end

    def delivery_channels_for(recipient)
      return unless recipient_plan_data

      entry = recipient_entry_for(recipient)
      entry ? entry.fetch("channels", nil) : []
    end

    def scheduled_channels_for(recipient)
      identity = recipient_identity_for(recipient).to_s
      receipt = delivery_receipts[identity]
      return Array(receipt).map(&:to_sym) if receipt

      delivery_channels_for(recipient)
    end

    def delivery_receipts
      receipts = params["noticed_delivery_receipts"] || params[:noticed_delivery_receipts]
      return {} unless receipts

      receipts.to_h
    end

    def delivery_readback
      plan = recipient_plan
      return unless plan

      plan.final.map do |entry|
        receipt = delivery_receipts[entry.identity.to_s]
        {
          "recipient_type" => entry.recipient_type,
          "recipient_id" => entry.recipient_id.to_s,
          "sources" => entry.sources,
          "channels" => receipt ? Array(receipt).map(&:to_sym) : entry.channels
        }
      end
    end
    alias_method :readback, :delivery_readback

    def record_delivery_receipts(receipts)
      return if receipts.empty?

      latest = delivery_receipts.merge(receipts.transform_keys do |key|
        key.is_a?(Array) ? "#{key[0]}##{key[1]}" : key.to_s
      end)
      self.params = params.merge("noticed_delivery_receipts" => latest)
      save! if persisted?
      latest
    end

    def recipient_identity_for(recipient)
      actual = if recipient.respond_to?(:recipient) && !recipient.respond_to?(:base_class)
        recipient.recipient
      else
        recipient
      end
      RecipientIdentity.for(actual)
    end

    def recipient_attributes_for(recipient)
      if recipient.is_a?(Array) || (defined?(ActiveRecord::Relation) && recipient.is_a?(ActiveRecord::Relation))
        attributes = Array.wrap(recipient).map { |item| recipient_attributes_for(item) }
        return attributes.uniq { |attribute| [attribute[:recipient_type].to_s, attribute[:recipient_id].to_s] }
      end

      {
        type: "#{self.class.name}::Notification",
        recipient_type: RecipientIdentity.recipient_type_for(recipient),
        recipient_id: recipient.id
      }
    end

    def recipient_attributes_for_all(recipients)
      recipient_attributes_for(Array.wrap(recipients))
    end
    alias_method :recipient_attributes_for_many, :recipient_attributes_for_all

    def recipient_normalization_enabled?
      value = recipient_normalization
      value = Noticed.recipient_normalization if value.nil?
      value.respond_to?(:call) ? instance_exec(&value) : value
    end

    def build_recipient_plan(input, explicit: nil, preview: true, **options)
      return input if input.is_a?(RecipientPlan)

      normalize = explicit.nil? ? (recipient_normalization_enabled? || source_input?(input)) : !!explicit
      return unless normalize

      RecipientPlan.from(input, notifier: self, preview: preview,
        **recipient_normalization_options.merge(options))
    end

    def source_input?(input)
      case input
      when RecipientPlan, RecipientSource, Hash
        true
      when Array
        !input.empty? && input.all? { |item| source_like_item?(item) }
      else
        input.respond_to?(:recipient_sources) || input.respond_to?(:sources)
      end
    end

    def source_like_item?(item)
      item.is_a?(RecipientSource) || item.is_a?(Array) || item.is_a?(Hash) ||
        (defined?(ActiveRecord::Relation) && item.is_a?(ActiveRecord::Relation))
    end

    def normalized_recipient_attributes(plan)
      attributes = plan.publish.final.map { |entry| recipient_attributes_for(entry.recipient) }
      attributes = deduplicate_recipient_attributes(attributes)

      return attributes unless persisted? && notifications.exists?

      existing = notifications.pluck(:recipient_type, :recipient_id)
        .map { |type, id| [type.to_s, id.to_s] }
      attributes.reject do |attribute|
        existing.include?([attribute[:recipient_type].to_s, attribute[:recipient_id].to_s])
      end
    end

    def deduplicate_recipient_attributes(attributes)
      attributes.uniq do |attribute|
        [attribute[:recipient_type].to_s, attribute[:recipient_id].to_s]
      end
    end

    def validate!
      validate_params!
      validate_delivery_methods!
    end

    def validate_params!
      required_param_names.each do |param_name|
        raise ValidationError, "Param `#{param_name}` is required for #{self.class.name}." unless params.has_key?(param_name)
      end
    end

    def validate_delivery_methods!
      bulk_delivery_methods.values.each(&:validate!)
      delivery_methods.values.each(&:validate!)
    end

    # If a GlobalID record in params is no longer found, the params will default with a noticed_error key
    def deserialize_error?
      !!params[:noticed_error]
    end
  end
end
