# encoding: utf-8
# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Mail::DeliveryStatusReport do
  let(:mail) do
    read_fixture('emails', 'multipart_report_emails', 'ordered_recipient_reports.eml')
  end

  let(:report) { mail.delivery_status_report }

  describe "ordered parsing" do
    it "keeps the per-message fields separate from recipient reports" do
      expect(report.reporting_mta).to eq('dns; mx.example.net')
      expect(report.original_envelope_id).to eq('<original-envelope-44373>')
      expect(report.message_value('X-Report-Trace')).to eq('keep-message-level')
      expect(report.recipients.size).to eq(3)
    end

    it "returns each recipient block in source order without borrowing fields" do
      first, second, third = report.recipients

      expect(first.action).to eq('delayed')
      expect(first.status).to eq('4.4.1')
      expect(first.diagnostic_code_field).to be_missing
      expect(first.field_state('Diagnostic-Code')).to eq(:missing)

      expect(second.action).to eq('failed')
      expect(second.status).to eq('5.1.1')
      expect(second.diagnostic_code).to include("550 5.1.1 recipient rejected by route-b")
      expect(second.diagnostic_code_field).to be_valid

      expect(third.action).to eq('failed')
      expect(third.status_field).to be_missing
      expect(third.field_state('Status')).to eq(:missing)
    end

    it "uses different identifiers for the same address on different paths" do
      first, second, = report.recipients

      expect(first.address).to eq(second.address)
      expect(first.id).not_to eq(second.id)
      expect(first.path).not_to eq(second.path)
      expect(report.recipient(second.id)).to be(second)
    end

    it "keeps the legacy scalar and array readers working" do
      expect(mail.action).to eq(%w[delayed failed failed])
      expect(mail.error_status).to eq(['4.4.1', '5.1.1'])
      expect(mail.diagnostic_code).to include('route-b')
    end

    it "distinguishes malformed, empty, and missing fields" do
      malformed = described_class.new(<<~BODY.gsub("\n", "\r\n"))
        Reporting-MTA: dns; mx.example.net

        Final-Recipient: rfc822; broken@example.org
        Action: maybe
        Status: not-a-status
        Diagnostic-Code:
        this line is not a field
      BODY

      recipient = malformed.recipients.first
      expect(recipient.action_field).to be_malformed
      expect(recipient.status_field).to be_malformed
      expect(recipient.diagnostic_code_field).to be_empty
      expect(recipient.field('Remote-MTA')).to be_missing
      expect(recipient.malformed_fields.size).to eq(3)
    end
  end

  describe "building a selected delivery-status part" do
    let(:selected) { report.recipients[1] }
    let(:part) { report.build_part(selected) }
    let(:reparsed) { Mail.read_from_string(part.encoded) }

    it "contains only the message fields and selected recipient block" do
      generated = reparsed.delivery_status_report

      expect(generated.message_value('Reporting-MTA')).to eq('dns; mx.example.net')
      expect(generated.message_value('X-Report-Trace')).to eq('keep-message-level')
      expect(generated.recipients.size).to eq(1)
      expect(generated.recipients.first.final_recipient).to eq(selected.final_recipient)
    end

    it "preserves selected field order, folding, and extension fields" do
      body = part.body.raw_source

      expect(body.index('Final-Recipient:')).to be < body.index('Diagnostic-Code:')
      expect(body).to include("Diagnostic-Code: smtp; 550 5.1.1 recipient rejected\r\n    by route-b")
      expect(body).to include('X-Audit-Ticket: AUD-42')
      expect(body).to include('Reporting-MTA: dns; mx.example.net')
    end

    it "does not carry unselected fields or the original message attachment" do
      body = part.body.raw_source
      generated = Mail.read_from_string(part.encoded)

      expect(body).not_to include('unselected-secret-alpha')
      expect(body).not_to include('unselected-secret-gamma')
      expect(body).not_to include('Original message for review')
      expect(generated.attachments).to be_empty
      expect(generated.parts).to be_empty
    end

    it "does not use diagnostics from another recipient block" do
      generated = reparsed.delivery_status_report.recipients.first

      expect(generated.diagnostic_code).to include('route-b')
      expect(generated.diagnostic_code).not_to include('route-a')
    end

    it "leaves the original report available for review" do
      part

      expect(mail.delivery_status_report.recipients.size).to eq(3)
      expect(mail.delivery_status_report.recipients[0].field('X-Sensitive').value)
        .to eq('unselected-secret-alpha')
      expect(mail.attachments.size).to eq(1)
    end

    it "accepts a report-bound selection and rejects one from another report" do
      selection = report.select(selected)
      expect(report.build_part(selection).delivery_status_report.recipients.size).to eq(1)

      other = described_class.new("Reporting-MTA: dns; other.example.net\r\n\r\nFinal-Recipient: rfc822; other@example.org\r\nAction: failed\r\nStatus: 5.2.2\r\n")
      other_recipient = other.recipients.first

      expect { other.build_part(selected) }.to raise_error(described_class::InvalidSelection)
      expect { other.build_part(report.select(selected)) }.to raise_error(described_class::InvalidSelection)
      expect { report.build_part(other_recipient) }.to raise_error(described_class::InvalidSelection)
    end
  end
end
