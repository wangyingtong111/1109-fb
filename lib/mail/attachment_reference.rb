# frozen_string_literal: true
require 'digest'

module Mail
  # An array of zero-based MIME part indexes.  It can also be compared with the
  # one-based dotted form used by PartsList#inspect_structure.
  class AttachmentPath < Array
    attr_accessor :reference

    def initialize(values = [])
      super(values)
    end

    def to_s
      map { |index| index + 1 }.join('.')
    end

    def mime_path
      to_s
    end

    def ==(other)
      if other.is_a?(String)
        to_s == other
      elsif other.respond_to?(:to_a)
        to_a == other.to_a
      else
        false
      end
    end
  end

  class StaleAttachmentReference < StandardError
    attr_reader :reference, :reason

    def initialize(reference = nil, reason = :not_found)
      @reference = reference
      @reason = reason
      super("Attachment reference is stale (#{reason}); select the attachment again")
    end
  end
  StaleReferenceError = StaleAttachmentReference

  # A stable handle for one attachment candidate.  It records the real MIME
  # path, the identity of the message containing the target, and the version
  # of the target that was seen when the reference was created.
  class AttachmentReference
    StaleReferenceError = Mail::StaleAttachmentReference

    attr_reader :path, :segments, :message_id, :root_message_id,
                :embedded_path, :filename, :content_type, :digest,
                :occurrence_path, :index

    def initialize(path:, segments:, message_id:, root_message_id:, embedded_path:,
                   filename:, content_type:, digest:, occurrence_path: [], index: nil)
      @path = AttachmentPath.new(path)
      @segments = segments
      @message_id = message_id
      @root_message_id = root_message_id
      @embedded_path = embedded_path.map { |p| AttachmentPath.new(p) }
      @filename = filename
      @content_type = content_type
      @digest = digest
      @occurrence_path = occurrence_path
      @index = index
    end

    def self.from_h(hash)
      values = {}
      hash.each { |key, value| values[key.to_sym] = value }
      values[:segments] = (values[:segments] || []).map do |segment|
        segment.each_with_object({}) { |(key, value), result| result[key.to_sym] = value }
      end
      values[:path] ||= []
      values[:embedded_path] ||= []
      values[:occurrence_path] ||= []
      new(**values)
    end

    def part_path
      path
    end
    alias_method :attachment_path, :part_path

    def index_path
      path
    end

    def mime_path
      path.to_s
    end
    alias_method :path_string, :mime_path

    def message
      part
    end

    def source_message
      segment = segments.last
      segment && segment[:container]
    end
    alias_method :parent_message, :source_message

    def source_message_id
      message_id
    end

    def email_id
      message_id
    end

    def version
      digest
    end

    def embedded?
      !embedded_path.empty?
    end
    alias_method :forwarded?, :embedded?

    def bind(index)
      @index = index
      @path.reference = self
      self
    end

    def reference
      self
    end
    alias_method :entry, :reference

    def status
      index ? index.status(self) : :unbound
    end

    def stale?
      status != :ok && status != :unbound
    end

    def available?
      status == :ok
    end
    alias_method :valid?, :available?
    alias_method :fresh?, :available?

    def resolve
      index && index.resolve(self)
    end
    alias_method :locate, :resolve

    def fetch
      unless index
        raise StaleReferenceError.new(self, :unbound)
      end
      index.fetch(self)
    end

    def part
      fetch
    end
    alias_method :attachment, :part

    def preview
      part.read
    end
    alias_method :read, :preview
    alias_method :decoded, :preview
    alias_method :content, :preview
    alias_method :data, :preview

    def update(value)
      unless index
        raise StaleReferenceError.new(self, :unbound)
      end
      index.update(self, value)
    end
    alias_method :replace, :update
    alias_method :write, :update

    def to_h
      {
        :path => path.to_a,
        :segments => segments.map { |segment| serializable_segment(segment) },
        :message_id => message_id,
        :root_message_id => root_message_id,
        :embedded_path => embedded_path.map(&:to_a),
        :filename => filename,
        :content_type => content_type,
        :digest => digest,
        :occurrence_path => occurrence_path
      }
    end

    def inspect
      "#<#{self.class}:#{object_id}, filename: #{filename.inspect}, path: #{mime_path}, message_id: #{message_id.inspect}, digest: #{digest}>"
    end

    def refresh_after_update!(path, segments, digest, message_id, embedded_path)
      @path = AttachmentPath.new(path)
      @path.reference = self
      @segments = segments
      @digest = digest
      @message_id = message_id
      @embedded_path = embedded_path.map { |p| AttachmentPath.new(p) }
      @occurrence_path = AttachmentPath.new(path)
      self
    end

    private

    def serializable_segment(segment)
      segment.each_with_object({}) do |(key, value), result|
        result[key] = value unless key == :part
      end
    end
  end
end
