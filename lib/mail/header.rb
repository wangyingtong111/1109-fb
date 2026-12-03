# encoding: utf-8
# frozen_string_literal: true
require 'mail/constants'
require 'mail/utilities'

module Mail
  # Provides access to a header object.
  #
  # ===Per RFC2822
  #
  #  2.2. Header Fields
  #
  #   Header fields are lines composed of a field name, followed by a colon
  #   (":"), followed by a field body, and terminated by CRLF.  A field
  #   name MUST be composed of printable US-ASCII characters (i.e.,
  #   characters that have values between 33 and 126, inclusive), except
  #   colon.  A field body may be composed of any US-ASCII characters,
  #   except for CR and LF.  However, a field body may contain CRLF when
  #   used in header "folding" and  "unfolding" as described in section
  #   2.2.3.  All field bodies MUST conform to the syntax described in
  #   sections 3 and 4 of this standard.
  class Header
    include Enumerable

    @@maximum_amount = 1000

    # Large amount of headers in Email might create extra high CPU load
    # Use this parameter to limit number of headers that will be parsed by
    # mail library.
    # Default: 1000
    def self.maximum_amount
      @@maximum_amount
    end

    def self.maximum_amount=(value)
      @@maximum_amount = value
    end

    attr_reader :raw_source, :charset, :last_update_receipt

    # Creates a new header object.
    #
    # Accepts raw text or nothing.  If given raw text will attempt to parse
    # it and split it into the various fields, instantiating each field as
    # it goes.
    #
    # If it finds a field that should be a structured field (such as content
    # type), but it fails to parse it, it will simply make it an unstructured
    # field and leave it alone.  This will mean that the data is preserved but
    # no automatic processing of that field will happen.  If you find one of
    # these cases, please make a patch and send it in, or at the least, send
    # me the example so we can fix it.
    def initialize(header_text = nil, charset = nil)
      @charset = charset
      @raw_source = ::Mail::Utilities.to_crlf(header_text).lstrip
      @last_update_receipt = nil
      split_header if header_text
    end

    def initialize_copy(original)
      super
      if @fields
        duplicated_fields = @fields.map(&:dup)
        @fields = Mail::FieldList.new
        @fields.header = self
        @fields.concat(duplicated_fields)
        duplicated_fields.each { |field| field.field_list = @fields }
      end
      @last_update_receipt = nil
    end

    # Returns an array of all the fields in the header in order that they
    # were read in.
    def fields
      @fields ||= FieldList.new
      @fields.header = self
      @fields
    end

    #  3.6. Field definitions
    #
    #   It is important to note that the header fields are not guaranteed to
    #   be in a particular order.  They may appear in any order, and they
    #   have been known to be reordered occasionally when transported over
    #   the Internet.  However, for the purposes of this standard, header
    #   fields SHOULD NOT be reordered when a message is transported or
    #   transformed.  More importantly, the trace header fields and resent
    #   header fields MUST NOT be reordered, and SHOULD be kept in blocks
    #   prepended to the message.  See sections 3.6.6 and 3.6.7 for more
    #   information.
    #
    # Populates the fields container with Field objects in the order it
    # receives them in.
    #
    # Acceps an array of field string values, for example:
    #
    #  h = Header.new
    #  h.fields = ['From: mikel@me.com', 'To: bob@you.com']
    def fields=(unfolded_fields)
      @fields = Mail::FieldList.new
      @fields.header = self

      if unfolded_fields.size > self.class.maximum_amount
        Kernel.warn "WARNING: More than #{self.class.maximum_amount} header fields; only using the first #{self.class.maximum_amount} and ignoring the rest"
        unfolded_fields = unfolded_fields.slice(0...self.class.maximum_amount)
      end

      unfolded_fields.each do |field|
        if field = Field.parse(field, charset)
          @fields.add_field field
        end
      end
    end

    def errors
      @fields.map(&:errors).flatten(1)
    end

    #  3.6. Field definitions
    #
    #   The following table indicates limits on the number of times each
    #   field may occur in a message header as well as any special
    #   limitations on the use of those fields.  An asterisk next to a value
    #   in the minimum or maximum column indicates that a special restriction
    #   appears in the Notes column.
    #
    #   <snip table from 3.6>
    #
    # As per RFC, many fields can appear more than once, we will return a string
    # of the value if there is only one header, or if there is more than one
    # matching header, will return an array of values in order that they appear
    # in the header ordered from top to bottom.
    #
    # Example:
    #
    #  h = Header.new
    #  h.fields = ['To: mikel@me.com', 'X-Mail-SPAM: 15', 'X-Mail-SPAM: 20']
    #  h['To']          #=> 'mikel@me.com'
    #  h['X-Mail-SPAM'] #=> ['15', '20']
    def [](name)
      case name
      when Integer
        fields[name]
      when Mail::Field
        field = resolve_field_selector(name)
        remember_field_selection(field)
      when FieldReference
        field = resolve_field_selector(name)
        remember_field_selection(field)
      when Hash
        field = resolve_field_selector(name)
        remember_field_selection(field)
      else
        value = fields.get_field(Utilities.dasherize(name))
        remember_field_selection(value)
      end
    end

    # Sets the FIRST matching field in the header to passed value, or deletes
    # the FIRST field matched from the header if passed nil
    #
    # Example:
    #
    #  h = Header.new
    #  h.fields = ['To: mikel@me.com', 'X-Mail-SPAM: 15', 'X-Mail-SPAM: 20']
    #  h['To'] = 'bob@you.com'
    #  h['To']    #=> 'bob@you.com'
    #  h['X-Mail-SPAM'] = '10000'
    #  h['X-Mail-SPAM'] # => ['15', '20', '10000']
    #  h['X-Mail-SPAM'] = nil
    #  h['X-Mail-SPAM'] # => nil
    def []=(name, value)
      if name.is_a?(Integer) || name.is_a?(Mail::Field) ||
          name.is_a?(FieldReference) || name.is_a?(Hash)
        update_field(name, value)
        return
      end

      name = name.to_s
      if name.include?(Constants::COLON)
        raise ArgumentError, "Header names may not contain a colon: #{name.inspect}"
      end

      name = Utilities.dasherize(name)

      # Assign nil to delete the field
      if value.nil?
        fields.delete_field name
      else
        fields.add_field Field.new(name.to_s, value, charset)

        # Update charset if specified in Content-Type
        if name == 'content-type'
          params = self[:content_type].parameters rescue nil
          @charset = params[:charset] if params && params[:charset]
        end
      end
    end

    # Returns the exact field selected by an absolute position, or by a
    # field name plus an occurrence (zero-based, like Array#[]).
    #
    #   header.field_at(1)
    #   header.field_at('X-Phase', 1)
    #   header.field_at('X-Phase', occurrence: 1)
    #
    # Returns nil when no such field exists. It never falls back to the last
    # matching field when an explicit position is unknown.
    def field_at(locator, occurrence = nil, **options)
      resolve_field_selector(locator, occurrence, options)
    end

    def field(locator, occurrence = nil, **options)
      field_at(locator, occurrence, **options)
    end

    # Returns a stable reference to one exact field, or nil when the selector
    # does not identify a field. See #field_at for selector forms.
    def field_reference(locator, occurrence = nil, **options)
      field = field_at(locator, occurrence, **options)
      return nil unless field

      build_field_reference(field)
    end
    alias reference_for field_reference
    alias field_reference_for field_reference
    alias find_field field_at
    alias select_field field_at

    def references_for(name)
      fields.fields_for(Utilities.dasherize(name)).map do |field|
        remember_field_selection(field)
        build_field_reference(field)
      end
    end
    alias field_occurrences references_for

    def fields_for(name)
      fields.fields_for(Utilities.dasherize(name))
    end

    # Updates exactly one header field and returns an UpdateReceipt.
    #
    # The target may be a Mail::Field, a FieldReference, an absolute position,
    # a field name plus occurrence/index options, or a selector Hash.
    # A bare repeated name with no position is rejected instead of silently
    # choosing the last occurrence.
    def update_field(target, value = nil, *extra, **options)
      unless extra.empty?
        if extra.size == 1 && value.is_a?(Integer) &&
            (target.is_a?(String) || target.is_a?(Symbol))
          options = options.merge(occurrence: value)
          value = extra.first
        else
          raise ArgumentError, "wrong number of arguments (given #{2 + extra.size}, expected 2)"
        end
      end

      if target.is_a?(FieldReference)
        field = resolve_field_selector(target)
        if field.nil?
          receipt = stale_receipt_for(target, value)
          record_update_receipt(receipt)
          return receipt
        end
        return perform_field_update(field, value)
      end

      if target.is_a?(Mail::Field)
        field = resolve_field_selector(target)
        if field.nil?
          receipt = stale_receipt_for(target, value)
          record_update_receipt(receipt)
          return receipt
        end
        return perform_field_update(field, value)
      end

      if target.is_a?(Integer)
        field = resolve_field_selector(target, nil, options)
        unless field
          raise UnknownPositionError, "header field position #{target.inspect} does not exist"
        end
        return perform_field_update(field, value)
      end

      if target.is_a?(Hash)
        embedded_target = target[:field] || target['field'] ||
                          target[:reference] || target['reference']
        if embedded_target
          field = resolve_field_selector(embedded_target)
          unless field
            receipt = stale_receipt_for(embedded_target, value)
            record_update_receipt(receipt)
            return receipt
          end
          return perform_field_update(field, value)
        end

        name = target[:name] || target['name'] ||
               target[:field_name] || target['field_name']
        if name && !explicit_position?(target, options) &&
            fields.fields_for(Utilities.dasherize(name)).size > 1
          raise AmbiguousFieldError,
            "#{name.inspect} occurs more than once; select an occurrence or position"
        end

        field = resolve_field_selector(target)
        unless field
          if explicit_position?(target, options)
            raise UnknownPositionError, "header field selector #{target.inspect} does not exist"
          end
          return add_named_field(target, value, options)
        end
        return perform_field_update(field, value)
      end

      name = Utilities.dasherize(target)
      field =
        if explicit_position?(name, options)
          resolve_field_selector(name, nil, options)
        else
          candidates = fields.fields_for(name)
          if candidates.size > 1
            raise AmbiguousFieldError,
              "#{name.inspect} occurs #{candidates.size} times; select an occurrence or position"
          end
          candidates.first
        end
      if field
        return perform_field_update(field, value)
      end

      if explicit_position?(name, options)
        raise UnknownPositionError, "header field position for #{name.inspect} does not exist"
      end

      add_named_field(name, value, options)
    end

    def replace_field(target, value = nil, **options)
      update_field(target, value, **options)
    end
    alias assign_field update_field
    alias set_field update_field
    alias modify_field update_field

    def update_field_at(index, value = nil, *extra, **options)
      if !extra.empty? && (index.is_a?(String) || index.is_a?(Symbol))
        return update_field(index, value, *extra, **options)
      end

      update_field(index, value, **options)
    end
    alias replace_field_at update_field_at

    def field_position(field_or_reference)
      field =
        if field_or_reference.is_a?(FieldReference)
          field_or_reference.field
        elsif field_or_reference.is_a?(Mail::Field)
          field_or_reference
        else
          resolve_field_selector(field_or_reference)
        end
      return nil unless field

      fields.index { |candidate| candidate.equal?(field) }
    end

    def field_by_token(token)
      return nil unless token

      fields.detect { |field| field.respond_to?(:source_token) && field.source_token == token }
    end
    alias field_for_token field_by_token
    alias source_field field_by_token

    def field_reference_by_token(token)
      field = field_by_token(token)
      field && build_field_reference(field)
    end

    def record_update_receipt(receipt)
      @last_update_receipt = receipt
    end

    def sync_content_type_charset!(field)
      return unless field.responsible_for?('Content-Type')

      params = field.parameters rescue nil
      @charset = params[:charset] if params && params[:charset]
    end

    def charset=(val)
      params = self[:content_type].parameters rescue nil
      if params
        if val
          params[:charset] = val
        else
          params.delete(:charset)
        end
      end
      @charset = val
    end


    def encoded
      buffer = String.new
      buffer.force_encoding('us-ascii') if buffer.respond_to?(:force_encoding)
      fields.each do |field|
        buffer << field.encoded
      end
      buffer
    end

    def to_s
      encoded
    end

    def decoded
      raise NoMethodError, 'Can not decode an entire header as there could be character set conflicts. Try calling #decoded on the various fields.'
    end

    def field_summary
      fields.summary
    end

    # Returns true if the header has a Message-ID defined (empty or not)
    def has_message_id?
      fields.has_field? 'Message-ID'
    end

    # Returns true if the header has a Content-ID defined (empty or not)
    def has_content_id?
      fields.has_field? 'Content-ID'
    end

    # Returns true if the header has a Date defined (empty or not)
    def has_date?
      fields.has_field? 'Date'
    end

    # Returns true if the header has a MIME version defined (empty or not)
    def has_mime_version?
      fields.has_field? 'MIME-Version'
    end

    private

    def resolve_field_selector(locator, occurrence = nil, options = {})
      options ||= {}

      case locator
      when FieldReference
        if locator.header.equal?(self) &&
            fields.any? { |field| field.equal?(locator.field) }
          return locator.field
        end
        return field_by_token(locator.source_token) if locator.source_token
        return nil
      when Mail::Field
        if fields.any? { |field| field.equal?(locator) }
          return locator
        end
        return field_by_token(locator.source_token) if locator.source_token
        return nil
      when Integer
        index = locator
        index += fields.size if index < 0
        return nil if index < 0 || index >= fields.size

        return fields[index]
      when Hash
        return resolve_field_selector(locator[:field] || locator['field']) if locator[:field] || locator['field']
        return resolve_field_selector(locator[:reference] || locator['reference']) if locator[:reference] || locator['reference']

        name = locator[:name] || locator['name'] || locator[:field_name] || locator['field_name']
        if name
          hash_options = options.dup
          [:index, :position, :at, :occurrence, :nth].each do |key|
            hash_options[key] = locator[key] if locator.key?(key)
          end
          hash_occurrence = occurrence
          if locator.key?(:occurrence)
            hash_occurrence = locator[:occurrence]
          elsif locator.key?(:nth)
            hash_occurrence = locator[:nth] - 1
          end
          return resolve_field_selector(name, hash_occurrence, hash_options)
        end

        position = locator[:index] || locator['index'] ||
                   locator[:position] || locator['position'] ||
                   locator[:at] || locator['at']
        return resolve_field_selector(position) if position
        return nil
      else
        name = Utilities.dasherize(locator)
        candidates = fields.fields_for(name)

        absolute = options[:index] || options[:position] || options[:at]
        unless absolute.nil?
          index = absolute
          index += fields.size if index < 0
          return nil if index < 0 || index >= fields.size

          field = fields[index]
          return field if field && field.responsible_for?(name)
          return nil
        end

        selected_occurrence =
          if !occurrence.nil?
            occurrence
          elsif options[:occurrence]
            options[:occurrence]
          elsif options[:nth]
            options[:nth] - 1
          else
            0
          end

        field = candidates[selected_occurrence]
        remember_field_selection(field) if field
        field
      end
    end

    def remember_field_selection(value)
      case value
      when Array
        value.each { |field| remember_field_selection(field) }
      when Mail::Field
        index = fields.index { |candidate| candidate.equal?(value) }
        if index && value.respond_to?(:remember_selection!)
          value.remember_selection!(
            position: index,
            occurrence: fields.occurrence_index(value)
          )
        end
      end
      value
    end

    def build_field_reference(field)
      remember_field_selection(field)
      FieldReference.new(
        self,
        field,
        position: field.original_position || field.position,
        occurrence: field.original_occurrence || fields.occurrence_index(field)
      )
    end

    def perform_field_update(field, value)
      remember_field_selection(field)
      receipt = field.update(value)
      record_update_receipt(receipt) if receipt
      receipt
    end

    def add_named_field(target, value, _options)
      name =
        if target.is_a?(Hash)
          target[:name] || target['name'] ||
            target[:field_name] || target['field_name']
        else
          target
        end
      raise ArgumentError, 'a header field name is required' unless name

      name = name.to_s
      if name.include?(Constants::COLON)
        raise ArgumentError, "Header names may not contain a colon: #{name.inspect}"
      end

      self[name] = value
      field = self[name]
      unless field
        return UpdateReceipt.stale(position: nil, value: nil, requested_value: value)
      end

      remember_field_selection(field)
      receipt = UpdateReceipt.updated(
        position: field.original_position,
        value: field.value,
        name: field.name,
        field: field,
        current_position: field.position,
        occurrence: field.original_occurrence,
        requested_value: value,
        original_value: nil,
        current_value: field.value,
        source_token: field.source_token
      )
      record_update_receipt(receipt)
      receipt
    end

    def stale_receipt_for(target, requested_value)
      if target.is_a?(FieldReference)
        UpdateReceipt.stale(
          position: target.position,
          value: target.value_at_selection,
          name: target.name,
          field: target.field,
          current_position: nil,
          occurrence: target.occurrence,
          requested_value: requested_value,
          original_value: target.value_at_selection,
          current_value: nil,
          source_token: target.source_token
        )
      else
        UpdateReceipt.stale(
          position: target.original_position,
          value: safe_field_value(target),
          name: target.name,
          field: target,
          current_position: nil,
          occurrence: target.original_occurrence,
          requested_value: requested_value,
          original_value: safe_field_value(target),
          current_value: nil,
          source_token: target.respond_to?(:source_token) ? target.source_token : nil
        )
      end
    end

    def safe_field_value(field)
      field.value
    rescue StandardError
      nil
    end

    def explicit_position?(target, options)
      return true if options[:index] || options[:position] || options[:at] ||
        options[:occurrence] || options[:nth]
      return false unless target.is_a?(Hash)

      target[:index] || target['index'] ||
        target[:position] || target['position'] ||
        target[:at] || target['at'] ||
        target[:occurrence] || target['occurrence'] ||
        target[:nth] || target['nth']
    end

    # Splits an unfolded and line break cleaned header into individual field
    # strings.
    def split_header
      self.fields = @raw_source.split(Constants::HEADER_SPLIT)
    end


    # Enumerable support. Yield each field in order.
    def each(&block)
      fields.each(&block)
    end
  end
end

require 'mail/header_field_reference'
