require "test_helper"
require "shrine/plugins/derivatives"

describe Shrine::Plugins::Derivatives, "resumable groups" do
  class FailingMemoryStorage < Shrine::Storage::Memory
    attr_accessor :remaining

    def upload(io, id, **options)
      if remaining == 0
        raise IOError, "storage unavailable"
      end

      self.remaining -= 1 if remaining

      super
    end
  end

  before do
    @calls = []
    calls = @calls

    @attacher = attacher do
      plugin :derivatives

      self::Attacher.derivatives :reports do |original|
        content = original.read

        {
          summary: -> {
            calls << [:summary, content]
            StringIO.new("summary-#{content}")
          },
          detail: -> {
            calls << [:detail, content]
            StringIO.new("detail-#{content}")
          },
        }
      end
    end
  end

  it "keeps an incomplete group in preview without touching the business derivatives" do
    failing_storage = FailingMemoryStorage.new
    failing_storage.remaining = 1
    @attacher.shrine_class.storages[:cache] = failing_storage

    @attacher.attach(fakeio("one"))

    error = assert_raises(Shrine::Plugins::Derivatives::Error) do
      @attacher.create_derivatives(:reports, paths: [:summary, :detail])
    end

    assert_instance_of Shrine::Plugins::Derivatives::Result, error.result
    assert_equal [[:summary], [:detail]], error.result.manifest[:expected_paths]
    assert_equal [[:detail]], error.result.pending_paths
    assert_equal Hash.new, @attacher.derivatives

    recovery = @attacher.derivatives_recovery
    assert_equal :incomplete, recovery[:state]
    assert_equal [[:summary]], recovery[:completed]
    assert_equal [[:detail]], recovery[:missing]
    assert_match(/\A\h{64}\z/, recovery[:source]["digest"])
  end

  it "resumes only the missing steps and promotes the complete group on commit" do
    failing_storage = FailingMemoryStorage.new
    failing_storage.remaining = 1
    @attacher.shrine_class.storages[:cache] = failing_storage

    @attacher.attach(fakeio("one"))

    assert_raises(Shrine::Plugins::Derivatives::Error) do
      @attacher.create_derivatives(:reports, paths: [:summary, :detail])
    end

    failing_storage.remaining = nil
    @calls.clear

    @attacher.create_derivatives(:reports, paths: [:summary, :detail])

    assert_equal [[:detail, "one"]], @calls
    assert_equal "summary-one", @attacher.derivatives[:summary].read
    assert_equal "detail-one",  @attacher.derivatives[:detail].read
    assert_equal :store, @attacher.derivatives[:summary].storage_key
    assert_equal :store, @attacher.derivatives[:detail].storage_key

    recovery = @attacher.derivatives_recovery
    assert_equal :committed, recovery[:state]
    assert_equal [[:summary], [:detail]], recovery[:completed]
    assert_equal [], recovery[:missing]
    assert_equal 1, recovery[:processor_calls]
    assert_equal 1, recovery[:step_calls]
  end

  it "doesn't reuse summaries when the source at the same location changed" do
    @attacher.attach(fakeio("one"), location: "same-location")
    @attacher.create_derivatives(:reports, paths: [:summary, :detail])

    other = @attacher.shrine_class::Attacher.new
    other.attach(fakeio("two"), location: "same-location")

    assert_equal @attacher.file.id, other.file.id

    @calls.clear

    @attacher.create_derivatives(:reports, other.file, paths: [:summary, :detail])

    assert_equal [[:summary, "two"], [:detail, "two"]], @calls
    assert_equal "summary-two", @attacher.derivatives[:summary].read
    assert_equal "detail-two",  @attacher.derivatives[:detail].read

    assert_equal 1, @attacher.derivatives_history.size
    old_manifest = @attacher.derivatives_history.first
    assert_equal [[:summary], [:detail]], old_manifest[:expected_paths]
    assert_equal "one", old_manifest[:entries]
      .find { |entry| entry[:path] == [:summary] }
      .fetch(:file)
      .open { |io| io.read }
      .sub("summary-", "")

    assert_equal 2, @attacher.derivatives_manifest[:revision]

    reloaded = @attacher.shrine_class::Attacher.from_data(@attacher.data)
    assert_equal 1, reloaded.derivatives_history.size
    assert_equal "summary-two", reloaded.derivatives[:summary].read
  end

  it "skips processing entirely when the same source and settings are redone" do
    @attacher.attach(fakeio("one"))
    @attacher.create_derivatives(:reports, paths: [:summary, :detail])

    first_version = @attacher.derivatives_manifest[:version]
    first_files   = @attacher.derivatives.transform_values { |file| file.data }
    first_data    = @attacher.data

    @calls.clear

    restored = @attacher.shrine_class::Attacher.from_data(@attacher.data)
    restored.create_derivatives(:reports, paths: [:summary, :detail])

    assert_empty @calls
    assert_equal first_version, restored.derivatives_manifest[:version]
    assert_equal first_files, restored.derivatives.transform_values { |file| file.data }
    assert_equal first_data, restored.data

    recovery = restored.derivatives_recovery
    assert_equal 0, recovery[:processor_calls]
    assert_equal 0, recovery[:step_calls]
    assert_equal [[:summary], [:detail]], recovery[:reused]
  end

  it "creates a new version when processor settings change" do
    @attacher.attach(fakeio("one"))
    @attacher.create_derivatives(:reports, settings: { quality: 1 }, paths: [:summary, :detail])

    first_version = @attacher.derivatives_manifest[:version]

    @calls.clear

    @attacher.create_derivatives(:reports, settings: { quality: 2 }, paths: [:summary, :detail])

    refute_equal first_version, @attacher.derivatives_manifest[:version]
    assert_equal [[:summary, "one"], [:detail, "one"]], @calls
    assert_equal 1, @attacher.derivatives_history.size
    assert_equal 2, @attacher.derivatives_manifest[:revision]
  end
end
