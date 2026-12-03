require 'representable'
require 'representable/hash/binding'
require 'representable/hash/envelope'

module Representable
  # The generic representer. Brings #to_hash and #from_hash to your object.
  # If you plan to write your own representer for a new media type, try to use this module (e.g., check how JSON reuses Hash's internal
  # architecture).
  module Hash
    autoload :Collection, 'representable/hash/collection'
    autoload :AllowSymbols, 'representable/hash/allow_symbols'

    def self.included(base)
      base.class_eval do
        include Representable # either in Hero or HeroRepresentation.
        extend ClassMethods
        register_feature Representable::Hash
      end
    end

    module ClassMethods
      def format_engine
        Representable::Hash
      end

      def collection_representer_class
        Collection
      end
    end

    attr_reader :envelope_context

    def from_hash(data, options={}, binding_builder=Binding)
      context = read_envelope_context(data, options)
      parse_data = context ? context.content : data
      parse_data = filter_wrap(parse_data, options) if filter_legacy_wrap?(context)

      @envelope_context = context
      update_properties_from(parse_data, options, binding_builder)
    end

    def to_hash(options={}, binding_builder=Binding)
      hash = create_representation_with({}, options, binding_builder)

      return hash if options[:wrap] == false
      return hash if options[:protocol] == :legacy || options[:envelope] == false

      envelope_hash = write_envelope_hash(hash, options)
      return envelope_hash if envelope_hash
      return hash unless (wrap = options[:wrap] || representation_wrap(options))

      {wrap => hash}
    end

    alias_method :render, :to_hash
    alias_method :parse, :from_hash

  private
    def read_envelope_context(data, options)
      return nil if options[:protocol] == :legacy || options[:envelope] == false

      if options[:envelope]
        return Envelope.new(options[:envelope]).read(data)
      end

      class_envelope = representable_attrs.respond_to?(:envelope) ? representable_attrs.envelope : nil
      if class_envelope
        protocol = class_envelope.is_a?(Envelope) ? class_envelope : Envelope.new(class_envelope)
        return protocol.read(data)
      end

      Envelope.detect(data, representable_attrs)
    end

    def filter_legacy_wrap?(context)
      context.nil? || context.legacy?
    end

    def write_envelope_hash(hash, options)
      if options[:envelope] && options[:envelope] != true
        return Envelope.new(options[:envelope]).render(hash, @envelope_context)
      end

      if options[:protocol] == :v2 && options[:envelope].nil?
        return Envelope.new(key: Envelope::DEFAULT_KEY, version: 2).render(hash, @envelope_context)
      end

      return if options[:wrap]
      return @envelope_context.document(hash) if @envelope_context&.versioned? && options[:envelope].nil?

      class_envelope = representable_attrs.respond_to?(:envelope) ? representable_attrs.envelope : nil
      return unless class_envelope

      protocol = class_envelope.is_a?(Envelope) ? class_envelope : Envelope.new(class_envelope)
      return protocol.render(hash, @envelope_context) if protocol.version || @envelope_context&.versioned?
      return if @envelope_context&.legacy?

      protocol.render(hash, @envelope_context)
    end

    def filter_wrap(data, options)
      return data if options[:wrap] == false
      return data unless (wrap = options[:wrap] || representation_wrap(options))

      filter_wrap_for(data, wrap)
    end

    def filter_wrap_for(data, wrap)
      data[wrap.to_s] || {} # DISCUSS: don't initialize this more than once. # TODO: this should be done with #read.
    end
  end
end
