# encoding: utf-8
# frozen_string_literal: true

require 'digest'
require 'mail/constants'
require 'mail/utilities'

module Mail
  # An ordered, lossless view of an RFC 3464 message/delivery-status body.
  #
  # Unlike Part#delivery_status_data, this parser keeps the per-message block
  # separate from each per-recipient block.  It also keeps the original field
  # text, including folding and extension fields, so a subset of the report can
  # be emitted as a new standalone message/delivery-status part.
  class DeliveryStatusReport
    include Enumerable

    class Error < StandardError; end
    class InvalidSelection < Error; end
    class GenerationError < Error; end

    FIELD_NAMES = %w[
      Reporting-MTA
      Original-Envelope-Id
      Arrival-Date
      DSN-Gateway
      Received-From-MTA
      Original-Recipient
      Final-Recipient
      Action
      Status
      Remote-MTA
      Diagnostic-Code
      Last-Attempt-Date
      Final-Log-ID
      Will-Retain-Message-Before
    ].freeze

    MESSAGE_FIELD_NAMES = %w[
      Reporting-MTA
      Original-Envelope-Id
      Arrival-Date
      DSN-Gateway
      Received-From-MTA
    ].freeze

    RECIPIENT_FIELD_NAMES = %w[
      Original-Recipient
      Final-Recipient
      Action
      Status
      Remote-MTA
      Diagnostic-Code
      Last-Attempt-Date
      Final-Log-ID
      Will-Retain-Message-Before
    ].freeze

    FIELD_NAME_LOOKUP = FIELD_NAMES.each_with_object({}) do |name, lookup|
      lookup[name.downcase] = name
    end.freeze

    # A single delivery-status field.  Missing fields are represented by a
    # Field object with state :missing rather than by nil, so callers can tell
    # "not supplied" apart from "supplied with an empty value".
    class Field
      attr_reader :name, :value, :raw, :state, :reason

      def initialize(name, value, raw, state, reason = nil)
        @name = name
        @value = value
        @raw = raw
        @state = state
        @reason = reason
      end

      def self.missing(name)
        new(DeliveryStatusReport.canonical_field_name(name), nil, '', :missing)
      end

      def self.from_lines(lines)
        raw = lines.join(Constants::CRLF)
        first_line = lines.first.to_s
        match = /\A([!-9;-~]+):(.*)\z/.match(first_line)

        unless match
          return new(nil, first_line, raw, :malformed, 'invalid delivery-status field line')
        end

        name = match[1]
        body_parts = [match[2].sub(/\A[ \t]+/, '')]
        lines.drop(1).each do |line|
          body_parts << line.sub(/\A[ \t]+/, '')
        end
        value = body_parts.join(' ').strip

        if value.empty?
          new(name, '', raw, :empty)
        elsif reason = DeliveryStatusReport.invalid_value_reason(name, value)
          new(name, value, raw, :malformed, reason)
        else
          new(name, value, raw, :valid)
        end
      end

      def canonical_name
        DeliveryStatusReport.canonical_field_name(name)
      end

      def valid?
        state == :valid
      end
      alias_method :ok?, :valid?

      def present?
        state != :missing
      end
      alias_method :exists?, :present?

      def well_formed?
        state == :valid || state == :empty
      end

      def empty?
        state == :empty
      end

      def malformed?
        state == :malformed
      end
      alias_method :invalid?, :malformed?

      def missing?
        state == :missing
      end

      def errors
        reason ? [reason] : []
      end

      def error
        reason
      end

      def unfolded_value
        value
      end
      alias_method :unfolded, :unfolded_value
      alias_method :validity, :state
      alias_method :status, :state

      def to_s
        missing? ? '' : value.to_s
      end

      def encoded
        missing? ? '' : raw
      end
      alias_method :to_header, :encoded

      def to_h
        {
          name: name,
          value: value,
          state: state,
          raw: raw,
          reason: reason
        }
      end

      def ==(other)
        case other
        when Field
          name == other.name && value == other.value &&
            state == other.state && raw == other.raw
        when nil
          missing?
        else
          !missing? && value == other
        end
      end
    end

    # Common behaviour for the per-message and per-recipient blocks.
    class Segment
      include Enumerable

      attr_reader :raw, :fields, :report

      def initialize(raw, report = nil)
        @raw = raw.to_s
        @report = report
        @fields = DeliveryStatusReport.parse_fields(@raw)
      end

      def each(&block)
        fields.each(&block)
      end

      def raw_source
        raw
      end

      def to_s
        raw
      end
      alias_method :source, :raw_source

      def header_fields
        fields
      end

      def field_names
        fields.map(&:name).compact
      end

      def fields_named(name)
        wanted = DeliveryStatusReport.normalize_field_name(name)
        fields.select { |field| field.name && DeliveryStatusReport.normalize_field_name(field.name) == wanted }
      end
      alias_method :all_fields, :fields_named

      def field(name)
        fields_named(name).first || Field.missing(name)
      end
      alias_method :[], :field

      def value(name)
        field(name).missing? ? nil : field(name).value
      end

      def field_state(name)
        field(name).state
      end

      def malformed_fields
        fields.select(&:malformed?)
      end

      def empty_fields
        fields.select(&:empty?)
      end

      def valid?
        malformed_fields.empty?
      end
    end

    # The per-message fields at the start of a delivery-status body.
    class MessageReport < Segment
      MESSAGE_VALUE_METHODS = {
        reporting_mta: 'Reporting-MTA',
        original_envelope_id: 'Original-Envelope-Id',
        arrival_date: 'Arrival-Date',
        dsn_gateway: 'DSN-Gateway',
        received_from_mta: 'Received-From-MTA'
      }.freeze

      MESSAGE_VALUE_METHODS.each do |method_name, field_name|
        define_method(method_name) { value(field_name) }
        define_method("#{method_name}_field") { field(field_name) }
      end
    end

    # One per-recipient block.  The block is deliberately retained verbatim so
    # it can be emitted without changing field order, folding, or extensions.
    class RecipientReport < Segment
      attr_reader :index, :id

      def initialize(raw, report, index, id)
        super(raw, report)
        @index = index
        @id = id
      end

      def report_id
        report.id
      end

      def ordinal
        index + 1
      end
      alias_method :position, :ordinal

      def path
        [ordinal]
      end

      def identifier
        id
      end
      alias_method :recipient_id, :identifier
      alias_method :segment_id, :identifier
      alias_method :key, :identifier

      def final_recipient
        value('Final-Recipient')
      end
      alias_method :final_recipient_value, :final_recipient

      def original_recipient
        value('Original-Recipient')
      end
      alias_method :original_recipient_value, :original_recipient

      def action
        value('Action')
      end
      alias_method :action_value, :action

      def status
        value('Status')
      end
      alias_method :error_status, :status
      alias_method :status_value, :status

      def diagnostic_code
        value('Diagnostic-Code')
      end
      alias_method :diagnostic_code_value, :diagnostic_code

      def diagnostic_codes
        fields_named('Diagnostic-Code').map(&:value)
      end

      def bounced?
        /failed/i.match?(action.to_s)
      end

      def retryable?
        status.nil? || !/^5/.match?(status)
      end

      def remote_mta
        value('Remote-MTA')
      end
      alias_method :remote_mta_value, :remote_mta

      def last_attempt_date
        value('Last-Attempt-Date')
      end

      def final_log_id
        value('Final-Log-ID')
      end

      def will_retain_message_before
        value('Will-Retain-Message-Before')
      end

      def final_recipient_field
        field('Final-Recipient')
      end

      def original_recipient_field
        field('Original-Recipient')
      end

      def action_field
        field('Action')
      end

      def status_field
        field('Status')
      end
      alias_method :error_status_field, :status_field

      def diagnostic_code_field
        field('Diagnostic-Code')
      end

      def remote_mta_field
        field('Remote-MTA')
      end

      def last_attempt_date_field
        field('Last-Attempt-Date')
      end

      def final_log_id_field
        field('Final-Log-ID')
      end

      def address
        DeliveryStatusReport.address_from(final_recipient || original_recipient)
      end
      alias_method :recipient_address, :address

      def final_recipient_address
        DeliveryStatusReport.address_from(final_recipient)
      end

      def original_recipient_address
        DeliveryStatusReport.address_from(original_recipient)
      end

      def complete?
        field('Final-Recipient').valid? && field('Action').valid? && field('Status').valid?
      end

      def missing_field?(name)
        field(name).missing?
      end

      def malformed_field?(name)
        field(name).malformed?
      end

      def empty_field?(name)
        field(name).empty?
      end

      def selection
        report.select(self)
      end

      def to_part
        report.build_part(self)
      end

      def to_h
        {
          id: id,
          index: index,
          path: path,
          raw: raw,
          fields: fields.map(&:to_h)
        }
      end
    end

    # An immutable, report-bound set of recipient blocks.
    class Selection
      include Enumerable

      attr_reader :report, :recipient_reports

      def initialize(report, recipient_reports)
        @report = report
        @recipient_reports = recipient_reports.freeze
      end

      def each(&block)
        recipient_reports.each(&block)
      end

      def recipients
        recipient_reports
      end

      def ids
        recipient_reports.map(&:id)
      end
      alias_method :recipient_ids, :ids
      alias_method :selected_recipients, :recipients

      def report_id
        report.id
      end
      alias_method :owner_id, :report_id

      def size
        recipient_reports.size
      end
      alias_method :length, :size

      def empty?
        recipient_reports.empty?
      end

      def to_a
        recipient_reports.dup
      end

      def to_part
        report.build_part(self)
      end

      def belongs_to?(other_report)
        report.equal?(other_report)
      end
      alias_method :valid_for?, :belongs_to?
    end

    class << self
      def parse(raw_source)
        new(raw_source)
      end

      def from_part(part)
        new(part.body.raw_source, part: part)
      end

      def canonical_field_name(name)
        return nil if name.nil?
        FIELD_NAME_LOOKUP[name.to_s.tr('_', '-').downcase] || name.to_s.tr('_', '-')
      end

      def normalize_field_name(name)
        name.to_s.tr('_', '-').downcase
      end

      def address_from(value)
        return nil if value.nil?
        parts = value.split(';', 2)
        return value.strip if parts.size == 1
        parts[1].to_s.strip.sub(/\A<(.+)>\z/, '\1')
      end

      def invalid_value_reason(name, value)
        case normalize_field_name(name)
        when 'action'
          unless /\A(?:failed|delayed|delivered|relayed|expanded|x-[^\s]+)\z/i.match?(value)
            return 'invalid Action value'
          end
        when 'status'
          unless /\A[2-5]\.\d{1,3}\.\d{1,3}\z/.match?(value)
            return 'invalid Status value'
          end
        when 'final-recipient', 'original-recipient',
             'reporting-mta', 'remote-mta', 'received-from-mta',
             'diagnostic-code', 'dsn-gateway'
          left, right = value.split(';', 2)
          if right.nil? || left.to_s.strip.empty? || right.to_s.strip.empty?
            return "invalid #{canonical_field_name(name)} value"
          end
        end
        nil
      end

      def parse_fields(raw)
        return [] if raw.empty?

        chunks = []
        current = nil

        raw.split(Constants::CRLF, -1).each do |line|
          if /\A[ \t]/.match?(line)
            if current
              current << line
            else
              chunks << [line]
            end
          else
            current = [line]
            chunks << current
          end
        end

        chunks.map { |lines| Field.from_lines(lines) }
      end

      def split_blocks(raw)
        source = Utilities.to_crlf(raw.to_s)
        source = source.sub(/\A(?:\r\n)+/, '')
        source = source.sub(/(?:\r\n)+\z/, '')
        return [] if source.empty?

        source.split(/(?:\r\n[ \t]*){2,}/).reject { |block| block.strip.empty? }
      end

      def message_field_block?(block)
        block.split(Constants::CRLF).any? do |line|
          /\A(?:#{MESSAGE_FIELD_NAMES.map { |n| Regexp.escape(n) }.join('|')}):/i.match?(line)
        end
      end

      def recipient_field_block?(block)
        block.split(Constants::CRLF).any? do |line|
          /\A(?:#{RECIPIENT_FIELD_NAMES.map { |n| Regexp.escape(n) }.join('|')}):/i.match?(line)
        end
      end
    end

    attr_reader :raw_source, :id, :message_report, :parent_message, :part,
                :recipient_reports, :unparsed_segments
    alias_method :message, :message_report
    alias_method :raw, :raw_source
    alias_method :source_part, :part
    alias_method :message_segment, :message_report
    alias_method :per_message, :message_report
    alias_method :message_fields_report, :message_report

    def initialize(raw_source, message: nil, part: nil)
      @raw_source = normalize_raw_source(raw_source)
      @parent_message = message
      @part = part
      @id = Digest::SHA256.hexdigest(@raw_source)
      @identity = Object.new
      parse
    end

    def parse
      blocks = self.class.split_blocks(raw_source)
      message_index = blocks.index { |block| self.class.message_field_block?(block) }

      if message_index.nil?
        if blocks.empty?
          message_index = -1
        elsif self.class.recipient_field_block?(blocks.first)
          message_index = -1
        else
          message_index = 0
        end
      end

      @unparsed_segments = blocks[0...message_index].map do |block|
        MessageReport.new(block, self)
      end

      @message_report =
        if message_index >= 0
          MessageReport.new(blocks[message_index], self)
        else
          MessageReport.new('', self)
        end

      recipient_blocks = message_index >= 0 ? blocks[(message_index + 1)..-1].to_a : blocks
      @recipient_reports = recipient_blocks.each_with_index.map do |block, index|
        RecipientReport.new(block, self, index, recipient_id_for(index))
      end
    end

    def message_fields
      message_report.fields
    end
    alias_method :per_message_fields, :message_fields
    alias_method :message_headers, :message_fields

    def field(name)
      message_report.field(name)
    end

    def value(name)
      message_report.value(name)
    end

    def message_field(name)
      message_report.field(name)
    end

    def message_value(name)
      message_report.value(name)
    end

    def reporting_mta
      message_report.reporting_mta
    end

    def reporting_mta_field
      message_report.reporting_mta_field
    end

    def original_envelope_id
      message_report.original_envelope_id
    end

    def original_envelope_id_field
      message_report.original_envelope_id_field
    end

    def arrival_date
      message_report.arrival_date
    end

    def arrival_date_field
      message_report.arrival_date_field
    end

    def dsn_gateway
      message_report.dsn_gateway
    end

    def dsn_gateway_field
      message_report.dsn_gateway_field
    end

    def received_from_mta
      message_report.received_from_mta
    end

    def received_from_mta_field
      message_report.received_from_mta_field
    end

    def recipients
      recipient_reports
    end
    alias_method :reports, :recipient_reports
    alias_method :segments, :recipient_reports
    alias_method :ordered_recipients, :recipient_reports

    def each(&block)
      recipient_reports.each(&block)
    end

    def size
      recipient_reports.size
    end
    alias_method :length, :size

    def empty?
      recipient_reports.empty?
    end

    def to_s
      raw_source
    end

    def [](selector)
      resolve_selector(selector)
    end

    def recipient(selector)
      resolve_selector(selector)
    end
    alias_method :find_recipient, :recipient
    alias_method :recipient_report, :recipient

    def recipient_at(index)
      recipient_reports[index]
    end

    def fetch_recipient(selector)
      resolve_selector(selector) ||
        raise(InvalidSelection, "recipient #{selector.inspect} does not belong to this report")
    end

    def recipients_for_address(address)
      normalized = address.to_s.downcase
      recipient_reports.select { |recipient| recipient.address.to_s.downcase == normalized }
    end

    def recipient_by_id(id)
      recipient_reports.detect { |recipient| recipient.id == id.to_s }
    end
    alias_method :find_by_id, :recipient_by_id

    def select(*selectors)
      flat = []
      selectors.flatten.each do |selector|
        if selector.is_a?(Selection)
          validate_selection!(selector)
          flat.concat(selector.recipient_reports)
        else
          flat << selector
        end
      end

      flat = recipient_reports if flat.empty? && selectors.empty?
      selected = flat.map { |selector| resolve_selector!(selector) }
      selected = selected.each_with_object([]) do |recipient, unique|
        unique << recipient unless unique.any? { |item| item.equal?(recipient) }
      end
      selected.sort_by!(&:index)

      Selection.new(self, selected)
    end
    alias_method :select_recipients, :select
    alias_method :select_recipient_reports, :select

    def selection(*selectors)
      select(*selectors)
    end

    def build_part(*selectors)
      selected =
        if selectors.length == 1 && selectors.first.is_a?(Selection)
          selection = validate_selection!(selectors.first)
          selection.recipient_reports
        else
          select(*selectors).recipient_reports
        end

      verify_selected_recipients!(selected)
      body = render_body(selected)
      verify_rendered_body!(body, selected)

      Mail::Part.new("Content-Type: message/delivery-status#{Constants::CRLF}#{Constants::CRLF}#{body}")
    rescue Error
      raise
    rescue => error
      raise GenerationError, "could not build delivery-status part: #{error.class}: #{error.message}"
    end
    alias_method :to_part, :build_part
    alias_method :delivery_status_part, :build_part
    alias_method :build_delivery_status_part, :build_part
    alias_method :part_for, :build_part
    alias_method :delivery_status_part_for, :build_part
    alias_method :to_delivery_status_part, :build_part
    alias_method :build, :build_part

    def identity
      @identity
    end

    def inspect
      "#<#{self.class} recipients=#{recipient_reports.size} message_fields=#{message_fields.size}>"
    end

    Recipient = RecipientReport
    PerMessage = MessageReport
    FieldValue = Field

    private

    def recipient_id_for(index)
      "#{id}:#{index + 1}"
    end

    def normalize_raw_source(source)
      if source.respond_to?(:delivery_status_mime_type?) && source.delivery_status_mime_type?
        source.body.raw_source
      elsif source.respond_to?(:mime_type) && /^message$/i.match?(source.main_type.to_s) &&
            /^delivery-status$/i.match?(source.sub_type.to_s)
        source.body.raw_source
      elsif source.respond_to?(:delivery_status_part) && source.delivery_status_part
        source.delivery_status_part.body.raw_source
      elsif source.respond_to?(:delivery_status_report) && source.delivery_status_report
        source.delivery_status_report.raw_source
      else
        source.to_s
      end
    end

    def resolve_selector(selector)
      case selector
      when RecipientReport
        selector.report.equal?(self) ? selector : nil
      when Selection
        selector.report.equal?(self) ? selector.recipient_reports : nil
      when Field
        nil
      when Integer
        recipient_reports[selector]
      when String, Symbol
        selector = selector.to_s
        recipient_reports.detect { |recipient| recipient.id == selector } ||
          recipient_reports.detect { |recipient| recipient.ordinal.to_s == selector }
      else
        if selector.respond_to?(:to_str)
          resolve_selector(selector.to_str)
        end
      end
    end

    def resolve_selector!(selector)
      resolved = resolve_selector(selector)
      return resolved if resolved

      raise InvalidSelection, "recipient selection #{selector.inspect} does not belong to this report"
    end

    def validate_selection!(selection)
      unless selection.is_a?(Selection) && selection.report.equal?(self)
        raise InvalidSelection, 'recipient selection belongs to a different delivery-status report'
      end
      verify_selected_recipients!(selection.recipient_reports)
      selection
    end

    def verify_selected_recipients!(selected)
      selected.each do |recipient|
        unless recipient.is_a?(RecipientReport) && recipient.report.equal?(self)
          raise InvalidSelection, 'recipient selection belongs to a different delivery-status report'
        end
        unless recipient_reports.any? { |candidate| candidate.equal?(recipient) }
          raise InvalidSelection, 'recipient selection does not belong to this delivery-status report'
        end
      end
    end

    def render_body(selected)
      blocks = []
      blocks << message_report.raw unless message_report.raw.empty?
      selected.each { |recipient| blocks << recipient.raw unless recipient.raw.empty? }
      body = blocks.join("#{Constants::CRLF}#{Constants::CRLF}")
      body.empty? ? body : "#{body}#{Constants::CRLF}"
    end

    def verify_rendered_body!(body, selected)
      rendered = self.class.new(body)
      unless rendered.message_report.raw == message_report.raw
        raise GenerationError, 'generated delivery-status part changed the per-message fields'
      end
      unless rendered.recipient_reports.map(&:raw) == selected.map(&:raw)
        raise GenerationError, 'generated delivery-status part did not preserve the selected recipient reports'
      end
    end
  end

  DeliveryStatus = DeliveryStatusReport unless const_defined?(:DeliveryStatus, false)
  DeliveryStatus.const_set(:Report, DeliveryStatusReport) unless DeliveryStatus.const_defined?(:Report, false)
  DeliveryStatus.const_set(:Message, DeliveryStatusReport::MessageReport) unless DeliveryStatus.const_defined?(:Message, false)
  DeliveryStatus.const_set(:Recipient, DeliveryStatusReport::RecipientReport) unless DeliveryStatus.const_defined?(:Recipient, false)
  DeliveryStatus.const_set(:Field, DeliveryStatusReport::Field) unless DeliveryStatus.const_defined?(:Field, false)
  DeliveryStatus.const_set(:Selection, DeliveryStatusReport::Selection) unless DeliveryStatus.const_defined?(:Selection, false)
end
