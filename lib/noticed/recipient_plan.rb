module Noticed
  # Resolves one or more named recipient sources into a single, stable set of
  # recipients. A recipient is identified by [recipient_type, recipient_id],
  # so two different recipient classes with the same integer id remain two
  # distinct entries.
  class RecipientPlan
    include Enumerable

    Entry = Struct.new(:recipient, :recipient_type, :recipient_id, :sources, :channels, keyword_init: true) do
      def recipient
        self[:recipient] ||= load_recipient
      end

      def identity
        RecipientIdentity.new(recipient_type: recipient_type, recipient_id: recipient_id)
      end

      def source_names
        sources
      end

      def to_h
        {
          "recipient_type" => recipient_type,
          "recipient_id" => recipient_id.to_s,
          "sources" => sources,
          "channels" => channels
        }
      end

      def deep_dup
        self.class.new(
          recipient: recipient,
          recipient_type: recipient_type,
          recipient_id: recipient_id,
          sources: sources.dup,
          channels: channels&.dup
        )
      end

      private

      def load_recipient
        recipient_type.constantize.find_by(id: recipient_id)
      rescue StandardError
        nil
      end
    end

    attr_reader :sources, :notifier, :merge

    def initialize(sources, notifier: nil, merge: :union, merge_rule: nil, preview: true)
      @sources = RecipientNormalizer.coerce_sources(sources, notifier: notifier)
      @notifier = notifier
      @merge = (merge_rule || merge).to_sym
      @preview_entries = resolve if preview
      @final_entries = nil
    end

    def self.from(value, **options)
      return value if value.is_a?(self)

      new(value, **options)
    end

    def self.from_h(hash, notifier: nil)
      new([], notifier: notifier, preview: false).tap do |plan|
        plan.send(:load_snapshot, hash)
      end
    end

    def preview
      @preview_entries ||= resolve
    end
    alias_method :preview_entries, :preview

    def entries
      resolve
    end
    alias_method :recipient_entries, :entries

    def members
      entries.map(&:recipient).compact
    end
    alias_method :recipients, :members

    def each(&block)
      entries.each(&block)
    end

    def publish
      @final_entries = resolve
      self
    end
    alias_method :refresh, :publish

    def final
      publish unless published?
      @final_entries
    end
    alias_method :readback, :final
    alias_method :published_entries, :final
    alias_method :receipt, :final

    def published?
      !@final_entries.nil?
    end

    def count
      final.size
    end
    alias_method :size, :count

    def sources_for(recipient)
      entry_for(recipient)&.sources || []
    end

    def source_names
      sources.map(&:name)
    end
    alias_method :recipient_sources, :source_names

    def source(name)
      sources.find { |source| source.name == name.to_s }
    end

    def channels_for(recipient)
      entry_for(recipient)&.channels
    end

    def entry_for(recipient)
      identity = RecipientIdentity.for(recipient)
      final.find { |entry| entry.identity == identity }
    end

    def explain(source_name)
      name = source_name.to_s
      preview.select { |entry| entry.sources.include?(name) }.map(&:to_h)
    end

    def to_h
      {
        "sources" => sources.map(&:snapshot),
        "preview" => preview.map(&:to_h),
        "final" => (published? ? final.map(&:to_h) : [])
      }
    end

    private

    def load_snapshot(hash)
      @sources = []
      @preview_entries = entries_from_hash(hash["preview"] || hash[:preview])
      final = hash["final"] || hash[:final]
      @final_entries = entries_from_hash(final) unless final.blank?
      self
    end

    def entries_from_hash(entries)
      Array(entries).map do |entry|
        channels = entry["channels"] || entry[:channels]
        channels = Array(channels).map(&:to_sym) unless channels.nil?
        recipient_id = entry["recipient_id"] || entry[:recipient_id]
        recipient_id = recipient_id.to_i if recipient_id.is_a?(String) && recipient_id.match?(/\A\d+\z/)

        Entry.new(
          recipient: nil,
          recipient_type: entry["recipient_type"] || entry[:recipient_type],
          recipient_id: recipient_id,
          sources: Array(entry["sources"] || entry[:sources]),
          channels: channels
        )
      end
    end

    def resolve
      all_channels = available_channels
      entries_by_identity = {}
      policies_by_identity = {}

      sources.each do |source|
        source.members(notifier: notifier).each do |recipient|
          identity = RecipientIdentity.for(recipient)
          entry = entries_by_identity[identity.key] ||= Entry.new(
            recipient: recipient,
            recipient_type: identity.recipient_type,
            recipient_id: identity.recipient_id,
            sources: [],
            channels: nil
          )
          policies = policies_by_identity[identity.key] ||= []
          entry.sources << source.name unless entry.sources.include?(source.name)
          policies << [source, source.channel_policy_for(recipient, notifier: notifier)]
        end
      end

      entries_by_identity.each do |identity_key, entry|
        entry.channels = resolve_source_channels(policies_by_identity[identity_key], entry.recipient, all_channels)
        entry.channels = apply_recipient_channel_rules(entry, all_channels)
        entry.channels = restriction(entry.channels, all_channels)
      end

      entries_by_identity.values
    end

    def available_channels
      return if notifier.nil?
      return notifier.delivery_methods.keys.map(&:to_sym) if notifier.respond_to?(:delivery_methods)

      nil
    end

    def resolve_source_channels(policies, recipient, all_channels)
      accumulated = nil

      policies.each do |source, policy|
        accumulated = case (source.merge || merge)
        when :intersection
          intersect_policies(accumulated, policy)
        when :first
          accumulated || policy
        when :last
          policy
        else
          union_policies(accumulated, policy)
        end
      end

      accumulated&.resolve(all_channels)
    end

    def union_policies(left, right)
      return right if left.nil?
      return RecipientSource::ChannelPolicy.new(included: nil) if left.all? || right.all?

      left_channels = left.included - left.excluded
      right_channels = right.included - right.excluded
      RecipientSource::ChannelPolicy.new(included: (left_channels + right_channels).uniq)
    end

    def intersect_policies(left, right)
      return right if left.nil?

      if left.all? && right.all?
        RecipientSource::ChannelPolicy.new(included: nil, excluded: (left.excluded + right.excluded).uniq)
      elsif left.all?
        RecipientSource::ChannelPolicy.new(included: right.included - right.excluded - left.excluded)
      elsif right.all?
        RecipientSource::ChannelPolicy.new(included: left.included - left.excluded - right.excluded)
      else
        left_channels = left.included - left.excluded
        right_channels = right.included - right.excluded
        RecipientSource::ChannelPolicy.new(included: left_channels & right_channels)
      end
    end

    def apply_recipient_channel_rules(entry, all_channels)
      rule = recipient_channel_rule(entry.recipient)
      return entry.channels if rule.nil?
      rule = resolve_rule_hash(rule, entry.recipient)

      selected = restriction(rule, all_channels)
      return selected if entry.channels.nil?
      return nil if selected.nil?

      entry.channels & selected
    end

    def resolve_rule_hash(value, recipient)
      return value unless value.is_a?(Hash)
      return if recipient.nil?

      candidates = [
        recipient.class,
        recipient.class.name,
        recipient.class.name&.to_sym,
        :default,
        "default",
        :all,
        "all"
      ]
      if recipient.respond_to?(:base_class)
        candidates << recipient.base_class
        candidates << recipient.base_class.name
        candidates << recipient.base_class.name.to_sym
      end

      key = candidates.find { |candidate| value.key?(candidate) }
      key ? value[key] : []
    end

    def recipient_channel_rule(recipient)
      if notifier&.respond_to?(:recipient_channels_for, true)
        notifier.send(:recipient_channels_for, recipient)
      elsif custom_delivery_channels_hook?
        notifier.send(:delivery_channels_for, recipient)
      elsif recipient.respond_to?(:noticed_delivery_channels)
        recipient.noticed_delivery_channels
      elsif recipient.respond_to?(:noticed_channels)
        recipient.noticed_channels
      elsif recipient.class.respond_to?(:noticed_delivery_channels)
        recipient.class.noticed_delivery_channels(recipient)
      elsif recipient.class.respond_to?(:noticed_channels)
        recipient.class.noticed_channels(recipient)
      end
    end

    def custom_delivery_channels_hook?
      return false unless notifier&.respond_to?(:delivery_channels_for, true)

      owner = notifier.method(:delivery_channels_for).owner
      owner != Noticed::Deliverable && !(defined?(Noticed::Ephemeral) && owner == Noticed::Ephemeral)
    end

    def restriction(channels, all_channels)
      return channels if all_channels.nil?
      return if channels.nil?

      channels & all_channels
    end
  end
end
