# encoding: utf-8
# frozen_string_literal: true
require 'spec_helper'

RSpec.describe "Mail::TestMailer" do
  before(:each) do
    # Reset all defaults back to original state
    Mail.defaults do
      delivery_method :smtp, { :address              => "localhost",
                               :port                 => 25,
                               :domain               => 'localhost.localdomain',
                               :user_name            => nil,
                               :password             => nil,
                               :authentication       => nil,
                               :enable_starttls_auto => true  }
      Mail::TestMailer.deliveries.clear
    end
  end

  it "should have no deliveries when first initiated" do
    Mail.defaults do
      delivery_method :test
    end
    expect(Mail::TestMailer.deliveries).to be_empty
  end

  it "should deliver an email to the Mail::TestMailer.deliveries array" do
    Mail.defaults do
      delivery_method :test
    end
    mail = Mail.new do
      to 'mikel@me.com'
      from 'you@you.com'
      subject 'testing'
      body 'hello'
    end
    mail.deliver
    expect(Mail::TestMailer.deliveries.length).to eq 1
    expect(Mail::TestMailer.deliveries.first).to eq mail
  end

  it "should clear the deliveries when told to" do
    Mail.defaults do
      delivery_method :test
    end
    mail = Mail.new do
      to 'mikel@me.com'
      from 'you@you.com'
      subject 'testing'
      body 'hello'
    end
    mail.deliver
    expect(Mail::TestMailer.deliveries.length).to eq 1
    Mail::TestMailer.deliveries.clear
    expect(Mail::TestMailer.deliveries).to be_empty
  end

  it "should not raise errors if no sender is defined" do
    Mail.defaults do
      delivery_method :test
    end

    mail = Mail.new do
      to "to@somemail.com"
      subject "Email with no sender"
      body "body"
    end

    expect(mail.smtp_envelope_from).to be_nil

    expect do
      mail.deliver
    end.to raise_error('SMTP From address may not be blank: nil')
  end

  it "should raise an error if no recipient if defined" do
    Mail.defaults do
      delivery_method :test
    end

    mail = Mail.new do
      from "from@somemail.com"
      subject "Email with no recipient"
      body "body"
    end

    expect(mail.smtp_envelope_to).to eq([])

    expect do
      mail.deliver
    end.to raise_error('SMTP To address may not be blank: []')
  end

  it "should save settings passed to initialize" do
    expect(Mail::TestMailer.new(:setting => true).settings).to include(:setting => true)
  end

  describe "frozen delivery" do
    before(:each) do
      Mail.defaults do
        delivery_method :test, :frozen => true
      end
      Mail::TestMailer.deliveries.clear
      Mail::TestMailer.delivery_records.clear
    end

    after(:each) do
      Mail.delivery_interceptors.dup.each { |i| Mail.unregister_interceptor(i) }
      Mail.class_variable_get(:@@delivery_notification_observers).dup.each do |o|
        Mail.unregister_observer(o)
      end
    end

    it "keeps the legacy deliveries list empty and stores a delivery record" do
      mail = Mail.new do
        to 'mikel@me.com'
        from 'you@you.com'
        subject 'testing'
        body 'hello'
      end
      mail.deliver

      expect(Mail::TestMailer.deliveries).to be_empty
      expect(Mail::TestMailer.delivery_records.length).to eq 1
      expect(Mail::TestMailer.last_delivery_record).to be_a(Mail::DeliveryRecord)
    end

    it "freezes the envelope, including recipients absent from the visible headers" do
      mail = Mail.new do
        from 'sender@example.com'
        to 'to@example.com'
        bcc 'hidden@example.com'
        subject 'testing'
        body 'hello'
      end
      mail.deliver

      record = Mail::TestMailer.last_delivery_record
      expect(record.envelope_from).to eq 'sender@example.com'
      expect(record.envelope_to).to eq ['to@example.com', 'hidden@example.com']
      expect(record.envelope_to).to be_frozen
      expect(record.encoded).not_to include('hidden@example.com')
    end

    it "counts interceptor modifications as the delivered content" do
      interceptor = Class.new do
        def self.delivering_email(mail)
          mail['X-Intercepted'] = 'yes'
        end
      end
      Mail.register_interceptor(interceptor)

      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        subject 'Ready'
        body 'Old'
      end
      mail.deliver

      expect(Mail::TestMailer.last_delivery_record.encoded).to include('X-Intercepted: yes')
    end

    it "keeps the delivered view when the shared object is changed afterwards" do
      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        subject 'Ready'
      end
      mail.text_part { body 'Old' }
      mail.html_part { body '<p>Old</p>' }
      mail.deliver

      record = Mail::TestMailer.last_delivery_record

      mail.subject = 'Draft'
      mail.text_part.body = 'New'
      mail.attachments['note.txt'] = 'attached-data'

      archived = record.frozen_message
      expect(archived.subject).to eq 'Ready'
      expect(archived.multipart?).to be_truthy
      expect(archived.parts.length).to eq 2
      expect(archived.text_part.body.to_s).to eq 'Old'
      expect(archived.attachments).to be_empty

      expect(mail.subject).to eq 'Draft'
      expect(mail.attachments.length).to eq 1
      expect(record).to be_frozen
      expect(record.encoded).to be_frozen
    end

    it "does not let observers append changes to the delivered version" do
      observer = Class.new do
        def self.delivered_email(mail)
          mail.subject = 'Changed by observer'
        end
      end
      Mail.register_observer(observer)

      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        subject 'Original'
        body 'hello'
      end
      mail.deliver

      record = Mail::TestMailer.last_delivery_record
      expect(mail.subject).to eq 'Changed by observer'
      expect(record.frozen_message.subject).to eq 'Original'
      expect(record.encoded).to include('Subject: Original')
    end

    it "gives every retry of the same draft its own envelope and receipt" do
      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        subject 'Ready'
      end
      mail.text_part { body 'Old' }
      mail.deliver
      first = Mail::TestMailer.last_delivery_record

      mail.subject = 'Draft'
      mail.text_part.body = 'New'
      mail.attachments['note.txt'] = 'attached-data'
      mail.deliver
      second = Mail::TestMailer.last_delivery_record

      expect(Mail::TestMailer.delivery_records.length).to eq 2
      expect(first).not_to eq second
      expect(first.envelope_to).to eq second.envelope_to
      expect(first.frozen_message.subject).to eq 'Ready'
      expect(second.frozen_message.subject).to eq 'Draft'
      expect(first.frozen_message.attachments).to be_empty
      expect(second.frozen_message.attachments.length).to eq 1
      expect(first.encoded).not_to eq second.encoded
    end

    it "records the actual delivery method that was configured" do
      custom_mailer = Class.new(Mail::TestMailer)
      Mail.defaults do
        delivery_method custom_mailer, :frozen => true, :tag => :one
      end
      Mail::TestMailer.delivery_records.clear

      Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        body 'hello'
      end.deliver

      record = Mail::TestMailer.last_delivery_record
      expect(record.delivery_method).to eq custom_mailer
      expect(record.delivery_method_settings[:tag]).to eq :one
    end

    it "marks a failure after envelope validation without a fake delivered receipt" do
      failing_mailer = Class.new(Mail::TestMailer) do
        def commit_delivery(mail, envelope)
          raise 'recipient rejected'
        end
      end
      Mail.defaults do
        delivery_method failing_mailer, :frozen => true
      end
      Mail::TestMailer.delivery_records.clear

      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        subject 'boom'
        body 'hello'
      end

      expect { mail.deliver! }.to raise_error('recipient rejected')

      record = Mail::TestMailer.last_delivery_record
      expect(record).to be_envelope_only
      expect(record).not_to be_delivered
      expect(record.delivered_at).to be_nil
      expect(record.envelope_to).to eq ['mikel@me.com']
      expect(record.delivery_method).to eq failing_mailer
      expect(Mail::TestMailer.deliveries).to be_empty
    end

    it "does not create a receipt when envelope validation fails" do
      mail = Mail.new do
        from 'you@you.com'
        subject 'no recipient'
        body 'hello'
      end

      expect { mail.deliver! }.to raise_error('SMTP To address may not be blank: []')
      expect(Mail::TestMailer.delivery_records).to be_empty
    end

    it "does not re-run interceptors when the receipt is read" do
      interceptor = Class.new do
        @runs = 0

        class << self
          attr_accessor :runs

          def delivering_email(_mail)
            self.runs += 1
          end
        end
      end
      Mail.register_interceptor(interceptor)

      mail = Mail.new do
        from 'you@you.com'
        to 'mikel@me.com'
        body 'hello'
      end
      mail.deliver

      record = Mail::TestMailer.last_delivery_record
      record.frozen_message
      record.frozen_message

      expect(interceptor.runs).to eq 1
      expect(record.interceptors_finished_at).to be_a(Time)
    end
  end
end
