# frozen_string_literal: true

require "test_helper"

class MultipartTest < Minitest::Test
  cover "HTTP::FormData::Multipart*"
  include FixturesHelper

  BOUNDARY_PATTERN = /-{21}[a-f0-9]{42}/
  CRLF = "\r\n"

  def setup
    @file = HTTP::FormData::File.new(fixture("the-http-gem.info"))
    @params = { foo: :bar, baz: @file }
    @form_data = HTTP::FormData::Multipart.new(@params)
  end

  private

  def disposition(params)
    params = params.map { |k, v| "#{k}=#{v.inspect}" }.join("; ")
    "Content-Disposition: form-data; #{params}"
  end

  def body_segments(body, boundary)
    body.scan(/\r\n\r\n(.*?)\r\n--#{Regexp.escape(boundary)}/m).flatten
  end

  public

  # --- Multipart body generation ---

  def test_generates_multipart_data
    b = @form_data.boundary
    expected = [
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "#{CRLF}bar#{CRLF}",
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'baz', 'filename' => @file.filename}#{CRLF}",
      "Content-Type: #{@file.content_type}#{CRLF}",
      "#{CRLF}#{@file}#{CRLF}",
      "--#{b}--#{CRLF}"
    ].join

    assert_equal expected, @form_data.to_s
  end

  def test_to_s_rewinds_content
    content = @form_data.read

    assert_equal content, @form_data.to_s
    assert_equal content, @form_data.read
  end

  def test_user_defined_boundary
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "my-boundary")
    expected = [
      "--my-boundary#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "#{CRLF}bar#{CRLF}",
      "--my-boundary#{CRLF}",
      "#{disposition 'name' => 'baz', 'filename' => @file.filename}#{CRLF}",
      "Content-Type: #{@file.content_type}#{CRLF}",
      "#{CRLF}#{@file}#{CRLF}",
      "--my-boundary--#{CRLF}"
    ].join

    assert_equal expected, form_data.to_s
  end

  def test_part_without_filename
    part = HTTP::FormData::Part.new("s", content_type: "mime/type")
    form_data = HTTP::FormData::Multipart.new({ foo: part })
    b = form_data.content_type[/(#{BOUNDARY_PATTERN})$/o, 1]

    expected = [
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "Content-Type: #{part.content_type}#{CRLF}",
      "#{CRLF}s#{CRLF}",
      "--#{b}--#{CRLF}"
    ].join

    assert_equal expected, form_data.to_s
  end

  def test_part_without_content_type
    part = HTTP::FormData::Part.new("s")
    form_data = HTTP::FormData::Multipart.new({ foo: part })
    b = form_data.content_type[/(#{BOUNDARY_PATTERN})$/o, 1]

    expected = [
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "#{CRLF}s#{CRLF}",
      "--#{b}--#{CRLF}"
    ].join

    assert_equal expected, form_data.to_s
  end

  def test_supports_enumerable_of_pairs
    enum = Enumerator.new { |y| y << %i[foo bar] << %i[foo baz] }
    form_data = HTTP::FormData::Multipart.new(enum)
    b = form_data.boundary

    expected = [
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "#{CRLF}bar#{CRLF}",
      "--#{b}#{CRLF}",
      "#{disposition 'name' => 'foo'}#{CRLF}",
      "#{CRLF}baz#{CRLF}",
      "--#{b}--#{CRLF}"
    ].join

    assert_equal expected, form_data.to_s
  end

  def test_array_of_pairs_with_duplicate_names
    params = [
      ["metadata", %(filename="first.txt")],
      ["file", HTTP::FormData::File.new(StringIO.new("uno"), content_type: "plain/text", filename: "abc")],
      ["metadata", %(filename="second.txt")],
      ["file", HTTP::FormData::File.new(StringIO.new("dos"), content_type: "plain/text", filename: "xyz")],
      ["metadata", %w[question=why question=not]]
    ]
    form_data = HTTP::FormData::Multipart.new(params)
    b = form_data.boundary

    expected = [
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="metadata"\r\n),
      %(\r\nfilename="first.txt"\r\n),
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="file"; filename="abc"\r\n),
      %(Content-Type: plain/text\r\n),
      %(\r\nuno\r\n),
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="metadata"\r\n),
      %(\r\nfilename="second.txt"\r\n),
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="file"; filename="xyz"\r\n),
      %(Content-Type: plain/text\r\n),
      %(\r\ndos\r\n),
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="metadata"\r\n),
      %(\r\nquestion=why\r\n),
      %(--#{b}\r\n),
      %(Content-Disposition: form-data; name="metadata"\r\n),
      %(\r\nquestion=not\r\n),
      %(--#{b}--\r\n)
    ].join

    assert_equal expected, form_data.to_s
  end

  # --- size / read / rewind ---

  def test_size_returns_bytesize
    assert_equal @form_data.to_s.bytesize, @form_data.size
  end

  def test_read_returns_multipart_data
    assert_equal @form_data.to_s, @form_data.read
  end

  def test_two_forms_read_independent_ranges_from_one_io
    source = StringIO.new("ABCD")
    left = HTTP::FormData::File.new(source, offset: 0, length: 2, filename: "left")
    right = HTTP::FormData::File.new(source, offset: 2, length: 2, filename: "right")
    left_form = HTTP::FormData::Multipart.new([["entry", left]], boundary: "draftboundary")
    right_form = HTTP::FormData::Multipart.new([["entry", right]], boundary: "draftboundary")

    left_length = left_form.content_length
    right_length = right_form.content_length
    header_length = left_form.read.index("\r\n\r\n") + 4
    left_form.rewind
    right_header_length = right_form.read.index("\r\n\r\n") + 4
    right_form.rewind

    left_form.read(header_length)
    first = left_form.read(1)
    right_form.read(right_header_length)
    middle = right_form.read(2)
    last = left_form.read(1)

    assert_equal %w[AB CD], [first + last, middle]
    assert_equal 0, source.pos
    assert_equal left_length, left_form.to_s.bytesize
    assert_equal right_length, right_form.to_s.bytesize

    left_form.rewind
    assert_equal "AB", body_segments(left_form.to_s, "draftboundary").first
  end

  def test_repeated_field_name_uses_independent_ranges
    source = StringIO.new("ABCD")
    params = [
      ["entry", HTTP::FormData::File.new(source, offset: 0, length: 2, filename: "first")],
      ["entry", HTTP::FormData::File.new(source, offset: 2, length: 2, filename: "second")]
    ]
    form_data = HTTP::FormData::Multipart.new(params, boundary: "draftboundary")

    assert_equal %w[AB CD], body_segments(form_data.to_s, "draftboundary")
    assert_equal 0, source.pos
  end

  def test_reusing_one_file_value_gives_each_occurrence_its_own_position
    source = StringIO.new("ABCD")
    file = HTTP::FormData::File.new(source, offset: 1, length: 2, filename: "shared")
    form_data = HTTP::FormData::Multipart.new([["entry", file], ["entry", file]], boundary: "draftboundary")

    assert_equal %w[BC BC], body_segments(form_data.to_s, "draftboundary")
    assert_equal 0, source.pos
  end

  def test_short_attachment_range_error_names_the_attachment
    source = StringIO.new("AB")
    file = HTTP::FormData::File.new(source, offset: 1, length: 5, filename: "short.bin")
    form_data = HTTP::FormData::Multipart.new([["entry", file]], boundary: "draftboundary")

    error = assert_raises(HTTP::FormData::AttachmentError) { form_data.to_s }

    assert_equal "short.bin", error.filename
    assert_includes error.message, "entry"
    assert_includes error.message, "short.bin"
  end

  def test_rewind
    @form_data.read
    @form_data.rewind

    assert_equal @form_data.to_s, @form_data.read
  end

  def test_content_length
    assert_equal @form_data.to_s.bytesize, @form_data.content_length
  end

  # --- Content type ---

  def test_content_type_matches_pattern
    assert_match(%r{^multipart/form-data; boundary=#{BOUNDARY_PATTERN}$}o, @form_data.content_type)
  end

  def test_content_type_with_user_defined_boundary
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "my-boundary")

    assert_equal "multipart/form-data; boundary=my-boundary", form_data.content_type
  end

  def test_content_type_with_custom_type
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "b", content_type: "multipart/related")

    assert_equal "multipart/related; boundary=b", form_data.content_type
  end

  def test_content_type_with_multipart_mixed
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "b", content_type: "multipart/mixed")

    assert_equal "multipart/mixed; boundary=b", form_data.content_type
  end

  def test_content_type_default_is_form_data
    assert_equal "multipart/form-data", HTTP::FormData::Multipart::DEFAULT_CONTENT_TYPE
  end

  def test_content_type_converts_to_string
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "b", content_type: :"multipart/related")

    assert_equal "multipart/related; boundary=b", form_data.content_type
    assert_instance_of String, form_data.content_type
  end

  # --- Boundary ---

  def test_boundary_matches_pattern
    assert_match(BOUNDARY_PATTERN, @form_data.boundary)
  end

  def test_boundary_with_user_defined_value
    form_data = HTTP::FormData::Multipart.new(@params, boundary: "my-boundary")

    assert_equal "my-boundary", form_data.boundary
  end

  def test_boundary_is_frozen_string
    assert_predicate @form_data.boundary, :frozen?
    assert_instance_of String, @form_data.boundary
  end

  def test_boundary_with_symbol_value
    form_data = HTTP::FormData::Multipart.new({ foo: "bar" }, boundary: :"my-sym-boundary")

    assert_equal "my-sym-boundary", form_data.boundary
    assert_instance_of String, form_data.boundary
  end

  def test_generate_boundary
    assert_match(BOUNDARY_PATTERN, HTTP::FormData::Multipart.generate_boundary)
  end

  # --- Param ---

  def test_parts_with_nil_data
    form = HTTP::FormData::Multipart.new(nil, boundary: "test-boundary")

    assert_equal "--test-boundary--\r\n", form.to_s
  end

  def test_param_converts_name_to_string
    part = HTTP::FormData::Part.new("val")
    body = HTTP::FormData::Multipart.new({ 123 => part }, boundary: "b").to_s

    assert_includes body, 'name="123"'
  end

  def test_param_wraps_non_part_value
    body = HTTP::FormData::Multipart.new({ foo: "raw_string" }, boundary: "b").to_s

    assert_includes body, "raw_string"
    refute_includes body, "Content-Type:"
  end

  def test_param_uses_part_directly
    part = HTTP::FormData::Part.new("part_body", content_type: "text/plain")
    body = HTTP::FormData::Multipart.new({ foo: part }, boundary: "b").to_s

    assert_includes body, "part_body"
    assert_includes body, "Content-Type: text/plain"
  end

  def test_param_header_contains_content_disposition
    body = HTTP::FormData::Multipart.new({ myfield: "val" }, boundary: "b").to_s

    assert_includes body, "Content-Disposition: form-data; name=\"myfield\""
  end

  def test_param_includes_content_type_when_present
    part = HTTP::FormData::Part.new("val", content_type: "application/json")
    body = HTTP::FormData::Multipart.new({ f: part }, boundary: "b").to_s

    assert_includes body, "Content-Type: application/json\r\n"
  end

  def test_param_excludes_content_type_when_nil
    part = HTTP::FormData::Part.new("val")
    body = HTTP::FormData::Multipart.new({ f: part }, boundary: "b").to_s

    refute_includes body, "Content-Type:"
  end

  def test_param_footer_is_crlf
    body = HTTP::FormData::Multipart.new({ f: "v" }, boundary: "b").to_s

    assert_includes body, "v\r\n--b--"
  end
end
