module Noticed
  class RecipientNormalizer
    SPEC_KEYS = %i[members recipients channels allowed_channels only except exclude without
      except_channels exclude_channels without_channels merge merge_rule name source].freeze

    def self.identity(recipient)
      RecipientIdentity.for(recipient)
    end

    def self.normalize(recipients, **options)
      RecipientPlan.from(recipients, **options)
    end
    class << self
      alias_method :call, :normalize
    end

    def self.coerce_sources(input, notifier: nil)
      case input
      when RecipientPlan
        input.sources
      when RecipientSource
        [input]
      when Hash
        coerce_hash(input, notifier: notifier)
      when Array
        coerce_array(input, notifier: notifier)
      else
        coerce_object(input, notifier: notifier)
      end
    end

    def normalize(recipients, **options)
      self.class.normalize(recipients, **options)
    end
    alias_method :call, :normalize

    def self.coerce_hash(hash, notifier: nil)
      if source_spec?(hash)
        [source_from_spec(hash, notifier: notifier)]
      else
        hash.map do |name, value|
          case value
          when RecipientSource
            value.name ? value : RecipientSource.new(name, value.members, channels: value.channels,
              except: value.except_channels, merge: value.merge)
          when Hash
            source_from_spec(value, name: name, notifier: notifier)
          else
            RecipientSource.new(name, value)
          end
        end
      end
    end

    def self.coerce_array(input, notifier: nil)
      if input.all? { |item| item.is_a?(RecipientSource) }
        input
      elsif input.all? { |item| item.is_a?(Hash) && source_spec?(item) }
        input.map { |item| source_from_spec(item, notifier: notifier) }
      elsif input.all? { |item| named_source_item?(item) }
        input.map { |name, members| RecipientSource.new(name, members) }
      elsif input.all? { |item| item.is_a?(Array) || relation?(item) }
        input.map.with_index { |members, index| RecipientSource.new("source_#{index + 1}", members) }
      else
        [RecipientSource.new("default", input)]
      end
    end

    def self.coerce_object(input, notifier: nil)
      if input.respond_to?(:recipient_sources)
        coerce_sources(input.recipient_sources, notifier: notifier)
      elsif input.respond_to?(:sources)
        coerce_sources(input.sources, notifier: notifier)
      else
        [RecipientSource.new("default", input)]
      end
    end

    def self.source_spec?(hash)
      hash.keys.any? { |key| key.respond_to?(:to_sym) && SPEC_KEYS.include?(key.to_sym) }
    end

    def self.source_from_spec(spec, name: nil, notifier: nil)
      spec = spec.symbolize_keys
      source_name = spec[:name] || spec[:source] || name || "default"
      provider = spec[:members] || spec[:recipients]
      provider = notifier.send(provider) if provider.is_a?(Symbol) && notifier&.respond_to?(provider, true)
      RecipientSource.new(
        source_name,
        provider,
        channels: spec[:channels] || spec[:allowed_channels] || spec[:only],
        except: spec[:except] || spec[:exclude] || spec[:without] ||
          spec[:except_channels] || spec[:exclude_channels] || spec[:without_channels],
        merge: spec[:merge] || spec[:merge_rule]
      )
    end

    def self.relation?(value)
      defined?(ActiveRecord::Relation) && value.is_a?(ActiveRecord::Relation)
    end

    def self.named_source_item?(item)
      item.is_a?(Array) && item.length == 2 && (item.first.is_a?(String) || item.first.is_a?(Symbol))
    end
  end

  RecipientNormalization = RecipientNormalizer
end
