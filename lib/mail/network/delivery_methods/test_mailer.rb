# frozen_string_literal: true
require 'mail/smtp_envelope'
require 'mail/network/delivery_methods/delivery_record'

module Mail
  # The TestMailer is a bare bones mailer that does nothing.  It is useful
  # when you are testing.
  #
  # It also provides a template of the minimum methods you require to implement
  # if you want to make a custom mailer for Mail
  class TestMailer
    # Provides a store of all the emails sent with the TestMailer so you can check them.
    def self.deliveries
      @@deliveries ||= []
    end

    # Allows you to over write the default deliveries store from an array to some
    # other object.  If you just want to clear the store,
    # call TestMailer.deliveries.clear.
    #
    # If you place another object here, please make sure it responds to:
    #
    # * << (message)
    # * clear
    # * length
    # * size
    # * and other common Array methods
    def self.deliveries=(val)
      @@deliveries = val
    end

    # Provides a store of the immutable Mail::DeliveryRecord receipts created
    # while frozen delivery is enabled.  Failed attempts are kept here as well,
    # marked with the stage they actually reached.
    def self.delivery_records
      @@delivery_records ||= []
    end

    def self.delivery_records=(val)
      @@delivery_records = val
    end

    # The receipt for the most recent delivery attempt, or nil when nothing has
    # been delivered while frozen delivery was enabled.
    def self.last_delivery_record
      delivery_records.last
    end

    attr_accessor :settings

    def initialize(values)
      @settings = default_settings.merge(values.dup)
    end

    def default_settings
      { :frozen => false }
    end

    def deliver!(mail)
      # Create the envelope to validate it
      envelope = Mail::SmtpEnvelope.new(mail)

      if settings[:frozen]
        deliver_frozen(mail, envelope)
      else
        Mail::TestMailer.deliveries << mail
      end
    end

    private

    def deliver_frozen(mail, envelope)
      interceptors_finished_at = Time.now
      record = build_record(mail, envelope, :envelope_validated,
                            interceptors_finished_at, nil)
      Mail::TestMailer.delivery_records << record

      commit_delivery(mail, envelope)

      delivered_at = Time.now
      Mail::TestMailer.delivery_records.pop
      Mail::TestMailer.delivery_records <<
        build_record(mail, envelope, :delivered,
                     interceptors_finished_at, delivered_at)
    end

    # The actual hand-off of a frozen delivery.  This is a no-op for the stock
    # TestMailer because no external connection is made; subclasses can override
    # it to simulate downstream failures (for example a rejected recipient)
    # after the envelope has already been validated.
    def commit_delivery(mail, envelope)
    end

    def build_record(mail, envelope, status, interceptors_finished_at, delivered_at)
      Mail::DeliveryRecord.new(
        :message => mail,
        :envelope => envelope,
        :delivery_method => self.class,
        :delivery_method_settings => settings,
        :status => status,
        :interceptors_finished_at => interceptors_finished_at,
        :delivered_at => delivered_at
      )
    end
  end
end
