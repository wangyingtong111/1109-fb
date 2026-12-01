# frozen_string_literal: true
require 'digest'

module Mail
  # Enumerates attachments without flattening away the MIME location of each
  # candidate.  Unlike AttachmentsList, entries in this index can distinguish
  # an attachment on the outer message from one inside a forwarded message.
  class AttachmentIndex
    include Enumerable

    StaleReferenceError = Mail::StaleAttachmentReference
    Entry = Mail::AttachmentReference
    Reference = Mail::AttachmentReference

    attr_reader :message, :entries, :root_message_id

    def initialize(message)
      @message = message
      @root_message_id = message_identity(message)
      @entries = []
      @embedded_cache = {}
      @pending_messages = [[message, [], [], []]]
      build
    end

    def references
      entries
    end
    alias_method :to_a, :references

    def each(&block)
      entries.each(&block)
    end

    def size
      entries.size
    end
    alias_method :length, :size

    def [](value)
      case value
      when AttachmentReference
        fetch(value)
      when Integer
        entries.fetch(value)
      else
        find_by_path(value)
      end
    end
    alias_method :at, :[]

    def find_reference_by_path(path)
      if path.is_a?(AttachmentPath) && path.reference.is_a?(AttachmentReference)
        return path.reference if resolution(path.reference)[:status] == :ok
        return nil
      end

      normalized = normalize_path(path)
      entries.find { |reference| reference.path.to_a == normalized }
    end
    alias_method :reference_at_path, :find_reference_by_path
    alias_method :entry_for_path, :find_reference_by_path

    def find_by_path(path)
      reference = find_reference_by_path(path)
      reference && resolve(reference)
    end
    alias_method :fetch_by_path, :find_by_path
    alias_method :at_path, :find_by_path

    def reference_for(part)
      entries.find { |reference| reference.path && runtime_target(reference).equal?(part) }
    end

    def status(reference)
      resolution(reference)[:status]
    end

    def valid?(reference)
      status(reference) == :ok
    end
    alias_method :fresh?, :valid?

    def stale?(reference)
      !valid?(reference)
    end

    def resolve(reference)
      result = resolution(reference)
      result[:status] == :ok ? result[:part] : nil
    end
    alias_method :locate, :resolve

    def fetch(reference)
      result = resolution(reference)
      unless result[:status] == :ok
        raise StaleReferenceError.new(reference, result[:status])
      end
      result[:part]
    end
    alias_method :resolve!, :fetch

    def preview(reference)
      fetch(reference).read
    end
    alias_method :read, :preview

    def update(reference, value)
      candidate = reference
      reference = coerce_reference(candidate)
      unless reference
        reference = find_reference_by_path(candidate)
        raise StaleReferenceError.new(nil, :not_found) unless reference
      end

      result = resolution(reference)
      unless result[:status] == :ok
        raise StaleReferenceError.new(reference, result[:status])
      end

      isolate_duplicate_segments!(result)
      target = result[:part]
      target.body = encode_for_target(target, content_from(value))

      result[:wrappers].reverse_each do |wrapper, embedded|
        wrapper.body = embedded.encoded
      end

      refreshed_segments = result[:segments].map do |segment|
        build_segment(segment[:container], segment[:part], segment[:index])
      end
      target_segment = refreshed_segments.last
      reference.refresh_after_update!(
        result[:path],
        refreshed_segments,
        version_for(target),
        target_segment[:message_id],
        result[:embedded_path]
      )
      target
    end
    alias_method :replace, :update
    alias_method :write, :update

    def inspect
      "#<#{self.class}:#{object_id}, message_id: #{root_message_id.inspect}, attachments: #{entries.size}>"
    end

    private

    def build
      until @pending_messages.empty?
        container, path, segments, embedded_path = @pending_messages.shift
        collect_from_message(container, path, segments, embedded_path)
      end
    end

    def collect_from_message(container, path, segments, embedded_path)
      container.parts.each_with_index do |part, index|
        part_path = path + [index]
        segment = build_segment(container, part, index)
        child_segments = segments + [segment]

        if part.mime_type == 'message/rfc822'
          add_entry(part, part_path, child_segments, embedded_path) if part.attachment?
          embedded = embedded_message(part)
          if embedded
            @pending_messages << [embedded, part_path, child_segments, embedded_path + [part_path]]
          end
        elsif part.parts.empty?
          add_entry(part, part_path, child_segments, embedded_path) if part.attachment?
        else
          collect_from_message(part, part_path, child_segments, embedded_path)
        end
      end
    end

    def add_entry(part, path, segments, embedded_path)
      target_segment = segments.last
      reference = AttachmentReference.new(
        :path => path,
        :segments => segments.dup,
        :message_id => target_segment[:message_id],
        :root_message_id => root_message_id,
        :embedded_path => embedded_path,
        :filename => part.filename,
        :content_type => part.mime_type,
        :digest => version_for(part),
        :occurrence_path => path,
        :index => self
      )
      reference.path.reference = reference
      part.attachment_path = reference.path
      part.attachment_reference = reference
      entries << reference
    end

    def build_segment(container, part, index)
      identity = identity_for_part(part)
      previous = container.parts[0...index]
      occurrence = previous.count { |candidate| identity_for_part(candidate) == identity }

      {
        :index => index,
        :identity => identity,
        :occurrence => occurrence,
        :content_type => part.mime_type,
        :filename => part.filename,
        :digest => version_for(part),
        :message_id => message_identity(container),
        :part => part,
        :container => container
      }
    end

    def resolution(reference)
      candidate = reference
      reference = coerce_reference(candidate)
      reference ||= find_reference_by_path(candidate)
      return { :status => :invalid_reference } unless reference
      reference.bind(self)

      current_root_id = message_identity(message)
      if reference.root_message_id && current_root_id &&
          reference.root_message_id != current_root_id
        return { :status => :message_changed }
      end

      container = message
      wrappers = []
      actual_segments = []
      actual_path = []
      actual_embedded_path = []
      last_index = reference.segments.length - 1

      reference.segments.each_with_index do |segment, depth|
        segment_container = message_identity(container)
        if segment[:message_id] && segment_container &&
            segment[:message_id] != segment_container
          return { :status => :message_changed }
        end

        index = runtime_index(container, reference, segment)
        index ||= structural_index(container, segment)
        return { :status => :not_found } unless index

        part = container.parts[index]
        actual_path << index
        actual_segments << {
          :index => index,
          :part => part,
          :container => container
        }

        if depth < last_index
          if part.mime_type == 'message/rfc822'
            embedded = embedded_message(part)
            return { :status => :not_found } unless embedded
            wrappers << [part, embedded]
            actual_embedded_path << actual_path.dup
            container = embedded
          elsif !part.parts.empty?
            container = part
          else
            return { :status => :not_found }
          end
        end
      end

      target = actual_segments.last[:part]
      if version_for(target) != reference.digest
        return {
          :status => :version_changed,
          :part => target,
          :segments => actual_segments,
          :path => actual_path,
          :wrappers => wrappers
        }
      end

      {
        :status => :ok,
        :part => target,
        :segments => actual_segments,
        :path => actual_path,
        :embedded_path => actual_embedded_path,
        :wrappers => wrappers
      }
    end

    def runtime_index(container, reference, segment)
      return unless reference.index.equal?(self) && segment[:part]
      parts = container.parts
      original_index = segment[:index]
      if original_index && parts[original_index] &&
          parts[original_index].equal?(segment[:part])
        return original_index
      end

      matches = []
      parts.each_with_index do |part, index|
        matches << index if part.equal?(segment[:part])
      end
      matches[segment[:occurrence].to_i]
    end

    def structural_index(container, segment)
      matches = []
      container.parts.each_with_index do |part, index|
        matches << index if identity_for_part(part) == segment[:identity]
      end
      matches[segment[:occurrence].to_i]
    end

    def isolate_duplicate_segments!(result)
      segments = result[:segments]
      wrappers = []

      segments.each_with_index do |segment, depth|
        container = segment[:container]
        part = segment[:part]

        if duplicate_object?(container, part)
          part = Mail::Part.new(part.encoded)
          container.parts[segment[:index]] = part
          segment[:part] = part
        end

        next if depth == segments.length - 1

        child = segments[depth + 1]
        if part.mime_type == 'message/rfc822'
          embedded = embedded_message(part)
          wrappers << [part, embedded]
          child[:container] = embedded
        else
          child[:container] = part
        end
        child[:part] = child[:container].parts[child[:index]]
      end

      result[:wrappers] = wrappers
      result[:part] = segments.last[:part]
      result
    end

    def duplicate_object?(container, part)
      count = 0
      container.parts.each do |candidate|
        count += 1 if candidate.equal?(part)
        return true if count > 1
      end
      false
    end

    def identity_for_part(part)
      if part.mime_type == 'message/rfc822'
        embedded = embedded_message(part)
        [
          'message/rfc822',
          part.filename.to_s,
          embedded && embedded.message_id.to_s,
          embedded && embedded.subject.to_s
        ]
      elsif part.parts.empty?
        [
          'attachment',
          part.mime_type.to_s,
          part.filename.to_s,
          version_for(part)
        ]
      else
        [
          'multipart',
          part.mime_type.to_s,
          part.filename.to_s,
          part.boundary.to_s
        ]
      end
    end

    def message_identity(message)
      id = message.message_id
      id && !id.to_s.empty? ? id.to_s : nil
    end

    def version_for(part)
      source = part.body.decoded
      source = source.dup.force_encoding(Encoding::BINARY) if source.respond_to?(:force_encoding)
      Digest::SHA256.hexdigest(source.to_s)
    rescue StandardError
      Digest::SHA256.hexdigest(part.raw_source.to_s)
    end

    def embedded_message(part)
      key = [part.object_id, version_for(part)]
      @embedded_cache[key] ||= Mail.new(part.body.encoded)
    rescue StandardError
      @embedded_cache[key] = nil
    end

    def runtime_target(reference)
      reference.segments.last && reference.segments.last[:part]
    end

    def coerce_reference(reference)
      case reference
      when AttachmentReference
        reference
      when Hash
        AttachmentReference.from_h(reference)
      end
    end

    def normalize_path(path)
      case path
      when AttachmentPath, Array
        path.map(&:to_i)
      when String
        path.split('.').map { |index| index.to_i - 1 }
      else
        Array(path).map(&:to_i)
      end
    end

    def content_from(value)
      if value.is_a?(Hash)
        content = value[:content] || value['content'] ||
                  value[:data] || value['data'] ||
                  value[:body] || value['body']
        raise ArgumentError, 'No attachment content supplied' if content.nil?
        content
      else
        value
      end
    end

    def encode_for_target(target, content)
      encoding_name = target.content_transfer_encoding || target.body.encoding
      encoding = Mail::Encodings.defined?(encoding_name) &&
                 Mail::Encodings.get_encoding(encoding_name)
      encoding ? encoding.encode(content.to_s) : content.to_s
    end
  end
end
