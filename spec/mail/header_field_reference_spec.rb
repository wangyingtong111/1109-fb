# encoding: utf-8
# frozen_string_literal: true
require 'spec_helper'

RSpec.describe "structured header updates" do
  def archived_notification(two_phases = true)
    raw = String.new
    raw << "X-Phase: intake\r\n" if two_phases
    raw << "X-Phase: review\r\n"
    raw << "X-Other: stable\r\n"
    raw << "\r\nhello"
    Mail.read_from_string(raw)
  end

  it "updates the selected duplicate without reading or replacing by name" do
    mail = archived_notification
    reference = mail.header.references_for('X-Phase')[1]

    receipt = reference.update('accepted')

    expect(receipt).to eq(position: 1, value: 'accepted')
    expect(receipt).to be_applied
    expect(receipt.occurrence).to eq(2)

    reopened = Mail.read_from_string(mail.encoded)
    phases = reopened.header.fields.select { |field| field.name.downcase == 'x-phase' }
    expect(phases.map(&:value)).to eq(%w[intake accepted])
    expect(reopened.header['X-Other'].value).to eq('stable')
  end

  it "follows the exact field when another same-name field is inserted before it" do
    mail = archived_notification
    reference = mail.header.references_for('X-Phase')[1]
    mail.header.fields.insert(1, Mail::Field.parse('X-Phase: inserted'))

    receipt = reference.update('accepted')

    expect(receipt.position).to eq(1)
    expect(receipt.current_position).to eq(2)
    reopened = Mail.read_from_string(mail.encoded)
    phases = reopened.header.fields.select { |field| field.name.downcase == 'x-phase' }
    expect(phases.map(&:value)).to eq(%w[intake inserted accepted])
  end

  it "reports that the original candidate changed when the selected field was replaced" do
    mail = archived_notification
    reference = mail.header.references_for('X-Phase')[1]
    mail.header.fields[1] = Mail::Field.parse('X-Phase: replaced')

    receipt = reference.update('accepted')

    expect(receipt).to be_stale
    expect(receipt.error).to eq('original candidate changed')
    expect { reference.update!('accepted') }
      .to raise_error(Mail::Header::OriginalCandidateChangedError, /original candidate changed/)
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake replaced])
  end

  it "supports exact field objects, absolute positions, and selector hashes" do
    mail = archived_notification
    field = mail.header['X-Phase'][1]
    expect(field.update('accepted')).to eq(position: 1, value: 'accepted')

    mail = archived_notification
    expect(mail.header.update_field(1, 'accepted')).to eq(position: 1, value: 'accepted')
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake accepted])

    mail = archived_notification
    expect(mail.header.update_field({ name: 'X-Phase', occurrence: 1 }, 'accepted'))
      .to eq(position: 1, value: 'accepted')
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake accepted])

    mail = archived_notification
    expect(mail.update_field('X-Phase', 'accepted', occurrence: 1))
      .to eq(position: 1, value: 'accepted')
    expect(mail['X-Phase'].map(&:value)).to eq(%w[intake accepted])
  end

  it "supports in-place field value writes and FieldList position assignment" do
    mail = archived_notification
    field = mail.header.fields[1]
    field.value = 'accepted'
    expect(mail.header.last_update_receipt).to eq(position: 1, value: 'accepted')

    mail = archived_notification
    mail.header.fields[1] = 'accepted'
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake accepted])
    expect(Mail.read_from_string(mail.encoded).header['X-Phase'].map(&:value))
      .to eq(%w[intake accepted])
  end

  it "supports an exact field as a key in the existing headers hash entry" do
    mail = archived_notification
    field = mail['X-Phase'][1]

    mail.headers(field => 'accepted')

    expect(mail['X-Phase'].map(&:value)).to eq(%w[intake accepted])
    expect(mail.header.last_update_receipt).to eq(position: 1, value: 'accepted')
  end

  it "does not quietly choose the last occurrence for a bare repeated name" do
    mail = archived_notification

    expect { mail.header.update_field('X-Phase', 'accepted') }
      .to raise_error(Mail::Header::AmbiguousFieldError)
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake review])
  end

  it "does not turn an unknown position into an update of the last field" do
    mail = archived_notification

    expect { mail.header.update_field_at(9, 'accepted') }
      .to raise_error(Mail::Header::UnknownPositionError)
    expect(mail.header['X-Phase'].map(&:value)).to eq(%w[intake review])
  end

  it "keeps the legacy replacement flow for singleton fields" do
    header = Mail::Header.new("Subject: old\r\nX-Other: stable\r\n")
    receipt = header.update_field('Subject', 'accepted')

    expect(receipt).to eq(position: 0, value: 'accepted')
    expect(Mail.read_from_string(header.encoded).subject).to eq('accepted')

    header['Subject'] = 'new'
    expect(header['Subject'].value).to eq('new')
    expect(header.fields.select { |field| field.name == 'Subject' }.size).to eq(1)
  end

  it "keeps the normal parsed representation of other fields" do
    mail = Mail.read_from_string(
      "To: Mikel <mikel@test.lindsaar.net>, Bob <bob@test.lindsaar.net>\r\n" \
      "X-Phase: intake\r\nX-Phase: review\r\nX-Other: stable\r\n\r\nhello"
    )
    reference = mail.header.references_for('X-Phase')[1]
    reference.update('accepted')

    reopened = Mail.read_from_string(mail.encoded)
    expect(reopened.header['To'].addresses)
      .to eq(%w[mikel@test.lindsaar.net bob@test.lindsaar.net])
    expect(reopened.header['X-Phase'].map(&:value)).to eq(%w[intake accepted])
  end

  it "updates a parsed and re-folded old field without changing its neighbors" do
    mail = Mail.read_from_string(
      "X-Phase: intake\r\n" \
      "X-Phase: review from\r\n local stage\r\n" \
      "X-Other: stable\r\n\r\nhello"
    )
    reference = mail.header.references_for('X-Phase')[1]
    reference.update('accepted')

    reopened = Mail.read_from_string(mail.encoded)
    phases = reopened.header.fields.select { |field| field.name.downcase == 'x-phase' }
    expect(phases.map(&:value)).to eq(%w[intake accepted])
    expect(reopened.header['X-Other'].value).to eq('stable')
  end

  it "keeps a saved header copy as evidence of the original source" do
    mail = archived_notification
    saved = mail.header.dup
    reference = mail.header.references_for('X-Phase')[1]

    reference.update('accepted')

    expect(saved['X-Phase'].map(&:value)).to eq(%w[intake review])
    expect(saved['X-Phase'][1].source_token).to eq(reference.source_token)
    expect(mail.header.last_update_receipt).to eq(position: 1, value: 'accepted')
  end
end
