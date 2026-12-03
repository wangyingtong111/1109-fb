module Noticed
  # A named list of recipients and the delivery channels that list may use.
  #
  # Sources are deliberately lazy. A membership callable is evaluated every
  # time a plan is resolved, so a recipient removed from one list does not
  # erase another list that still recommends them.
  class RecipientSource
    include Enumerable

    attr_reader :name, :channels, :except_channels, :merge

    def initialize(source_name = nil, source_members = nil, name: nil, source: nil, recipients: nil, members: nil,
      channels: nil, allowed_channels: nil, only: nil, except: nil, exclude: nil, without: nil,
      except_channels: nil, exclude_channels: nil, without_channels: nil, merge: nil, &block)
      @name = (name || source || source_name)&.to_s
      @provider = block || members || recipients || source_members
      @channels = channels || allowed_channels || only
      @except_channels = except || exclude || without || except_channels || exclude_channels || without_channels
      @merge = merge&.to_sym
    end

    def members(notifier: nil)
      value = evaluate_provider(@provider, notifier)
      Array.wrap(value).compact
    end
    alias_method :recipients, :members
    alias_method :source, :name
    alias_method :source_name, :name

    def each(&block)
      members.each(&block)
    end

    def include?(recipient)
      identity = RecipientIdentity.for(recipient)
      members.any? { |member| RecipientIdentity.for(member) == identity }
    end

    def channel_policy_for(recipient = nil, notifier: nil)
      included = evaluate(@channels, recipient, notifier)
      excluded = evaluate(@except_channels, recipient, notifier)
      included = resolve_channel_hash(included, recipient)
      excluded = resolve_channel_hash(excluded, recipient)
      ChannelPolicy.new(included: normalize_channel_list(included), excluded: normalize_channel_list(excluded))
    end

    def channels_for(recipient = nil, notifier: nil, all_channels: nil)
      channel_policy_for(recipient, notifier: notifier).resolve(all_channels)
    end

    def snapshot
      {
        "name" => name,
        "members" => members.map { |recipient| identity_snapshot(recipient) },
        "channels" => snapshot_channels(@channels),
        "except" => snapshot_channels(@except_channels),
        "merge" => merge
      }
    end
    alias_method :to_h, :snapshot

    private

    def evaluate(value, recipient, notifier)
      if value.respond_to?(:call)
        call_with_context(value, recipient, notifier)
      elsif value.is_a?(Symbol) && notifier&.respond_to?(value, true)
        method = notifier.method(value)
        method.arity == 1 ? method.call(recipient) : method.call
      else
        value
      end
    end

    def evaluate_provider(value, notifier)
      if value.respond_to?(:call)
        case value.arity
        when 0
          value.call
        when 1
          value.call(notifier)
        else
          value.call(notifier, self)
        end
      elsif value.is_a?(Symbol) && notifier&.respond_to?(value, true)
        method = notifier.method(value)
        method.arity == 1 ? method.call(self) : method.call
      else
        value
      end
    end

    def call_with_context(callable, recipient, notifier)
      case callable.arity
      when 0
        callable.call
      when 1
        callable.call(recipient)
      else
        callable.call(recipient, notifier)
      end
    end

    def normalize_channel_list(value)
      return nil if value == :all || value == "all"

      case value
      when nil
        nil
      when Hash
        value
      else
        Array.wrap(value).compact.map { |channel| channel.to_sym }
      end
    end

    def snapshot_channels(value)
      return "dynamic" if value.respond_to?(:call)

      if value.is_a?(Hash)
        value.transform_values { |channels| normalize_channel_list(channels) }
      else
        normalize_channel_list(value)
      end
    end

    # A source may key its channel rule by recipient class for applications
    # where staff and service desks use different delivery methods.
    def resolve_channel_hash(value, recipient)
      return value unless value.is_a?(Hash)
      return if recipient.nil?

      candidates = [
        recipient.class,
        recipient.class.name,
        recipient.class.name&.to_sym,
        RecipientIdentity.recipient_type_for(recipient),
        RecipientIdentity.recipient_type_for(recipient).to_sym,
        :default,
        "default",
        :all,
        "all",
        :any,
        "any"
      ]
      if recipient.respond_to?(:base_class)
        candidates << recipient.base_class
        candidates << recipient.base_class.name
        candidates << recipient.base_class.name.to_sym
      end

      key = candidates.find { |candidate| value.key?(candidate) }
      key ? value[key] : []
    end

    def identity_snapshot(recipient)
      identity = RecipientIdentity.for(recipient)
      {"type" => identity.recipient_type, "id" => identity.recipient_id.to_s}
    end

    class ChannelPolicy
      attr_reader :included, :excluded

      def initialize(included: nil, excluded: nil)
        @included = included
        @excluded = exclusions_for(included, excluded)
      end

      def all?
        included.nil?
      end

      def resolve(all_channels)
        base = all? ? all_channels : included
        return if base.nil?

        base = Array.wrap(base).map(&:to_sym)
        base - excluded
      end

      private

      # A hash of recipient type => channels is resolved by RecipientSource
      # before this point. Any remaining hash is treated as "all" so an
      # unrecognised policy never silently drops a channel.
      def exclusions_for(included, excluded)
        return [] if excluded.nil?
        return [] if excluded.is_a?(Hash)

        exclude = Array.wrap(excluded).map(&:to_sym)
        return exclude unless included.is_a?(Hash)

        exclude
      end
    end
  end
end
