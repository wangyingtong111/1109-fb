# frozen_string_literal: true

module Mail
  # A DeliveryRecord is an immutable receipt for a single delivery attempt made
  # through Mail::TestMailer when frozen delivery is enabled.
  #
  # It captures everything that belonged to the delivery at the moment the
  # delivery method received the message:
  #
  # * The validated SMTP envelope (sender and recipients), which is kept on its
  #   own because blind-carbon-copied recipients never appear in the encoded
  #   headers and therefore cannot be reconstructed from the message.
  # * The exact encoded MIME message that was handed to the delivery method, so
  #   later edits to the original Mail object, or changes made by observers, can
  #   never rewrite what was already delivered.
  # * The stage the attempt actually reached and the times at which the
  #   interceptor phase and the final hand-off completed.
  #
  # The stored message is exposed both as the original, still readable, Mail
  # object and as a freshly parsed copy built from the frozen encoded text via
  # Mail's normal reading entry points.
  class DeliveryRecord
    # The Mail::Message that was passed to the delivery method.
    attr_reader :message

    # The validated envelope sender (SMTP MAIL FROM).
    attr_reader :envelope_from

    # The validated envelope recipients (SMTP RCPT TO), frozen.
    attr_reader :envelope_to

    # The exact encoded MIME text handed to the delivery method, frozen.
    attr_reader :encoded

    # The class of the delivery method that performed the attempt.
    attr_reader :delivery_method

    # The settings the delivery method was configured with, frozen.
    attr_reader :delivery_method_settings

    # The stage reached by the attempt, either +:envelope_validated+ or
    # +:delivered+.
    attr_reader :status

    # Time at which the interceptors had finished and the envelope was
    # validated.
    attr_reader :interceptors_finished_at

    # Time at which the message was handed to the delivery method, or +nil+ if
    # the attempt stopped after validating the envelope.
    attr_reader :delivered_at

    def initialize(message:, envelope:, delivery_method:, delivery_method_settings:,
                   status:, interceptors_finished_at:, delivered_at:)
      @message = message
      @envelope_from = envelope.from.dup.freeze
      @envelope_to = envelope.to.dup.freeze
      @encoded = envelope.message.dup.freeze
      @delivery_method = delivery_method
      @delivery_method_settings = delivery_method_settings.dup.freeze
      @status = status
      @interceptors_finished_at = interceptors_finished_at
      @delivered_at = delivered_at

      # Parse the frozen text eagerly, before this object itself is frozen, so
      # reading the receipt never touches the original object again.
      @frozen_message = Mail.new(encoded)

      freeze
    end

    # Returns a Mail::Message parsed from the frozen encoded text, the same way
    # any stored message would be read back with Mail.read or Mail.new.
    def frozen_message
      @frozen_message
    end

    # True when the message was actually handed to the delivery method.
    def delivered?
      status == :delivered
    end

    # True when the envelope was validated but the final hand-off did not
    # happen, for example because the recipient list was rejected downstream.
    def envelope_only?
      status == :envelope_validated
    end
  end
end
