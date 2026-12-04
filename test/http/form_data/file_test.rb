# frozen_string_literal: true

require "test_helper"

class FormDataFileTest < Minitest::Test
  cover "HTTP::FormData::File*"
  include FixturesHelper

  private

  def fixture_path
    fixture("the-http-gem.info")
  end

  def fixture_content
    fixture_path.read(mode: "rb")
  end

  # Yields [form_file, label, expected_content] for each IO source type.
  # Handles closing File IOs in an ensure block.
  def each_source
    content = fixture_content
    yield HTTP::FormData::File.new(fixture_path.to_s), "string_path", content
    yield HTTP::FormData::File.new(fixture_path), "pathname", content

    file = fixture_path.open("rb")
    begin
      yield HTTP::FormData::File.new(file), "file", content
    ensure
      file.close
    end

    yield HTTP::FormData::File.new(StringIO.new("привет мир!")), "string_io", "привет мир!"
  end

  public

  # Pathname is only part of core Ruby from 4.0, and RubyGems usually
  # loads it, so this checks in a process without RubyGems.
  def test_loads_without_rubygems
    lib = File.expand_path("../../../lib", __dir__)
    code = 'require "stringio"; require "http/form_data"; HTTP::FormData::File.new(StringIO.new("x"))'

    assert system({ "RUBYOPT" => nil }, RbConfig.ruby, "--disable-gems", "-I", lib, "-e", code, err: File::NULL)
  end

  # --- Core Readable behavior across IO sources ---

  def test_size
    each_source do |form_file, label, content|
      assert_equal content.bytesize, form_file.size, "size failed for #{label}"
    end
  end

  def test_to_s
    each_source do |form_file, label, content|
      assert_equal content, form_file.to_s, "to_s failed for #{label}"
    end
  end

  def test_to_s_rewinds_content
    each_source do |form_file, label, _content|
      content = form_file.read

      assert_equal content, form_file.to_s, "to_s rewind failed for #{label}"
      assert_equal content, form_file.read, "read after to_s failed for #{label}"
    end
  end

  def test_read
    each_source do |form_file, label, content|
      assert_equal content, form_file.read, "read failed for #{label}"
    end
  end

  def test_rewind
    each_source do |form_file, label, _content|
      content = form_file.read
      form_file.rewind

      assert_equal content, form_file.read, "rewind failed for #{label}"
    end
  end

  # --- Filename detection ---

  def test_filename_with_string_path
    assert_equal "the-http-gem.info", HTTP::FormData::File.new(fixture_path.to_s).filename
  end

  def test_filename_with_string_path_and_option
    assert_equal "foobar.txt", HTTP::FormData::File.new(fixture_path.to_s, filename: "foobar.txt").filename
  end

  def test_filename_with_pathname
    assert_equal "the-http-gem.info", HTTP::FormData::File.new(fixture_path).filename
  end

  def test_filename_with_pathname_and_option
    assert_equal "foobar.txt", HTTP::FormData::File.new(fixture_path, filename: "foobar.txt").filename
  end

  def test_filename_with_file
    file = fixture_path.open

    assert_equal "the-http-gem.info", HTTP::FormData::File.new(file).filename
  ensure
    file.close
  end

  def test_filename_with_file_and_option
    file = fixture_path.open

    assert_equal "foobar.txt", HTTP::FormData::File.new(file, filename: "foobar.txt").filename
  ensure
    file.close
  end

  def test_filename_with_io
    io = StringIO.new

    assert_equal "stream-#{io.object_id}", HTTP::FormData::File.new(io).filename
  end

  def test_filename_with_io_and_option
    assert_equal "foobar.txt", HTTP::FormData::File.new(StringIO.new, filename: "foobar.txt").filename
  end

  # Kill: ::File.basename(io.path) replaced with ::File.basename(io)
  # Uses an IO that responds to :path but not :to_path, so
  # ::File.basename(io) would raise TypeError while ::File.basename(io.path) works.
  def test_filename_for_io_with_path_method
    io = StringIO.new("data")
    io.define_singleton_method(:path) { "/some/dir/custom.txt" }

    assert_equal "custom.txt", HTTP::FormData::File.new(io).filename
  end

  def test_filename_for_io_without_path
    io = StringIO.new("data")
    form_file = HTTP::FormData::File.new(io)

    assert_equal "stream-#{io.object_id}", form_file.filename
    assert_match(/\Astream-\d+\z/, form_file.filename)
  end

  # --- Content type ---

  def test_content_type_default
    assert_equal HTTP::FormData::File::DEFAULT_MIME, HTTP::FormData::File.new(StringIO.new).content_type
  end

  def test_content_type_with_option
    assert_equal "application/json",
                 HTTP::FormData::File.new(StringIO.new, content_type: "application/json").content_type
  end

  def test_content_type_converts_to_string
    form_file = HTTP::FormData::File.new(StringIO.new("data"), content_type: :json)

    assert_equal "json", form_file.content_type
    assert_instance_of String, form_file.content_type
  end

  # --- make_io ---

  def test_make_io_with_string_subclass
    assert_equal fixture_content, HTTP::FormData::File.new(Class.new(String).new(fixture_path.to_s)).to_s
  end

  def test_make_io_with_pathname_subclass
    assert_equal fixture_content, HTTP::FormData::File.new(Class.new(Pathname).new(fixture_path.to_s)).to_s
  end

  def test_string_path_opens_in_binmode
    assert_equal Encoding::ASCII_8BIT, HTTP::FormData::File.new(fixture_path.to_s).read.encoding
  end

  def test_pathname_opens_in_binmode
    assert_equal Encoding::ASCII_8BIT, HTTP::FormData::File.new(fixture_path).read.encoding
  end

  # --- initialize edge cases ---

  def test_initialize_with_nil_opts
    assert_equal "application/octet-stream", HTTP::FormData::File.new(StringIO.new("data"), nil).content_type
  end

  # --- Readable#read with length/outbuf ---

  def test_read_with_length
    assert_equal "hello", HTTP::FormData::File.new(StringIO.new("hello world")).read(5)
  end

  def test_read_with_nil_length
    assert_equal "hello world", HTTP::FormData::File.new(StringIO.new("hello world")).read(nil)
  end

  def test_read_with_length_and_outbuf
    form_file = HTTP::FormData::File.new(StringIO.new("hello world"))
    outbuf = +""
    result = form_file.read(5, outbuf)

    assert_equal "hello", result
    assert_equal "hello", outbuf
  end

  def test_read_after_eof_returns_nil_with_length
    form_file = HTTP::FormData::File.new(StringIO.new("hi"))
    form_file.read

    assert_nil form_file.read(1)
  end

  def test_read_after_eof_returns_empty_string_without_length
    form_file = HTTP::FormData::File.new(StringIO.new("hi"))
    form_file.read

    assert_equal "", form_file.read
  end

  # --- Byte-range attachments ---

  def test_offset_and_length_select_a_range
    form_file = HTTP::FormData::File.new(StringIO.new("ABCD"), offset: 1, length: 2, filename: "range.bin")

    assert_equal 1, form_file.offset
    assert_equal 2, form_file.length
    assert_equal 2, form_file.size
    assert_equal "BC", form_file.to_s
  end

  def test_range_defaults_to_current_io_position_and_remaining_bytes
    source = StringIO.new("head:body")
    source.pos = 5
    form_file = HTTP::FormData::File.new(source, filename: "body.bin")

    assert_equal 5, form_file.offset
    assert_equal 4, form_file.length
    assert_equal "body", form_file.to_s
    assert_equal 5, source.pos
  end

  def test_offset_without_length_runs_to_end
    form_file = HTTP::FormData::File.new(StringIO.new("ABCD"), offset: 2)

    assert_equal 2, form_file.size
    assert_equal "CD", form_file.to_s
  end

  def test_length_without_offset_starts_at_current_position
    source = StringIO.new("ABCD")
    source.seek(1)
    form_file = HTTP::FormData::File.new(source, length: 2)

    assert_equal "BC", form_file.to_s
  end

  def test_ranges_over_one_source_have_independent_positions
    source = StringIO.new("ABCD")
    left = HTTP::FormData::File.new(source, offset: 0, length: 2, filename: "left")
    right = HTTP::FormData::File.new(source, offset: 2, length: 2, filename: "right")

    assert_equal "A", left.read(1)
    assert_equal "C", right.read(1)
    assert_equal "B", left.read(1)
    assert_equal "D", right.read(1)
    assert_nil left.read(1)
    assert_nil right.read(1)
  end

  def test_range_read_does_not_move_the_source_position
    source = StringIO.new("ABCD")
    source.pos = 1
    form_file = HTTP::FormData::File.new(source, offset: 0, length: 2, filename: "range.bin")

    form_file.read
    form_file.rewind
    form_file.read

    assert_equal 1, source.pos
  end

  def test_range_rewind_only_resets_the_view
    source = StringIO.new("ABCD")
    form_file = HTTP::FormData::File.new(source, offset: 2, length: 2, filename: "range.bin")
    form_file.read
    form_file.rewind

    assert_equal "CD", form_file.read
  end

  def test_range_read_with_outbuf
    source = StringIO.new("ABCD")
    form_file = HTTP::FormData::File.new(source, offset: 1, length: 2)
    outbuf = +"previous"

    assert_equal "BC", form_file.read(2, outbuf)
    assert_equal "BC", outbuf
    assert_nil form_file.read(1, outbuf)
  end

  def test_range_read_zero
    form_file = HTTP::FormData::File.new(StringIO.new("ABCD"), offset: 1, length: 2)
    outbuf = +"previous"

    assert_equal "", form_file.read(0)
    assert_equal "", form_file.read(0, outbuf)
    assert_equal "", outbuf
  end

  def test_range_exhausted_without_length_returns_empty_string
    form_file = HTTP::FormData::File.new(StringIO.new("ABCD"), offset: 1, length: 2)
    form_file.read

    assert_equal "", form_file.read
  end

  def test_short_range_raises_attachment_error
    source = StringIO.new("AB")
    form_file = HTTP::FormData::File.new(source, offset: 1, length: 5, filename: "truncated.bin")

    error = assert_raises(HTTP::FormData::AttachmentError) { form_file.to_s }

    assert_equal "truncated.bin", error.filename
    assert_equal 1, error.offset
    assert_equal 5, error.length
    assert_includes error.message, "truncated.bin"
    assert_includes error.message, "declares 5 bytes"
    assert_includes error.message, "only 1 byte is available"
  end

  def test_short_range_uses_plural_available_count
    form_file = HTTP::FormData::File.new(StringIO.new("AB"), offset: 0, length: 5, filename: "truncated.bin")

    error = assert_raises(HTTP::FormData::AttachmentError) { form_file.to_s }

    assert_includes error.message, "only 2 bytes are available"
  end

  def test_short_range_with_unknown_source_size_uses_generic_error
    source = Class.new do
      def initialize(data) = @data = StringIO.new(data)
      def pos = @data.pos
      def seek(*args) = @data.seek(*args)
      def read(length = nil) = @data.read(length)
    end.new("AB")
    form_file = HTTP::FormData::File.new(source, offset: 1, length: 5, filename: "unknown.bin")

    error = assert_raises(HTTP::FormData::AttachmentError) { form_file.to_s }

    assert_includes error.message, "unknown number of bytes"
  end

  def test_source_without_position_starts_at_zero
    source = Class.new do
      def initialize(data) = @data = StringIO.new(data)
      def seek(*args) = @data.seek(*args)
      def read(length = nil) = @data.read(length)
      def size = @data.size
    end.new("ABCD")
    form_file = HTTP::FormData::File.new(source, length: 2)

    assert_equal 0, form_file.offset
    assert_equal 2, form_file.size
  end

  def test_source_without_position_or_size_has_unknown_default_length
    source = Class.new do
      def read(length = nil) = StringIO.new("ABCD").read(length)
    end.new
    form_file = HTTP::FormData::File.new(source)

    assert_equal 0, form_file.offset
    assert_nil form_file.length
    assert_equal 0, form_file.size
  end

  def test_range_falls_back_when_source_has_no_pread
    source = Class.new do
      def initialize(data)
        @data = StringIO.new(data)
      end

      def pos = @data.pos
      def seek(*args) = @data.seek(*args)
      def read(length = nil) = @data.read(length)
      def size = @data.size
    end.new("ABCD")
    source.seek(1)
    form_file = HTTP::FormData::File.new(source, offset: 2, length: 2, filename: "fallback.bin")

    assert_equal "CD", form_file.to_s
    assert_equal 1, source.pos
  end

  def test_negative_offset_is_rejected
    assert_raises(ArgumentError) do
      HTTP::FormData::File.new(StringIO.new("ABCD"), offset: -1, length: 2)
    end
  end

  def test_negative_length_is_rejected
    assert_raises(ArgumentError) do
      HTTP::FormData::File.new(StringIO.new("ABCD"), offset: 0, length: -1)
    end
  end

  # --- File#close ---

  def test_close_with_string_path_closes_io
    form_file = HTTP::FormData::File.new(fixture_path.to_s)
    form_file.read
    form_file.close

    assert_raises(IOError) { form_file.read }
  end

  def test_close_with_pathname_closes_io
    form_file = HTTP::FormData::File.new(fixture_path)
    form_file.read
    form_file.close

    assert_raises(IOError) { form_file.read }
  end

  def test_close_with_io_does_not_close
    io = StringIO.new("hello")
    HTTP::FormData::File.new(io).close

    assert_equal "hello", io.read
  end

  def test_close_is_idempotent
    form_file = HTTP::FormData::File.new(fixture_path.to_s)
    form_file.close
    form_file.close
  end

  def test_close_with_string_subclass_closes_io
    form_file = HTTP::FormData::File.new(Class.new(String).new(fixture_path.to_s))
    form_file.read
    form_file.close

    assert_raises(IOError) { form_file.read }
  end

  def test_close_with_pathname_subclass_closes_io
    form_file = HTTP::FormData::File.new(Class.new(Pathname).new(fixture_path.to_s))
    form_file.read
    form_file.close

    assert_raises(IOError) { form_file.read }
  end
end
