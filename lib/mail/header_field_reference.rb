# encoding: utf-8
# frozen_string_literal: true

module Mail
  class Header
    # Raised when a caller asks to update a position that does not exist.
    class UnknownPositionError < StandardError
    end

    # Raised when a bare header name matches more than one field and the
    # caller did not say which occurrence should be changed.
    class AmbiguousFieldError < StandardError
    end

    # Raised by bang versions of the reference update methods when the
    # selected field is no longer part of the header.
    class OriginalCandidateChangedError < StandardError
      attr_reader :receipt

      def initialize(receipt = nil)
        @receipt = receipt
        super('original candidate changed')
      end
    end

    OriginalFieldChangedError = OriginalCandidateChangedError
    CandidateChangedError = OriginalCandidateChangedError
    OriginalSelectionChangedError = OriginalCandidateChangedError
    OriginalFieldReplacedError = OriginalCandidateChangedError
    OriginalRecordChangedError = OriginalCandidateChangedError
    StaleFieldError = OriginalCandidateChangedError
    FieldReplacedError = OriginalCandidateChangedError
    SourceChangedError = OriginalCandidateChangedError

    # The result of updating one exact header field.
    #
    # It behaves like a small Hash containing +position+ and +value+ so it
    # can be consumed by code that expects a receipt Hash, while also exposing
    # named readers for the surrounding provenance information.
    class UpdateReceipt < Hash
      attr_reader :status, :name, :field, :original_position,
                  :current_position, :occurrence, :requested_value,
                  :original_value, :current_value, :source_token

      def initialize(status:, position:, value:, name: nil, field: nil,
                     current_position: nil, occurrence: nil,
                     requested_value: nil, original_value: nil,
                     current_value: nil, source_token: nil)
        super()
        @status = status
        @name = name
        @field = field
        @original_position = position
        @current_position = current_position
        @occurrence = occurrence
        @requested_value = requested_value
        @original_value = original_value
        @current_value = current_value
        @source_token = source_token

        self[:position] = position
        self[:value] = value
      end

      def self.updated(position:, value:, **options)
        new(status: :updated, position: position, value: value, **options)
      end

      def self.stale(position:, value: nil, **options)
        new(status: :original_candidate_changed, position: position, value: value, **options)
      end

      def position
        self[:position]
      end

      def index
        original_position
      end

      def value
        self[:value]
      end

      def final_value
        value
      end

      def new_value
        value
      end

      def old_value
        original_value
      end

      def modified_position
        current_position
      end

      def original_candidate_changed?
        stale?
      end

      def stale?
        status == :original_candidate_changed
      end

      def applied?
        status == :updated
      end

      def success?
        applied?
      end

      def ok?
        applied?
      end

      def updated?
        applied?
      end

      def changed?
        applied?
      end

      def error
        stale? ? 'original candidate changed' : nil
      end

      def message
        error
      end

      def reason
        error
      end

      def status_name
        status.to_s
      end

      def to_s
        stale? ? error : value.to_s
      end

      def source_in(header)
        header.field_by_token(source_token)
      end
      alias source_field_in source_in

      def reference_in(header)
        header.field_reference_by_token(source_token)
      end

      def confirm_from(header)
        field = source_in(header)
        field && field.value == value
      end
      alias matches_source_in? confirm_from

      def [](key)
        case key
        when :index
          original_position
        when :original_position, :position
          super(:position)
        when :current_position
          current_position
        when :modified_position
          current_position
        when :occurrence
          occurrence
        when :status
          status
        when :status_name
          status_name
        when :error, :message, :reason
          error
        when :name
          name
        when :requested_value
          requested_value
        when :new_value, :final_value
          value
        when :original_value
          original_value
        when :old_value
          original_value
        when :current_value
          current_value
        when :source_token
          source_token
        when :field
          field
        when :value
          super(:value)
        when 'index'
          original_position
        when 'original_position', 'position'
          super(:position)
        when 'current_position'
          current_position
        when 'modified_position'
          current_position
        when 'occurrence'
          occurrence
        when 'status'
          status
        when 'status_name'
          status_name
        when 'error', 'message', 'reason'
          error
        when 'name'
          name
        when 'requested_value'
          requested_value
        when 'new_value', 'final_value'
          value
        when 'original_value'
          original_value
        when 'old_value'
          original_value
        when 'current_value'
          current_value
        when 'source_token'
          source_token
        when 'field'
          field
        when 'value'
          super(:value)
        else
          super
        end
      end
    end

    # A stable reference to one exact Mail::Field in a Header.
    #
    # The reference follows the field object, not the numbered occurrence of
    # its name. Inserting another field with the same name before it does not
    # change which field will be updated. If the original field object is
    # removed or replaced, updates report that the original candidate changed.
    class FieldReference
      attr_reader :header, :field, :position, :occurrence, :name,
                  :value_at_selection, :source_token

      def initialize(header, field, position:, occurrence:)
        @header = header
        @field = field
        @position = position
        @occurrence = occurrence
        @name = field.name
        @value_at_selection = safe_value(field)
        @source_token = field.source_token
      end

      def value
        field.value
      end

      def original_value
        value_at_selection
      end

      def original_position
        position
      end

      def index
        position
      end

      def current_position
        header.field_position(field)
      end

      def field_position
        current_position
      end

      def stale?
        current_position.nil?
      end

      def update(value, **options)
        header.update_field(self, value, **options)
      end
      alias replace update
      alias assign update

      def update!(value, **options)
        result = update(value, **options)
        raise OriginalCandidateChangedError.new(result) if result.stale?
        result
      end
      alias replace! update!
      alias assign! update!

      def matches?(other)
        return false unless other
        return true if other.equal?(field)
        return false unless source_token

        other.respond_to?(:source_token) && other.source_token == source_token
      end

      def reference_in(header)
        field = header.field_by_token(source_token)
        return nil unless field

        field.remember_selection!(
          position: field.position,
          occurrence: header.fields.occurrence_index(field)
        ) if field.respond_to?(:remember_selection!)
        field.reference
      end

      def update_in(header, value, **options)
        header.update_field(self, value, **options)
      end

      def ==(other)
        other.is_a?(self.class) &&
          header.equal?(other.header) &&
          field.equal?(other.field)
      end

      def inspect
        "#<#{self.class.name} #{name.inspect} position=#{position.inspect} " \
          "occurrence=#{occurrence.inspect} value=#{safe_value(field).inspect}>"
      end

      private

      def safe_value(field)
        field.value
      rescue StandardError
        nil
      end
    end

    FieldSelection = FieldReference
    HeaderFieldReference = FieldReference
    FieldUpdateReceipt = UpdateReceipt
    HeaderUpdateReceipt = UpdateReceipt
  end
end
