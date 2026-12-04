# frozen_string_literal: true

module HTTP
  module FormData
    # Generic FormData error.
    class Error < StandardError; end

    # Raised when an attachment declares a range that is not fully readable.
    class AttachmentError < Error
      # @return [String, nil] filename recorded for the attachment
      attr_reader :filename

      # @return [Integer] byte offset of the attachment range
      attr_reader :offset

      # @return [Integer, nil] declared byte length of the attachment range
      attr_reader :length

      def initialize(message, filename: nil, offset: nil, length: nil)
        super(message)
        @filename = filename
        @offset = offset
        @length = length
      end
    end
  end
end
