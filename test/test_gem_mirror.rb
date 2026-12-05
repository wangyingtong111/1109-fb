require 'builder/xchar'

require "rubygems_plugin"
require "rubygems/mirror"
require "rubygems/mirror/test_setup"

require "minitest/autorun"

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

  def test_migration_inventory_uses_completed_copy
    Dir.mktmpdir do |dir|
      mirror = Gem::Mirror.new('https://example.test/source', dir, 1, 1, true, true)
      flat = File.join(dir, 'gems')
      FileUtils.mkdir_p(flat)

      name = 'alpha-1.gem'
      sharded = File.join(flat, mirror.hash(name))
      FileUtils.mkdir_p(File.dirname(sharded))
      File.write(sharded, 'partial')
      File.write(File.join(flat, name), 'valid')

      entry = mirror.existing_gems.first

      assert_equal name, entry.name
      assert_equal :flat, entry.source
      assert_equal :migration_blocked, entry.migration_state
      assert_equal :sharded_copy_not_verified, entry.completion_reason_code
      assert_includes entry.completion_reason, name
      assert_equal 'valid', File.read(File.join(flat, mirror.hash(entry)))

      File.write(sharded, 'replacement')
      mirror.complete_migration(name)
      entry = mirror.existing_gems.first

      assert_equal :hashed, entry.source
      assert_equal :switched_duplicate, entry.migration_state
      assert_equal 'replacement', File.read(File.join(flat, mirror.hash(entry)))
    end
  end

  def test_migration_plan_waits_for_verified_copy_before_reclaiming
    Dir.mktmpdir do |dir|
      mirror = Gem::Mirror.new('https://example.test/source', dir, 1, 1, true, true)
      flat = File.join(dir, 'gems')
      FileUtils.mkdir_p(flat)

      name = 'alpha-1.gem'
      old_path = File.join(flat, name)
      sharded_path = File.join(flat, mirror.hash(name))
      FileUtils.mkdir_p(File.dirname(sharded_path))
      File.write(old_path, 'old')
      File.write(sharded_path, 'partial')

      plan = mirror.migration_plan
      assert_equal [name], plan.completions.map(&:name)
      assert_equal [], plan.reclaim

      File.write(sharded_path, 'replacement')
      mirror.complete_migration(name)
      plan = mirror.migration_plan

      assert_equal [], plan.completions
      assert_equal [old_path], plan.reclaim.map(&:path)
      assert File.exist?(old_path)

      mirror.reclaim_duplicates
      refute File.exist?(old_path)
      assert File.exist?(sharded_path)
    end
  end
end
