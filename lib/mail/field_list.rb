# encoding: utf-8
# frozen_string_literal: true
module Mail

  # Field List class provides an enhanced array that keeps a list of
  # email fields in order.  And allows you to insert new fields without
  # having to worry about the order they will appear in.
  class FieldList < Array
    attr_accessor :header

    def initialize_copy(original)
      super
      @header = original.header
    end

    def has_field?(field_name)
      any? { |f| f.responsible_for? field_name }
    end

    def get_field(field_name)
      fields = select_fields(field_name)
      case fields.size
      when 0; nil
      when 1; fields.first
      else fields
      end
    end

    def add_field(field)
      attach(field)
      if field.singular?
        replace_field field
      else
        insert_field field
      end
    end
    alias_method :<<, :add_field

    def replace_field(field)
      if first_offset = index { |f| f.responsible_for? field.name }
        delete_field field.name
        insert first_offset, field
      else
        insert_field field
      end
    end

    # Insert the field in sorted order.
    #
    # Heavily based on bisect.insort from Python, which is:
    #   Copyright (C) 2001-2013 Python Software Foundation.
    #   Licensed under <http://docs.python.org/license.html>
    #   From <http://hg.python.org/cpython/file/2.7/Lib/bisect.py>
    def insert_field(field)
      attach(field)
      lo, hi = 0, size
      while lo < hi
        mid = (lo + hi).div(2)
        if field < self[mid]
          hi = mid
        else
          lo = mid + 1
        end
      end

      insert lo, field
    end

    def delete_field(name)
      delete_if { |f| f.responsible_for? name }
    end

    def insert(index, *fields)
      fields.each { |field| attach(field) }
      super
    end

    def []=(index, value)
      if value.is_a?(Mail::Field)
        attach(value)
        super
      elsif value.is_a?(String)
        existing = self[index]
        unless existing.is_a?(Mail::Field)
          raise IndexError, "header field position #{index.inspect} does not exist"
        end

        original_value = existing.value
        position = index
        position += size if position < 0
        occurrence = occurrence_index(existing)
        replacement = Mail::Field.new(existing.name, value, existing.charset)
        replacement.remember_selection!(
          position: position,
          occurrence: occurrence
        )
        attach(replacement)
        super(index, replacement)
        receipt = Mail::Header::UpdateReceipt.updated(
          position: position,
          value: replacement.value,
          name: replacement.name,
          field: replacement,
          current_position: position,
          occurrence: occurrence,
          requested_value: value,
          original_value: original_value,
          current_value: replacement.value,
          source_token: replacement.source_token
        )
        replacement.last_update_receipt = receipt
        if header
          header.record_update_receipt(receipt)
          header.sync_content_type_charset!(replacement)
        end
      else
        super
      end
    end

    def [](index, *args)
      value = super
      if args.empty? && value.is_a?(Mail::Field)
        remember_field_at(value, index)
      end
      value
    end

    def at(index)
      value = super
      remember_field_at(value, index) if value.is_a?(Mail::Field)
      value
    end

    def fetch(index, *args, &block)
      value = super
      remember_field_at(value, index) if value.is_a?(Mail::Field)
      value
    end

    def first(*args)
      value = super
      if value.is_a?(Mail::Field)
        remember_field_at(value, index { |candidate| candidate.equal?(value) })
      end
      value
    end

    def last(*args)
      value = super
      if value.is_a?(Mail::Field)
        remember_field_at(value, index { |candidate| candidate.equal?(value) })
      end
      value
    end

    def values_at(*indexes)
      values = super
      values.each_with_index do |value, offset|
        remember_field_at(value, indexes[offset]) if value.is_a?(Mail::Field)
      end
      values
    end

    def select(&block)
      return enum_for(:select) unless block

      values = super
      values.each do |value|
        remember_field_at(value, index { |candidate| candidate.equal?(value) })
      end
      values
    end

    def detect(&block)
      return enum_for(:detect) unless block

      each do |value|
        if block.call(value)
          remember_field_at(value, index { |candidate| candidate.equal?(value) })
          return value
        end
      end
      nil
    end
    alias find detect

    def fields_for(field_name)
      fields = []
      each { |field| fields << field if field.responsible_for? field_name }
      fields
    end

    def field_at(locator, occurrence = nil)
      case locator
      when Integer
        self[locator]
      when Mail::Field
        included_by_identity?(locator) ? locator : nil
      else
        name = locator
        fields_for(name)[occurrence || 0]
      end
    end

    def occurrence_index(field)
      matches = fields_for(field.name)
      index = matches.index { |candidate| candidate.equal?(field) }
      index && index + 1
    end

    def summary
      map { |f| "<#{f.name}: #{f.value}>" }.join(", ")
    end

    private

    def remember_field_at(field, index)
      return unless field && field.respond_to?(:remember_selection!)

      position = index
      if position.is_a?(Integer) && position < 0
        position += size
      end
      field.remember_selection!(
        position: position,
        occurrence: occurrence_index(field)
      )
    end

    def attach(field)
      if field.respond_to?(:field_list=)
        field.field_list = self
      end
      field
    end

    def included_by_identity?(field)
      any? { |candidate| candidate.equal?(field) }
    end

    def select_fields(field_name)
      fields = select { |f| f.responsible_for? field_name }
      if fields.size > 1 && singular?(field_name)
        Array(fields.detect { |f| f.errors.size == 0 } || fields.first)
      else
        fields
      end
    end

    def singular?(field_name)
      if klass = Mail::Field.field_class_for(field_name)
        klass.singular?
      else
        false
      end
    end
  end
end
