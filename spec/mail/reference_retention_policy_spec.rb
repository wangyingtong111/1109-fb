# encoding: utf-8
# frozen_string_literal: true

require 'spec_helper'

RSpec.describe Mail::ReferenceRetentionPolicy do
  def message_with_references(references, message_id, subject = nil)
    headers = []
    headers << "References: #{references}" if references
    headers << "Message-ID: <#{message_id}>" if message_id
    headers << "Subject: #{subject}" if subject
    Mail.new(headers.join("\r\n") + "\r\n\r\n")
  end

  it "retains the root and direct parent within the reference budget" do
    original = message_with_references(
      '<root@example.com> <a@example.com> <b@example.com> <c@example.com>',
      'c@example.com'
    )

    reply = original.reply(:reference_limit => 3)

    expect(reply.in_reply_to).to eq 'c@example.com'
    expect(reply[:references].message_ids).to eq [
      'root@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(original[:references].message_ids).to eq [
      'root@example.com',
      'a@example.com',
      'b@example.com',
      'c@example.com'
    ]
  end

  it "normalizes folded and duplicate parent references before applying the budget" do
    original = message_with_references(
      "<root@example.com> <a@example.com>\r\n <b@example.com> <c@example.com> <c@example.com> <invalid. something@example.com>",
      'c@example.com'
    )

    reply = original.reply(:reference_limit => 3)

    expect(reply[:references].message_ids).to eq [
      'root@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(reply[:references].message_ids.count('c@example.com')).to eq 1
  end

  it "leaves the legacy reply headers unchanged when no policy is given" do
    original = message_with_references(
      '<root@example.com> <a@example.com> <b@example.com> <c@example.com>',
      'c@example.com'
    )
    original_value = original[:references].value

    reply = original.reply

    expect(reply.in_reply_to).to eq 'c@example.com'
    expect(reply[:references].message_ids).to eq [
      'root@example.com',
      'a@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(original[:references].value).to eq original_value
    expect(reply.reference_resolution).to be_nil
  end

  it "keeps the readable legacy reply behavior when the parent has no Message-ID" do
    original = Mail.new("Subject: No identifier\r\n\r\nbody")

    reply = original.reply(:reference_limit => 3)

    expect(reply.subject).to eq 'Re: No identifier'
    expect(reply.in_reply_to).to be_nil
    expect(reply.references).to be_nil
  end

  it "does not guess between candidate roots from the subject" do
    original = message_with_references(
      '<thread-a@example.com> <a@example.com> <c@example.com>',
      'c@example.com',
      'Re: thread-b@example.com'
    )

    reply = original.reply(
      :reference_limit => 3,
      :candidate_roots => ['thread-b@example.com', 'thread-a@example.com']
    )

    expect(reply[:references].message_ids).to eq [
      'thread-a@example.com',
      'a@example.com',
      'c@example.com'
    ]
    expect(reply.reference_resolution.unresolved).to eq ['thread-b@example.com']
  end

  it "uses proven source connections and reports unresolved candidates separately" do
    original = message_with_references(nil, 'c@example.com')

    reply = original.reply(
      :reference_limit => 3,
      :source_info => [
        {
          :root => 'root@example.com',
          :references => ['a@example.com', 'b@example.com'],
          :parent_id => 'c@example.com',
          :verified => true
        },
        {
          :root => 'other-root@example.com',
          :verified => false
        }
      ]
    )

    expect(reply[:references].message_ids).to eq [
      'root@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(reply.reference_resolution.unresolved).to eq ['other-root@example.com']
  end

  it "does not mutate the original chain or another reply" do
    original = message_with_references(
      '<root@example.com> <a@example.com> <b@example.com> <c@example.com>',
      'c@example.com'
    )
    original_value = original[:references].value

    first = original.reply(:reference_limit => 3)
    second = original.reply(:reference_limit => 5)

    expect(first[:references].message_ids).to eq [
      'root@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(second[:references].message_ids).to eq [
      'root@example.com',
      'a@example.com',
      'b@example.com',
      'c@example.com'
    ]
    expect(original[:references].value).to eq original_value
  end

  it "keeps policy headers when ordinary reply options are also supplied" do
    original = message_with_references(
      '<root@example.com> <a@example.com> <b@example.com> <c@example.com>',
      'c@example.com'
    )

    reply = original.reply(:reference_limit => 3, :from => 'me@example.com')

    expect(reply.from).to eq ['me@example.com']
    expect(reply.in_reply_to).to eq 'c@example.com'
    expect(reply[:references].message_ids).to eq [
      'root@example.com',
      'b@example.com',
      'c@example.com'
    ]
  end
end
