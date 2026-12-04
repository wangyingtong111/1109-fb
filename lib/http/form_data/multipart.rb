# frozen_string_literal: true

require "securerandom"

require "http/form_data/multipart/param"
require "http/form_data/readable"
require "http/form_data/composite_io"

module HTTP
  module FormData
    # `multipart/form-data` form data.
    class Multipart
      include Readable

      # Default MIME type for multipart form data
      DEFAULT_CONTENT_TYPE = "multipart/form-data"

      # Returns the multipart boundary string
      #
      # @example
      #   multipart.boundary # => "-----abc123"
      #
      # @api public
      # @return [String]
      attr_reader :boundary

      # Returns the {File} attachments whose lifecycle is owned by this form
      #
      # These are the attachments instantiated by the form itself while
      # building its parts, as opposed to {File} objects the caller passed in
      # and may share with other forms. Callers can inspect this list before
      # sending to know exactly which attachments the form will close on
      # {#close}.
      #
      # @example
      #   multipart.files # => [#<HTTP::FormData::File ...>]
      #
      # @api public
      # @return [Array<File>]
      attr_reader :files

      # Opens `path_or_io` as an attachment owned by this form
      #
      # Unlike a {File} the caller composes up front and passes in, an
      # attachment opened here belongs to the form: it is tracked in {#files}
      # and its underlying handle is released by {#close}. This lets the form
      # open a path on the caller's behalf in an explicit usage while still
      # leaving caller provided {File} objects under the caller's control.
      #
      # @example
      #   form   = HTTP::FormData::Multipart.new({ "note" => "hi" })
      #   upload = form.attach("avatar", "/tmp/avatar.png")
      #   form.files.include?(upload) # => true
      #
      # @api public
      # @param [#to_s] name field name of the attachment
      # @param [String, Pathname, IO] path_or_io filename or IO instance
      # @param [Hash] opts options forwarded to {File}
      # @return [File] the attachment owned by this form
      def attach(name, path_or_io, opts = nil)
        file = File.new(path_or_io, opts)
        register_file(file)
        append_param(Param.new(name, file))

        file
      end

      # Creates a new Multipart form data instance
      #
      # @example Basic form data
      #   Multipart.new({ foo: "bar" })
      #
      # @example With custom content type
      #   Multipart.new(parts, content_type: "multipart/related")
      #
      # @api public
      # @param [Enumerable, Hash, #to_h] data form data key-value pairs
      # @param [String] boundary custom boundary string
      # @param [String] content_type MIME type for the Content-Type header
      def initialize(data, boundary: self.class.generate_boundary, content_type: DEFAULT_CONTENT_TYPE)
        @boundary     = boundary.to_s.freeze
        @content_type = content_type
        @files       = []
        @parts       = []

        @parts.concat(build_parts(data))
        @io = composite_io
      rescue
        close
        raise
      end

      # Generates a boundary string for multipart form data
      #
      # @example
      #   Multipart.generate_boundary # => "-----abc123..."
      #
      # @api public
      # @return [String]
      def self.generate_boundary
        ("-" * 21) << SecureRandom.hex(21)
      end

      # Returns MIME type for the Content-Type header
      #
      # @example
      #   multipart.content_type
      #   # => "multipart/form-data; boundary=-----abc123"
      #
      # @api public
      # @return [String]
      def content_type
        "#{@content_type}; boundary=#{@boundary}"
      end

      # Closes every attachment opened and owned by this form
      #
      # Only {File} instances created by the form itself are closed. Caller
      # provided {File} objects (which may be shared with other forms or still
      # in use) are left untouched, because {File#close} itself is a no-op for
      # handles the {File} did not open.
      #
      # Calling this more than once does not issue any additional close, as the
      # owned attachments are released exactly once.
      #
      # @example
      #   multipart.close
      #
      # @api public
      # @return [void]
      def close
        @files.each(&:close)
        @files.clear
      end

      # Returns form data content size for Content-Length
      #
      # @example
      #   multipart.content_length # => 123
      #
      # @api public
      # @return [Integer]
      alias content_length size

      private

      # Returns the boundary glue between parts
      #
      # @api private
      # @return [String]
      def glue
        @glue ||= "--#{@boundary}#{CRLF}"
      end

      # Returns the closing boundary tail
      #
      # @api private
      # @return [String]
      def tail
        @tail ||= "--#{@boundary}--#{CRLF}"
      end

      # Coerces data into an array of Param objects
      #
      # @api private
      # @return [Array<Param>]
      def parts(data)
        FormData.ensure_data(data).flat_map do |name, values|
          Array(values).map { |value| Param.new(name, value) }
        end
      end

      # Builds the parts while registering attachments the form owns
      #
      # A {File} is registered as form-owned only when this form created it
      # (tagged via {#register_file}, which {#attach} uses). {File} objects the
      # caller composed and passed in stay under the caller's control, even when
      # they wrap a self-opened path handle, so the form never reclaims them.
      #
      # @api private
      # @return [Array<Param>]
      def build_parts(data)
        parts(data).each do |param|
          part = param.part

          register_file(part) if part.is_a?(File) && part.form.equal?(self)
        end
      end

      # Tags and tracks an attachment as belonging to this form
      #
      # Used only for attachments the form itself opens via {#attach}. The same
      # {File} is tracked at most once, and {File#close} keeps guarding handles
      # the {File} does not own.
      #
      # @api private
      # @param [File] file
      # @return [void]
      def register_file(file)
        return if @files.include?(file)

        file.form = self
        @files << file
      end

      # Appends a param and rebuilds the underlying IO to include it
      #
      # @api private
      # @param [Param] param
      # @return [void]
      def append_param(param)
        @parts << param
        @io = composite_io
      end

      # Builds the composite IO over the current parts
      #
      # @api private
      # @return [CompositeIO]
      def composite_io
        CompositeIO.new(@parts.flat_map { |part| [glue, part] } << tail)
      end
    end
  end
end
