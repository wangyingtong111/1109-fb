# encoding: utf-8
# frozen_string_literal: true

require 'spec_helper'

RSpec.describe "AttachmentIndex" do
  def forwarded_message(subject: 'Forwarded subject', body: 'forwarded body', content: 'previous')
    Mail.new do
      subject subject
      text_part { body body }
      attachments['brief.txt'] = content
    end
  end

  def outer_message(forwarded = forwarded_message)
    Mail.new do
      subject 'Outer subject'
      text_part { body 'outer body' }
      attachments['brief.txt'] = 'current'
      part :content_type => 'message/rfc822; name="forwarded.eml"',
           :content_disposition => 'attachment; filename="forwarded.eml"',
           :body => forwarded.encoded
    end
  end

  def inner_brief(mail)
    mail.attachment_references.find { |reference| reference.filename == 'brief.txt' && reference.embedded? }
  end

  def outer_brief(mail)
    mail.attachment_references.find { |reference| reference.filename == 'brief.txt' && !reference.embedded? }
  end

  it "keeps outer and forwarded attachments with the same name distinct" do
    mail = Mail.new(outer_message.encoded)
    outer = outer_brief(mail)
    inner = inner_brief(mail)
    flat = mail.attachments.select { |attachment| attachment.filename == 'brief.txt' }

    expect(outer).not_to be_nil
    expect(inner).not_to be_nil
    expect(outer.path).not_to eq(inner.path)
    expect(outer.preview).to eq('current')
    expect(inner.preview).to eq('previous')
    expect(flat.map { |attachment| attachment.body.decoded }).to eq(['current', 'previous'])
    expect(flat.map { |attachment| attachment.respond_to?(:attachment_path) }).to eq([true, true])
  end

  it "updates only the selected forwarded attachment" do
    mail = Mail.new(outer_message.encoded)
    mail.attachments.update(inner_brief(mail), 'revised')

    reparsed = Mail.new(mail.encoded)
    expect(outer_brief(reparsed).preview).to eq('current')
    expect(inner_brief(reparsed).preview).to eq('revised')

    forwarded = reparsed.parts.find { |part| part.mime_type == 'message/rfc822' }
    embedded = Mail.new(forwarded.body.encoded)
    expect(embedded.subject).to eq('Forwarded subject')
    expect(embedded.text_part.body.decoded).to eq('forwarded body')
  end

  it "resolves an existing reference after parts are reordered and a same-name attachment is added" do
    mail = Mail.new(outer_message.encoded)
    old_inner = inner_brief(mail)

    mail.parts.reverse!
    mail.attachments['brief.txt'] = 'another current file'
    mail.attachments.update(old_inner, 'revised after reorder')

    reparsed = Mail.new(mail.encoded)
    expect(outer_brief(reparsed).preview).to eq('current')
    expect(inner_brief(reparsed).preview).to eq('revised after reorder')
  end

  it "does not silently resolve a stale reference to another attachment" do
    mail = Mail.new(outer_message.encoded)
    stale = inner_brief(mail)

    mail.parts.delete_if { |part| part.mime_type == 'message/rfc822' }
    mail.attachments['brief.txt'] = 'replacement'

    expect(stale).to be_stale
    expect(mail.attachments.resolve(stale)).to be_nil
    expect {
      mail.attachments.update(stale, 'must not be written')
    }.to raise_error(Mail::StaleAttachmentReference)
  end

  it "only changes the selected occurrence when the same forwarded part is referenced twice" do
    forwarded = forwarded_message(:subject => 'Same forward', :body => 'same body', :content => 'same previous')
    forwarded_part = Mail::Part.new(
      :content_type => 'message/rfc822; name="same.eml"',
      :content_disposition => 'attachment; filename="same.eml"',
      :body => forwarded.encoded
    )

    mail = Mail.new do
      subject 'Two references'
      text_part { body 'outer body' }
    end
    mail.add_part(forwarded_part)
    mail.add_part(forwarded_part)

    references = mail.attachment_references.select { |reference| reference.filename == 'brief.txt' }
    mail.attachments.update(references.last, 'changed second')

    contents = Mail.new(mail.encoded).attachment_references.
      select { |reference| reference.filename == 'brief.txt' }.
      map(&:preview)
    expect(contents).to eq(['same previous', 'changed second'])
  end
end
