# frozen_string_literal: true
require 'mail/attachment_body'

module Mail
  class AttachmentsList < Array

    def initialize(parts_list)
      @parts_list = parts_list
      @content_disposition_type = 'attachment'
      @one_shot_registry =
        if parts_list.respond_to?(:one_shot_body_registry)
          parts_list.one_shot_body_registry
        else
          OneShotBodyRegistry.new
        end
      parts_list.map { |p|
        if p.mime_type == 'message/rfc822'
          parts = []
          parts << p if p.attachment?
          parts.concat Mail.new(p.body.encoded).attachments
        elsif p.parts.empty?
          p if p.attachment?
        else
          p.attachments
        end
      }.flatten.compact.each { |a| self << a }
      self
    end

    def inline
      @content_disposition_type = 'inline'
      self
    end

    # Returns the attachment by filename or at index.
    #
    # mail.attachments['test.png'] = File.read('test.png')
    # mail.attachments['test.jpg'] = File.read('test.jpg')
    #
    # mail.attachments['test.png'].filename #=> 'test.png'
    # mail.attachments[1].filename          #=> 'test.jpg'
    def [](index_value)
      if index_value.is_a?(Integer)
        self.fetch(index_value)
      else
        self.select { |a| a.filename == index_value }.first
      end
    end

    def []=(name, value)
      @current_name = name
      encoded_name = Mail::Encodings.decode_encode name, :encode
      default_values = { :content_type => "#{set_mime_type(name)}; filename=\"#{encoded_name}\"",
                         :content_transfer_encoding => "#{guess_encoding}",
                         :content_disposition => "#{@content_disposition_type}; filename=\"#{encoded_name}\"" }

      if value.is_a?(Hash)
        hash = build_attachment_hash(value, default_values)
      else
        hash = default_values.merge(:body => wrap_body(value))
      end

      attachment = Part.new(hash)
      attachment.add_content_id(hash[:content_id])

      @parts_list << attachment
    end

    # Builds attachment parameters from a reusable description without
    # mutating the caller's Hash. Explicit :content keeps precedence over
    # :data, and a :filename path only fills in content the description did
    # not already provide.
    def build_attachment_hash(value, default_values)
      options = value.dup

      if options[:filename] && !options.key?(:content) && !options.key?(:data)
        options[:content] = File.open(options[:filename], 'rb') { |f| f.read }
      end

      # Preserve the historical precedence: when both are present, :data
      # replaces :content.
      body_source = options.key?(:data) ? options[:data] : options[:content]
      default_values[:body] = wrap_body(body_source)

      encoding = options[:transfer_encoding] || options[:encoding]
      if encoding
        if Mail::Encodings.defined? encoding
          default_values[:content_transfer_encoding] = encoding
        else
          raise "Do not know how to handle Content Transfer Encoding #{encoding}, please choose either quoted-printable or base64"
        end
      end

      if options[:mime_type]
        default_values[:content_type] = options[:mime_type]
        @mime_type = MiniMime.lookup_by_content_type(default_values[:content_type])
        default_values[:content_transfer_encoding] ||= guess_encoding
      end

      passthrough = options.reject do |key, _|
        [:content, :data, :filename, :mime_type, :transfer_encoding, :encoding].include?(key)
      end

      default_values.merge(passthrough)
    end

    # Uses the mime type to try and guess the encoding, if it is a binary type, or unknown, then we
    # set it to binary, otherwise as set to plain text
    def guess_encoding
      if @mime_type && !@mime_type.binary?
        "7bit"
      else
        "binary"
      end
    end

    def set_mime_type(filename)
      filename = filename.encode(Encoding::UTF_8) if filename.respond_to?(:encode)

      @mime_type = MiniMime.lookup_by_filename(filename)
      @mime_type && @mime_type.content_type
    end

    private

    def wrap_body(source)
      token = @one_shot_registry.next_token(@current_name)
      AttachmentBody.new(source, @one_shot_registry, token)
    end

  end
end
