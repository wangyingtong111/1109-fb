# encoding: utf-8
# frozen_string_literal: true

require 'spec_helper'

RSpec.describe 'Mail::Message#reply receiving identity convention' do
  def notification(to: %w[intake@example.test archive@example.test])
    Mail.new do
      from 'author@example.test'
      reply_to 'handler@example.test'
      to Array(to)
      message_id '<parent@local.test>'
      subject '档案调阅通知'
    end
  end

  describe 'the default path without the convention' do
    it 'keeps the first To address as the reply From for multiple recipients' do
      reply = notification.reply
      expect(reply.from).to eq ['intake@example.test']
      expect(reply[:from].to_s).to eq 'intake@example.test'
      expect(reply.receiving_identity_status).to eq :default
      expect(reply.draft_needs_review?).to be false
      expect(reply.draft_sendable?).to be true
    end

    it 'uses the only To address without requiring rebuilt headers' do
      reply = notification(to: ['archive@example.test']).reply
      expect(reply.from).to eq ['archive@example.test']
      expect(reply.to).to eq ['handler@example.test']
      expect(reply.in_reply_to).to eq 'parent@local.test'
      expect(reply.references).to eq 'parent@local.test'
      expect(reply.subject).to eq 'Re: 档案调阅通知'
    end

    it 'still honors positional hash and block header overrides' do
      mail = notification(to: ['archive@example.test'])
      expect(mail.reply(:from => 'Donald Ball <donald@x.test>').from)
        .to eq ['donald@x.test']
      expect(mail.reply { from('Block User <block@x.test>') }.from)
        .to eq ['block@x.test']
    end
  end

  describe 'selecting the receiving identity' do
    it 'builds the draft From the declared queue while preserving the thread' do
      reply = notification.reply(receiving_identity: 'archive@example.test')

      expect(reply.from).to eq ['archive@example.test']
      expect(reply[:from].to_s).to eq 'archive@example.test'
      expect(reply.to).to eq ['handler@example.test']
      expect(reply.in_reply_to).to eq 'parent@local.test'
      expect(reply[:in_reply_to].to_s).to eq '<parent@local.test>'
      expect(reply.references).to eq 'parent@local.test'
      expect(reply.subject).to eq 'Re: 档案调阅通知'
      expect(reply.receiving_identity_status).to eq :selected
      expect(reply.draft_sendable?).to be true
      expect(reply['X-Receiving-Identity-Status'].to_s).to eq 'selected'
    end

    it 'accepts the selector as a positional options hash key' do
      reply = notification.reply(:receiving_identity => 'archive@example.test')
      expect(reply.from).to eq ['archive@example.test']
      expect(reply.receiving_identity_status).to eq :selected
    end

    it 'follows the application phrase and display-name instruction for duplicate addresses' do
      mail = Mail.new do
        to 'Intake Queue <intake@example.test>, Archive Desk <archive@example.test>, 档案队列 <archive@example.test>'
        message_id '<parent@local.test>'
      end

      phrase_reply = mail.reply(receiving_identity: '档案队列 <archive@example.test>')
      expect(phrase_reply.from).to eq ['archive@example.test']
      expect(phrase_reply[:from].display_names).to eq ['档案队列']
      expect(phrase_reply.receiving_identity_resolution.selected.display_name)
        .to eq '档案队列'

      named_reply = mail.reply(
        receiving_identity: 'archive@example.test',
        receiving_display_name: 'Archive Desk'
      )
      expect(named_reply[:from].display_names).to eq ['Archive Desk']
      expect(named_reply.receiving_identity_status).to eq :selected
    end

    it 'exposes the actual candidates in To header order' do
      candidates = notification[:to].receiving_candidates
      expect(candidates.map(&:address)).to eq %w[intake@example.test archive@example.test]
      expect(candidates.map(&:position)).to eq [0, 1]
      expect(candidates.map(&:formatted)).to eq %w[intake@example.test archive@example.test]
    end
  end

  describe 'a declared alias absent from the candidates' do
    it 'holds the draft for review instead of silently choosing the first To' do
      reply = notification.reply(receiving_identity: 'records@example.test')
      resolution = reply.receiving_identity_resolution

      expect(reply.receiving_identity_status).to eq :needs_review
      expect(reply.draft_needs_review?).to be true
      expect(reply.draft_sendable?).to be false
      expect(reply.from).to eq ['records@example.test']
      expect(reply.from).not_to eq ['intake@example.test']
      expect(reply['X-Receiving-Identity-Status'].to_s).to eq 'needs_review'
      expect(reply['X-Receiving-Identity-Reason'].to_s)
        .to include 'declared_identity_not_in_recipients'
      expect(resolution.candidate_addresses).to eq %w[intake@example.test archive@example.test]
      expect(resolution.explanation).to include '待核对'

      # The normal reply headers are still built along the original reply path.
      expect(reply.to).to eq ['handler@example.test']
      expect(reply.in_reply_to).to eq 'parent@local.test'
    end
  end

  describe 'envelope cross-checking' do
    it 'verifies the selection when the envelope agrees' do
      mail = notification
      mail.smtp_envelope_to = ['archive@example.test']

      reply = mail.reply(receiving_identity: 'archive@example.test')
      expect(reply.receiving_identity_status).to eq :selected
      expect(reply.receiving_identity_resolution.reason_codes).to eq ['envelope_verified']
      expect(reply.draft_sendable?).to be true
    end

    it 'uses the application candidate when no envelope evidence is readable' do
      mail = notification
      expect(mail.smtp_envelope_recipients).to be_nil

      reply = mail.reply(receiving_identity: 'archive@example.test')
      expect(reply.receiving_identity_status).to eq :selected
      expect(reply.receiving_identity_resolution.reason_codes).to eq ['application_declared']
    end

    it 'flags contradictory envelope and application evidence and withholds a sendable draft' do
      mail = notification
      mail.smtp_envelope_to = ['intake@example.test']

      reply = mail.reply(receiving_identity: 'archive@example.test')
      resolution = reply.receiving_identity_resolution

      expect(reply.receiving_identity_status).to eq :needs_review
      expect(reply.draft_sendable?).to be false
      expect(resolution.reason_codes).to eq ['envelope_identity_conflict']
      expect(resolution.envelope_addresses).to eq ['intake@example.test']
      expect(resolution.candidate_addresses).to eq %w[intake@example.test archive@example.test]
      expect([resolution.status.to_s, resolution.candidate_addresses])
        .to eq ['needs_review', %w[intake@example.test archive@example.test]]
      expect(reply['X-Receiving-Identity-Reason'].to_s).to include 'envelope_identity_conflict'
    end

    it 'accepts envelope evidence supplied through the convention' do
      reply = notification.reply(
        receiving_identity: 'archive@example.test',
        envelope_to: ['archive@example.test']
      )
      expect(reply.receiving_identity_status).to eq :selected
    end
  end

  describe 'draft persistence and source immutability' do
    it 'keeps the selected identity through encode/reload and a subject edit' do
      draft = notification.reply(receiving_identity: 'archive@example.test')
      reloaded = Mail.read_from_string(draft.encoded)
      reloaded.subject = 'Re: 档案调阅通知（局部改标题）'
      reopened = Mail.read_from_string(reloaded.encoded)

      expect(reopened.from).to eq ['archive@example.test']
      expect(reopened.subject).to include '局部改标题'
      expect(reopened.in_reply_to).to eq 'parent@local.test'
    end

    it 'does not modify the original message when building a reply' do
      mail = notification
      original_encoded = mail.encoded

      mail.reply(receiving_identity: 'archive@example.test')

      expect(mail.encoded).to eq original_encoded
      expect(mail.from).to eq ['author@example.test']
      expect(mail.to).to eq %w[intake@example.test archive@example.test]
    end
  end

  describe 'the critical-mail-09 probe scenario shape' do
    def compose(multi, round, declared: nil)
      mail = Mail.new
      mail.from = 'author@example.test'
      mail.reply_to = 'handler@example.test'
      mail.to = multi ? %w[intake@example.test archive@example.test] : ['archive@example.test']
      mail.message_id = '<parent@local.test>'
      if round >= 2
        mail.smtp_envelope_to = [(round == 3 && multi ? 'intake@example.test' : 'archive@example.test')]
      end
      reply = declared ? mail.reply(receiving_identity: declared) : mail.reply
      out = [reply.from, reply.to, reply.in_reply_to]
      [reply, out, mail.smtp_envelope_to]
    end

    it 'matches the main tuple on the single-archive message' do
      _, out, = compose(false, 3)
      expect(out).to eq [['archive@example.test'], ['handler@example.test'], 'parent@local.test']
    end

    it 'resolves the agreeing round-2 envelope edge to archive' do
      reply, out, envelope = compose(true, 2, declared: 'archive@example.test')
      expect(out).to eq [['archive@example.test'], ['handler@example.test'], 'parent@local.test']
      expect(envelope).to eq ['archive@example.test']
      expect(reply.receiving_identity_status).to eq :selected
    end

    it 'produces the needs_review/candidates target for the round-3 conflict' do
      reply, _, _ = compose(true, 3, declared: 'archive@example.test')
      resolution = reply.receiving_identity_resolution
      expect([resolution.status.to_s, resolution.candidate_addresses])
        .to eq ['needs_review', %w[intake@example.test archive@example.test]]
      expect(reply.draft_sendable?).to be false
    end
  end
end
