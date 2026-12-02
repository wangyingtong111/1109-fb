# frozen_string_literal: true

module ActiveModel
  # Raised when two distinct models claim the same external name inside one
  # protocol, or when a name is used before it has been issued.
  class ProtocolError < StandardError
  end

  # Active \Model Protocol
  # ======================
  #
  # A Protocol is an outbound naming contract. It lets a model expose an
  # agreed external name (+clause+, +entry+, ...) without changing the model's
  # global ActiveModel::Name. The internal +param_key+, route keys, and
  # validation errors keep using the model's real identity; only a payload that
  # explicitly speaks this protocol uses the alias.
  #
  #   class ClauseV1
  #     extend ActiveModel::Naming
  #     extend ActiveModel::Protocol
  #
  #     protocol_name :archive, "clause"
  #   end
  #
    #   ClauseV1.model_name.name                       # => "ClauseV1" (unchanged)
    #   ClauseV1.protocol_external_name(:archive)      # => "clause"
  #
  # Protocol names are scoped: an alias only resolves through the protocol that
  # issued it, and an internal payload never sees one.
  module Protocol
    extend ActiveSupport::Autoload

    autoload :Packer

    # Registers the external name used for +klass+ when speaking +protocol+.
    #
    # The mapping is held by the protocol, never by the class: the model's
    # global ActiveModel::Name is not mutated, so +param_key+, route keys,
    # I18n keys, and validation errors keep their normal identity.
    #
    # Raises ProtocolError when a different model already owns that name in
    # this protocol. Re-declaring the same name for the same model is a no-op.
    def self.issue(protocol, external_name, klass)
      registry = registry_for(protocol)
      existing = registry[:by_name][external_name]

      if existing && !resolve_class(existing).equal?(resolve_class(klass))
        raise ProtocolError,
          "#{external_name.inspect} is already issued to #{existing} in protocol " \
          "#{protocol.inspect}; cannot also issue it to #{klass}"
      end

      registry[:by_name][external_name] ||= klass
      registry[:by_class][klass] ||= external_name
      external_name
    end

    # The external name issued to +klass+ in +protocol+, or +nil+ when the
    # model (including its ancestors) never registered one.
    def self.external_name_for(protocol, klass)
      registry = registries[normalize(protocol)]
      return nil unless registry

      current = klass
      while current
        name = registry[:by_class][current]
        return name if name
        current = current.respond_to?(:superclass) ? current.superclass : nil
      end
      nil
    end

    # The model that owns +external_name+ in +protocol+, following the same
    # base-class resolution used when reading a payload back. Returns +nil+
    # when the name was never issued.
    def self.class_for(protocol, external_name)
      registry = registries[normalize(protocol)]
      return nil unless registry

      owner = registry[:by_name][external_name]
      owner && resolve_class(owner)
    end

    # Resolves an inbound external name to the business model class through
    # +protocol+. Raises ProtocolError for a name that was never issued, so an
    # unrecognized title can't silently become a model.
    def self.resolve(protocol, external_name)
      class_for(protocol, external_name) ||
        raise(ProtocolError,
          "#{external_name.inspect} is not an issued name in protocol #{protocol.inspect}")
    end

    # Whether +external_name+ is an issued (agreed) name in +protocol+. A
    # display title that merely matches a model's +human+ name is not enough.
    def self.issued?(protocol, external_name)
      registry = registries[normalize(protocol)]
      !!(registry && registry[:by_name].key?(external_name))
    end

    # Every external name issued in +protocol+, as issued. Used by a target
    # set to pick the deterministic business code when more than one version
    # backs the same material.
    def self.names_for(protocol)
      registry_for(protocol)[:by_name].keys.dup
    end

    # Removes all issued names. Intended for test isolation.
    def self.reset!
      registries.clear
      nil
    end

    # Normalizes a protocol identifier to the symbol used as its key.
    def self.normalize(protocol)
      raise ProtocolError, "protocol cannot be blank" if protocol.nil? || protocol.to_s.empty?
      protocol.to_sym
    end

    def self.registries # :nodoc:
      @registries ||= {}
    end
    private_class_method :registries

    def self.registry_for(protocol) # :nodoc:
      registries[normalize(protocol)] ||= { by_name: {}, by_class: {} }
    end
    private_class_method :registry_for

    def self.resolve_class(klass) # :nodoc:
      klass.is_a?(String) ? klass.safe_constantize : klass
    end
    private_class_method :resolve_class

    # Declares the external name this model is known by when speaking
    # +protocol+. See ActiveModel::Protocol.issue.
    def protocol_name(protocol, external_name)
      ActiveModel::Protocol.issue(protocol, external_name, self)
    end

    # The external name issued to this model (or an ancestor) in +protocol+.
    def protocol_external_name(protocol)
      ActiveModel::Protocol.external_name_for(protocol, self)
    end

    # Reads +external_name+ back through +protocol+ and returns the business
    # model class that owns it.
    def self.protocol_resolve(protocol, external_name)
      ActiveModel::Protocol.resolve(protocol, external_name)
    end
  end
end
