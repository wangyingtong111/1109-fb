# frozen_string_literal: true

require "test_helper"

class MultipartLifecycleTest < Minitest::Test
  cover "HTTP::FormData::Multipart*"
  include FixturesHelper

  def setup
    @path = fixture("the-http-gem.info")
    @content = @path.read(mode: "rb")
  end

  # --- Pre-send ownership inspection ---

  def test_files_starts_empty_for_plain_form
    form = HTTP::FormData::Multipart.new({ "note" => "hi" })

    assert_empty form.files
  end

  def test_caller_provided_files_are_not_claimed
    shared = HTTP::FormData::File.new(@path.to_s)
    form = HTTP::FormData::Multipart.new({ "shared" => shared })

    assert_empty form.files
    assert_nil shared.form
  end

  def test_attach_opens_path_and_claims_the_attachment
    form = HTTP::FormData::Multipart.new({ "note" => "hi" })
    upload = form.attach("upload", @path.to_s)

    assert_instance_of HTTP::FormData::File, upload
    assert_equal [upload], form.files
    assert_same form, upload.form
    assert_includes form.to_s, @content
  end

  def test_attach_accepts_pathname
    form = HTTP::FormData::Multipart.new({})
    upload = form.attach("upload", @path)

    assert_equal [upload], form.files
    assert_includes form.to_s, @content
  end

  def test_attach_accepts_an_io
    io = StringIO.new("mem")
    form = HTTP::FormData::Multipart.new({})
    upload = form.attach("upload", io, filename: "mem.txt")

    assert_equal [upload], form.files
    assert_includes form.to_s, "mem"
  end

  def test_attach_appends_a_named_part
    form = HTTP::FormData::Multipart.new({ "note" => "hi" }, boundary: "b")
    form.attach("upload", @path.to_s)

    body = form.to_s

    assert_includes body, %(name="upload"; filename="the-http-gem.info")
    assert_includes body, "--b--"
  end

  def test_same_attachment_is_tracked_once_per_form
    form = HTTP::FormData::Multipart.new({})
    upload = form.attach("upload", @path.to_s)

    form.send(:register_file, upload)

    assert_equal [upload], form.files
  end

  def test_construction_claims_a_file_tagged_to_the_form
    # A form that opens a path on the caller's behalf while building its
    # parts must register the resulting attachment as form-owned.
    form_class = Class.new(HTTP::FormData::Multipart) do
      define_method(:parts) do |data|
        HTTP::FormData.ensure_data(data).flat_map do |name, values|
          Array(values).map do |value|
            file = HTTP::FormData::File.new(value)
            register_file(file)
            HTTP::FormData::Multipart::Param.new(name, file)
          end
        end
      end
    end

    form = form_class.new([["upload", @path.to_s]], boundary: "b")
    upload = form.files.first

    assert_equal 1, form.files.size
    assert_same form, upload.form
    assert_includes form.to_s, @content

    form.close

    assert_empty form.files
    assert_raises(IOError) { upload.read }
  end

  # --- End of lifecycle reclamation ---

  def test_close_releases_only_form_opened_attachment
    shared = HTTP::FormData::File.new(@path.to_s)
    form_a = HTTP::FormData::Multipart.new({ "shared" => shared })
    owned = form_a.attach("mine", @path.to_s)

    form_a.read(8)
    form_a.close

    assert_raises(IOError) { owned.read }
    assert_empty form_a.files
    assert_equal @content, shared.read
  end

  def test_close_keeps_shared_file_usable_by_another_form
    shared = HTTP::FormData::File.new(@path.to_s)

    form_a = HTTP::FormData::Multipart.new({ "shared" => shared })
    form_a.attach("mine", @path.to_s)
    form_a.read(8)
    form_a.close

    form_b = HTTP::FormData::Multipart.new({ "shared" => shared })

    assert_empty form_b.files
    assert_includes form_b.to_s, @content
    assert_equal @content, shared.tap(&:rewind).read

    form_b.close

    assert_equal @content, shared.tap(&:rewind).read
  end

  def test_close_does_not_touch_caller_owned_io
    io = StringIO.new("caller data")
    shared = HTTP::FormData::File.new(io, filename: "c.txt")
    form = HTTP::FormData::Multipart.new({ "shared" => shared })

    form.close

    assert_equal "caller data", io.read
  end

  def test_close_is_idempotent_and_emits_no_extra_close
    form = HTTP::FormData::Multipart.new({})
    upload = form.attach("upload", @path.to_s)

    form.close
    assert_empty form.files

    # The second close iterates an empty list, so it never reaches the File.
    upload.define_singleton_method(:close) { raise "must not be closed again" }
    form.close
  end

  def test_closing_one_form_does_not_affect_another_form
    form_a = HTTP::FormData::Multipart.new({})
    upload_a = form_a.attach("a", @path.to_s)
    form_b = HTTP::FormData::Multipart.new({})
    upload_b = form_b.attach("b", @path.to_s)

    form_a.close

    assert_raises(IOError) { upload_a.read }
    assert_equal @content, upload_b.read
    assert_equal [upload_b], form_b.files
  end

  # --- Construction failure cleanup ---

  def test_failed_construction_reclaims_already_opened_attachment
    form_class = Class.new(HTTP::FormData::Multipart) do
      define_method(:parts) do |data|
        HTTP::FormData.ensure_data(data).flat_map do |name, values|
          Array(values).map do |value|
            if name == "first"
              file = HTTP::FormData::File.new(value)
              register_file(file)
              HTTP::FormData::Multipart::Param.new(name, file)
            else
              raise "boom while building #{name}"
            end
          end
        end
      end
    end

    error = assert_raises(RuntimeError) do
      form_class.new([["first", @path.to_s], ["second", "x"]], boundary: "b")
    end

    assert_equal "boom while building second", error.message
  end

  def test_failed_construction_closes_underlying_handle
    opened = nil
    form_class = Class.new(HTTP::FormData::Multipart) do
      define_method(:parts) do |data|
        HTTP::FormData.ensure_data(data).flat_map do |name, values|
          Array(values).map do |value|
            if name == "first"
              file = HTTP::FormData::File.new(value)
              register_file(file)
              opened = file
              HTTP::FormData::Multipart::Param.new(name, file)
            else
              raise "boom"
            end
          end
        end
      end
    end

    assert_raises(RuntimeError) do
      form_class.new([["first", @path.to_s], ["second", "x"]])
    end

    refute_nil opened
    assert_raises(IOError) { opened.read }
  end
end
