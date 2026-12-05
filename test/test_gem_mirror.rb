require 'builder/xchar'

require "rubygems_plugin"
require "rubygems/mirror"
require "rubygems/mirror/test_setup"

require "minitest/autorun"
require "tmpdir"
require "zlib"

class TestGemMirror < Minitest::Test
  include Gem::Mirror::TestSetup

  # Used to make sure we don't raise on construction, works against defaults
  def opts
    ['http://localhost:8808/', mirror_path, 1]
  end

  def test_update_specs
    with_server do
      mirror = Gem::Mirror.new(*opts)
      mirror.update_specs
      Gem::Mirror::SPECS_FILES.each do |sf|
        assert File.exist?(mirror_path + "/#{sf}.gz")
      end
    end
  end

  def test_update_specs_keeps_the_previous_set_on_failure
    Dir.mktmpdir do |dir|
      mirror = Gem::Mirror.new("http://example.test/", dir, 1, 1, true)
      files = Gem::Mirror::SPECS_FILES

      files.each_with_index do |sf, index|
        File.binwrite(File.join(dir, sf), Marshal.dump(["old-#{index}"]))
      end

      failing = true
      fetcher = Object.new
      fetcher.define_singleton_method(:fetch) do |_uri, path|
        index = files.index(File.basename(path, ".gz"))
        data = failing && index == 1 ? "bad" : Zlib.gzip(Marshal.dump(["new-#{index}"]))
        File.binwrite(path, data)
      end
      mirror.instance_variable_set(:@fetcher, fetcher)

      refute mirror.update_specs
      assert_equal files.map { |sf| "old-#{files.index(sf)}" },
                   files.map { |sf| Marshal.load(File.binread(File.join(dir, sf))).first }

      failing = false
      assert mirror.update_specs
      assert_equal files.map { |sf| "new-#{files.index(sf)}" },
                   files.map { |sf| Marshal.load(File.binread(File.join(dir, sf))).first }
    end
  end

  def test_update_gems
    with_server do
      mirror = Gem::Mirror.new(*opts)

      updates = 0
      mirror.update_gems { updates += 1 }

      source_gems, mirror_gems = [source_path, mirror_path].map do |path|
        Dir[path + '/gems/*'].map { |f| File.basename(f) }
      end

      source_rz_specs, mirror_rz_specs = [source_path, mirror_path].map do |path|
        Dir[path + "/quick/Marshal.#{Gem.marshal_version}/*"].map { |f| File.basename(f) }
      end

      assert_equal source_gems, mirror_gems
      assert_equal source_rz_specs, mirror_rz_specs
      # XXX(raggi): need to figure out how to hide the system gems in 2.0
      assert 10 <= updates
    end
  end

  def test_delete_gems
    with_server do
      mirror = Gem::Mirror.new(*opts)
      FileUtils.mkdir_p mirror.to('gems')
      FileUtils.touch mirror.to('gems', 'd-1.0.gem')

      updates = 0
      mirror.delete_gems { updates += 1 }

      gems = Dir[mirror_path + '/gems/*.gem'].map { |f| File.basename f }
      assert_equal [], gems
      assert_equal 1, updates
    end
  end
end
