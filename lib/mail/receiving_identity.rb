# encoding: utf-8
# frozen_string_literal: true

module Mail
  # One ordered candidate receiving identity taken from the original
  # message's To header. The +position+ keeps the header's address priority
  # (the first To address is the historical default sender for a reply).
  ReceivingCandidate = Struct.new(:position, :address, :display_name, :formatted)

  # Result of resolving the receiving (business queue / intake) identity that
  # should appear as the From header of a reply draft.
  #
  # +status+ is one of:
  #
  # * +:default+       - no receiving-identity convention was supplied; the
  #                       historical first-To reply path is used.
  # * +:selected+      - an explicit application identity matched a real To
  #                       candidate and (when envelope evidence exists) agrees
  #                       with the actual envelope recipients.
  # * +:needs_review+   - the declared alias is absent from the candidates, or
  #                       the application declaration conflicts with the
  #                       envelope evidence. The draft stays an explainable
  #                       pending artifact and is not sendable.
  class ReceivingIdentityResolution
    attr_reader :status, :declared, :declared_display_name, :candidates,
                :selected, :envelope_addresses, :reason_codes

    def initialize(status:, candidates:, declared: nil, declared_display_name: nil,
                   selected: nil, envelope_addresses: [], reason_codes: [])
      @status = status
      @candidates = candidates
      @declared = declared
      @declared_display_name = declared_display_name
      @selected = selected
      @envelope_addresses = envelope_addresses
      @reason_codes = reason_codes
    end

    def selected?
      status == :selected || status == :default
    end

    def needs_review?
      status == :needs_review
    end

    # Default replies and verified explicit drafts are usable; unresolved or
    # conflicting identities must be handed to a human before sending.
    def sendable?
      !needs_review?
    end

    def candidate_addresses
      candidates.map(&:address)
    end

    def reasons
      reason_codes
    end

    def explanation
      ReceivingIdentity.explanation_for(self)
    end

    def to_h
      {
        status: status.to_s,
        sendable: sendable?,
        declared: declared,
        declared_display_name: declared_display_name,
        selected: selected && selected.address,
        selected_formatted: selected && selected.formatted,
        candidates: candidate_addresses,
        envelope_addresses: envelope_addresses,
        reasons: reason_codes
      }
    end
  end

  # Convention used by {Message#reply} to choose which To recipient acted as
  # the actual receiving business identity (for example the archive queue when
  # To lists both intake and archive queues).
  #
  # The resolver never mutates the source message and never delivers mail; it
  # only reads the To candidates and optional envelope evidence and returns a
  # {ReceivingIdentityResolution}.
  module ReceivingIdentity
    NOT_IN_CANDIDATES = 'declared_identity_not_in_recipients'
    ENVELOPE_CONFLICT = 'envelope_identity_conflict'
    ENVELOPE_VERIFIED = 'envelope_verified'
    APPLICATION_DECLARED = 'application_declared'
    LEGACY_FIRST_TO = 'legacy_first_to'

    CONVENTION_KEYS = {
      'receiving_identity' => :declared,
      'receiving_alias'    => :declared,
      'receiving'          => :declared,
      'receiving_display_name' => :display_name,
      'display_name'       => :display_name,
      'envelope_to'        => :envelope,
      'envelope_recipients' => :envelope
    }.freeze

    # Removes the receiving-identity convention keys from the positional args
    # that +Message#reply+ forwards to +init_with_hash+, so they are never
    # interpreted as mail headers. Returns the extracted convention as a Hash
    # with +:declared+, +:display_name+ and +:envelope+ entries.
    def self.extract_convention!(args)
      convention = {}
      Array(args).each do |arg|
        next unless arg.is_a?(Hash)
        arg.each_key do |key|
          normalized = key.to_s.tr('-', '_').downcase
          target = CONVENTION_KEYS[normalized]
          next unless target
          value = arg.delete(key)
          next if value.nil? || (value.respond_to?(:empty?) && value.empty?)
          convention[target] = value
        end
      end
      convention
    end

    # Ordered candidates from the message's To header.
    def self.candidates_for(message)
      field = message[:to]
      return [] unless field
      if field.respond_to?(:receiving_candidates)
        Array(field.receiving_candidates)
      elsif field.respond_to?(:addrs)
        Array(field.addrs).each_with_index.map do |address, index|
          ReceivingCandidate.new(index, address.address, address.display_name, address.format)
        end
      else
        []
      end
    end

    def self.default_resolution(candidates)
      ReceivingIdentityResolution.new(
        status: :default,
        candidates: candidates,
        selected: candidates.first,
        reason_codes: [LEGACY_FIRST_TO]
      )
    end

    # Resolves +declared+ (an address, an alias or a full phrase such as
    # "档案队列 <archive@example.test>") against the ordered +candidates+.
    # +display_name+ optionally gives the application's disambiguation
    # instruction when one address appears with several display names.
    # +envelope+ is explicit envelope recipient evidence (String or Array);
    # nil/empty means no envelope evidence is available this round.
    def self.resolve(candidates:, declared:, display_name: nil, envelope: nil)
      raw = declared.to_s.strip
      sel_address, sel_display = selector_parts(raw)
      envelope_addresses = normalize_address_list(envelope)
      matches = rank_matches(candidates, sel_address, sel_display, raw, display_name)

      if matches.empty?
        return ReceivingIdentityResolution.new(
          status: :needs_review,
          candidates: candidates,
          declared: raw,
          declared_display_name: display_name,
          envelope_addresses: envelope_addresses,
          reason_codes: [NOT_IN_CANDIDATES]
        )
      end

      selected = matches.first
      if envelope_addresses.any? && !envelope_addresses.include?(normalize_address(selected.address))
        return ReceivingIdentityResolution.new(
          status: :needs_review,
          candidates: candidates,
          declared: raw,
          declared_display_name: display_name,
          selected: selected,
          envelope_addresses: envelope_addresses,
          reason_codes: [ENVELOPE_CONFLICT]
        )
      end

      reason = envelope_addresses.any? ? ENVELOPE_VERIFIED : APPLICATION_DECLARED
      ReceivingIdentityResolution.new(
        status: :selected,
        candidates: candidates,
        declared: raw,
        declared_display_name: display_name,
        selected: selected,
        envelope_addresses: envelope_addresses,
        reason_codes: [reason]
      )
    end

    def self.explanation_for(resolution)
      case resolution.status
      when :default
        '未指定接件身份约定，沿用 Mail.reply 默认路径：以 To 列表第一个地址作为草稿发件身份。'
      when :selected
        if resolution.reason_codes.include?(ENVELOPE_VERIFIED)
          "应用声明的接件身份 #{resolution.selected.formatted} 与实际信封收件人一致，草稿以该身份发出。"
        else
          "本轮没有信封证据，按应用给出的接件候选 #{resolution.selected.formatted} 生成草稿。"
        end
      when :needs_review
        parts = resolution.reason_codes.map { |code| reason_text(code, resolution) }
        "接件身份待核对：#{parts.join('；')}。按 To 顺序的实际候选为：" \
          "#{resolution.candidate_addresses.join(', ')}。该草稿不生成可发送版本，等待经办确认。"
      else
        '接件身份状态未知，等待经办确认。'
      end
    end

    def self.reason_text(code, resolution)
      case code
      when NOT_IN_CANDIDATES
        "应用声明的别名 #{resolution.declared.inspect} 不在实际 To 候选中"
      when ENVELOPE_CONFLICT
        "应用声明 #{resolution.declared.inspect}（候选 #{resolution.selected && resolution.selected.address}）" \
          "与实际信封收件人 #{resolution.envelope_addresses.join(', ')} 矛盾"
      else
        code.to_s
      end
    end

    def self.selector_parts(raw)
      return [nil, nil] if raw.empty?
      address = nil
      display = nil
      begin
        parsed = Mail::Address.new(raw)
        address = parsed.address.to_s.strip.downcase unless parsed.address.to_s.empty?
        display = normalize_phrase(parsed.display_name) if parsed.display_name
      rescue StandardError
        address = nil
      end
      [address, display || normalize_phrase(raw)]
    end

    def self.rank_matches(candidates, sel_address, sel_display, raw, display_instruction)
      scored = candidates.map do |candidate|
        score = match_score(candidate, sel_address, sel_display, raw, display_instruction)
        [score, candidate.position, candidate]
      end
      scored.select { |score, _, _| score.positive? }
            .sort_by { |score, position, _| [-score, position] }
            .map { |_, _, candidate| candidate }
    end

    def self.match_score(candidate, sel_address, sel_display, raw, display_instruction)
      candidate_address = normalize_address(candidate.address)
      candidate_display = normalize_phrase(candidate.display_name)
      instruction = normalize_phrase(display_instruction)

      if !instruction.empty?
        return candidate_display == instruction ? 3 : 0
      end

      address_hit = sel_address && !sel_address.empty? && candidate_address == sel_address
      phrase_hit = !sel_display.nil? && !sel_display.empty? && candidate_display == sel_display
      raw_address_hit = !raw.empty? && candidate_address == normalize_address(raw)
      raw_phrase_hit = !raw.empty? && candidate_display == normalize_phrase(raw)

      score = 0
      score += 2 if address_hit || raw_address_hit
      score += 1 if phrase_hit || raw_phrase_hit
      score
    end

    def self.normalize_address_list(value)
      return [] if value.nil?
      Array(value).map { |item| normalize_address(item) }.compact.reject(&:empty?).uniq
    end

    def self.normalize_address(value)
      return nil if value.nil?
      address =
        case value
        when Mail::Address then value.address.to_s
        else Mail::Address.new(value.to_s).address.to_s
        end
      address.strip.downcase
    rescue StandardError
      value.to_s.strip.downcase
    end

    def self.normalize_phrase(value)
      value.to_s.strip.gsub(/\s+/, ' ').downcase
    end
  end
end
