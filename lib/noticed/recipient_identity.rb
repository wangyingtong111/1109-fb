module Noticed
  # Stable polymorphic identity for a notification recipient.
  #
  # Two records from different classes can share the same integer id. Noticed
  # must therefore never use the id on its own when deciding whether two
  # recommendations refer to the same recipient.
  class RecipientIdentity
    attr_reader :recipient_type, :recipient_id, :recipient
    alias_method :type, :recipient_type
    alias_method :id, :recipient_id

    def self.for(recipient)
      return recipient if recipient.is_a?(self)

      new(
        recipient_type: recipient_type_for(recipient),
        recipient_id: recipient.respond_to?(:id) ? recipient.id : recipient,
        recipient: recipient
      )
    end

    def self.recipient_type_for(recipient)
      klass = recipient.respond_to?(:base_class) ? recipient.base_class : recipient.class
      klass.name
    end

    def initialize(recipient_type:, recipient_id:, recipient: nil)
      @recipient_type = recipient_type.to_s
      @recipient_id = recipient_id
      @recipient = recipient
    end

    def key
      [recipient_type, recipient_id.to_s]
    end
    alias_method :to_a, :key

    def to_s
      "#{recipient_type}##{recipient_id}"
    end

    def to_h
      {"type" => recipient_type, "id" => recipient_id.to_s}
    end

    def ==(other)
      other.is_a?(self.class) && key == other.key
    end
    alias_method :eql?, :==

    def hash
      key.hash
    end
  end
end
