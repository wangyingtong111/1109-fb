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

  describe "recoverable local observers" do
    let(:accepted_at_observer) do
      Class.new do
        attr_reader :calls

        def initialize
          @calls = 0
        end

        def delivered_email(mail)
          @calls += 1
          mail[:accepted_at] = "recorded"
        end
      end.new
    end

    let(:index_observer) do
      Class.new do
        attr_reader :calls

        def initialize
          @calls = 0
        end

        def delivered_email(mail)
          @calls += 1
          raise "index unavailable" if @calls == 1

          mail[:business_index] = "indexed"
        end
      end.new
    end

    before do
      Mail::TestMailer.clear
      Mail.defaults do
        delivery_method :test, observers: [accepted_at_observer, index_observer]
      end
    end

    it "retries only failed observers without redelivering the message" do
      mail = Mail.new do
        from "from@example.com"
        to "to@example.com"
        subject "notification"
        body "body"
      end

      mail.deliver

      record = Mail::TestMailer.delivery_records.last
      expect(record).to be_delivered
      expect(record).not_to be_complete
      expect(accepted_at_observer.calls).to eq 1
      expect(index_observer.calls).to eq 1

      record.retry!

      expect(accepted_at_observer.calls).to eq 1
      expect(index_observer.calls).to eq 2
      expect(record).to be_complete
      expect(record.failure_messages).to eq ["index unavailable"]
      expect(Mail::TestMailer.deliveries.length).to eq 1
      expect(mail[:accepted_at].value).to eq "recorded"
      expect(mail[:business_index].value).to eq "indexed"
    end

    it "does not run observers when the delivery adapter rejects the envelope" do
      mail = Mail.new do
        to "to@example.com"
        subject "notification"
        body "body"
      end

      expect { mail.deliver }.to raise_error(ArgumentError, /SMTP From address/)
      expect(accepted_at_observer.calls).to eq 0
      expect(index_observer.calls).to eq 0
      expect(Mail::TestMailer.deliveries).to be_empty
      expect(Mail::TestMailer.delivery_records).to be_empty
    end

    it "keeps records separate even when the subject is reused" do
      first = Mail.new do
        from "from@example.com"
        to "to@example.com"
        subject "same subject"
        body "body"
      end
      second = Mail.new do
        from "from@example.com"
        to "to@example.com"
        subject "same subject"
        body "body"
      end

      first.deliver
      second.deliver

      expect(Mail::TestMailer.deliveries.length).to eq 2
      expect(Mail::TestMailer.delivery_records.length).to eq 2
      expect(first.delivery_record).not_to eq second.delivery_record
    end

    it "looks records up by an independent notification id" do
      mail = Mail.new do
        from "from@example.com"
        to "to@example.com"
        subject "notification"
        body "body"
      end
      mail["X-Notification-Id"] = "submission-42"

      mail.deliver

      record = Mail::TestMailer.find("submission-42")
      expect(record.mail).to equal mail
      expect(record.history.map(&:status)).to eq [:completed, :failed]
    end
  end
end
