require "test_helper"

# Tests for `cache_prepare: true`, which allows several properties to explicitly
# reuse one prepare source. The prepared object is memoized per render call, keyed
# by the actual prepare source, the input object and the call's user_options.
class CachedPrepareTest < BaseTest
  # The "material" referenced by several blocks of one document.
  Material = Struct.new(:code, :label)

  # Result of the expensive "local worksheet" lookup happening in prepare:.
  class PreparedMaterial
    attr_accessor :code, :label, :mode, :summary_line

    def initialize(code = nil, label = nil, mode = nil)
      @code, @label, @mode = code, label, mode
      @summary_line = "#{code} (#{mode})" if code
    end
  end

  # Simulates the local worksheet queried from prepare:. Records every access.
  class Worksheet
    attr_reader :calls

    def initialize
      @calls = []
    end

    def fetch(material, mode)
      @calls << [material.code, mode]
      raise "worksheet offline" if mode == :offline
      return if mode == :unknown # lookup miss.

      PreparedMaterial.new(material.code, material.label, mode)
    end
  end

  # One shared prepare source reused by all blocks below.
  PREPARE = ->(options) do
    user_options = options[:user_options]

    user_options.fetch(:worksheet).fetch(options[:input], user_options[:mode])
  end

  Page = Struct.new(:material, :brief, :detail)

  class MaterialDecorator < Representable::Decorator
    include Representable::Hash

    property :summary_line
    property :label
  end

  class SectionDecorator < Representable::Decorator
    include Representable::Hash

    property :material,
             prepare: PREPARE,
             cache_prepare: true,
             decorator: MaterialDecorator
  end

  class UncachedSectionDecorator < Representable::Decorator
    include Representable::Hash

    # without :cache_prepare, prepare: has to return the decorated object itself.
    property :material,
             prepare: ->(options) { MaterialDecorator.new(PREPARE.(options)) },
             decorator: MaterialDecorator
  end

  class PageDecorator < Representable::Decorator
    include Representable::Hash

    property :overview, getter: ->(*) { self }, decorator: SectionDecorator
    property :audit, getter: ->(*) { self }, decorator: SectionDecorator
    property :appendix, getter: ->(*) { self }, decorator: SectionDecorator
  end

  class UncachedPageDecorator < Representable::Decorator
    include Representable::Hash

    property :overview, getter: ->(*) { self }, decorator: UncachedSectionDecorator
    property :audit, getter: ->(*) { self }, decorator: UncachedSectionDecorator
    property :appendix, getter: ->(*) { self }, decorator: UncachedSectionDecorator
  end

  let(:worksheet) { Worksheet.new }
  let(:material) { Material.new("M-1", "Label") }
  let(:page) { Page.new(material) }

  let(:section_options) do
    {
      overview: {user_options: {worksheet: worksheet, mode: :summary}},
      audit: {user_options: {worksheet: worksheet, mode: :detail}},
      appendix: {user_options: {worksheet: worksheet, mode: :summary}}
    }
  end

  describe "one document referencing the same object several times" do
    it "prepares once per actual options and re-prepares on the next render" do
      hash = PageDecorator.new(page).to_hash(section_options)

      # identical options (overview/appendix) share one prepare, audit gets its own.
      _(hash).must_equal({
        "overview" => {"material" => {"summary_line" => "M-1 (summary)", "label" => "Label"}},
        "audit" => {"material" => {"summary_line" => "M-1 (detail)", "label" => "Label"}},
        "appendix" => {"material" => {"summary_line" => "M-1 (summary)", "label" => "Label"}}
      })
      _(worksheet.calls).must_equal [["M-1", :summary], ["M-1", :detail]]

      # the next independent render re-reads the modified material.
      material.label = "Rewritten"

      hash = PageDecorator.new(page).to_hash(section_options)

      _(hash["overview"]["material"]["label"]).must_equal "Rewritten"
      _(worksheet.calls.size).must_equal 4
    end

    it "runs prepare per reference without the opt-in" do
      UncachedPageDecorator.new(page).to_hash(section_options)

      _(worksheet.calls.size).must_equal 3
    end

    it "honors an explicitly passed store and can be disabled" do
      store = {}

      PageDecorator.new(page).to_hash(section_options.merge(prepare_cache: store))

      _(store.size).must_equal 2 # summary and detail.
      _(store.values).must_be :all?, ->(value) { value.instance_of?(PreparedMaterial) }

      PageDecorator.new(page).to_hash(section_options.merge(prepare_cache: nil))

      _(worksheet.calls.size).must_equal 2 + 3 # caching disabled: one call per section.
    end

    it "propagates the real error and stays retryable" do
      failing = section_options.merge(overview: {user_options: {worksheet: worksheet, mode: :offline}})

      error = _(-> { PageDecorator.new(page).to_hash(failing) }).must_raise(RuntimeError)
      _(error.message).must_equal "worksheet offline"

      # the failure was not cached: the same render fails again, re-reading the source.
      _(-> { PageDecorator.new(page).to_hash(failing) }).must_raise(RuntimeError)

      hash = PageDecorator.new(page).to_hash(section_options)

      _(hash["overview"]["material"]["summary_line"]).must_equal "M-1 (summary)"
      _(worksheet.calls.size).must_equal 1 + 1 + 2
    end
  end

  describe "distinguishing results" do
    class LookupDecorator < Representable::Decorator
      include Representable::Hash

      property :first_lookup,
               getter: ->(*) { material },
               prepare: PREPARE,
               cache_prepare: true,
               decorator: MaterialDecorator
      property :second_lookup,
               getter: ->(*) { material },
               prepare: PREPARE,
               cache_prepare: true,
               decorator: MaterialDecorator
      property :internal_note, getter: ->(*) { "secret" }, readable: false
    end

    it "distinguishes an empty lookup result from a field that is not rendered" do
      hash = LookupDecorator.new(page).to_hash(user_options: {worksheet: worksheet, mode: :unknown})

      # the invalid option renders an explicit nil, the unreadable field is absent.
      _(hash).must_equal({"first_lookup" => nil, "second_lookup" => nil})
      _(worksheet.calls).must_equal [["M-1", :unknown]] # the nil result is prepared only once.
    end
  end

  describe "read-only flags and plain properties" do
    class ReadOnlyDecorator < Representable::Decorator
      include Representable::Hash

      property :code, writeable: false
      property :label
    end

    it "still reads writeable: false and plain properties via the normal interface" do
      _(ReadOnlyDecorator.new(material).to_hash).must_equal({"code" => "M-1", "label" => "Label"})

      target = Material.new
      ReadOnlyDecorator.new(target).from_hash("code" => "X", "label" => "Y")

      _(target.code).must_be_nil
      _(target.label).must_equal "Y"
    end

    class ReadOnlySectionDecorator < Representable::Decorator
      include Representable::Hash

      property :material,
               prepare: PREPARE,
               cache_prepare: true,
               writeable: false,
               decorator: MaterialDecorator
    end

    it "does not consult the shared prepare source for read-only properties when parsing" do
      target = Page.new

      ReadOnlySectionDecorator.new(target).from_hash(
        {"material" => {"summary_line" => "x"}}, user_options: {worksheet: worksheet, mode: :summary}
      )
      ReadOnlySectionDecorator.new(target).from_hash(
        {"material" => {"summary_line" => "x"}}, user_options: {worksheet: worksheet, mode: :detail}
      )

      _(worksheet.calls).must_equal [] # neither mode reads the read-only property.
      _(target.material).must_be_nil

      target.material = material

      hash = ReadOnlySectionDecorator.new(target).to_hash(user_options: {worksheet: worksheet, mode: :summary})

      _(hash["material"]["summary_line"]).must_equal "M-1 (summary)"
    end
  end

  describe "arriving from another aggregate" do
    Line = Struct.new(:material)
    Order = Struct.new(:lines)

    class LineDecorator < Representable::Decorator
      include Representable::Hash

      property :material,
               prepare: PREPARE,
               cache_prepare: true,
               decorator: MaterialDecorator
    end

    class OrderDecorator < Representable::Decorator
      include Representable::Hash

      collection :lines, decorator: LineDecorator
    end

    it "matches the actual options, not the visit index" do
      order = Order.new([Line.new(material), Line.new(material), Line.new(material)])

      hash = OrderDecorator.new(order).to_hash(user_options: {worksheet: worksheet, mode: :summary})

      _(worksheet.calls).must_equal [["M-1", :summary]]
      _(hash["lines"].size).must_equal 3
      _(hash["lines"].first["material"]["summary_line"]).must_equal "M-1 (summary)"
    end
  end

  describe "one object as input to two representers" do
    class BriefMaterialDecorator < Representable::Decorator
      include Representable::Hash

      property :summary_line
    end

    class DetailMaterialDecorator < Representable::Decorator
      include Representable::Hash

      property :summary_line,
               getter: ->(options) { "#{summary_line}@#{options[:user_options][:window]}" }
    end

    class DualPageDecorator < Representable::Decorator
      include Representable::Hash

      property :brief,
               getter: ->(*) { material },
               prepare: PREPARE,
               cache_prepare: true,
               class: PreparedMaterial,
               decorator: BriefMaterialDecorator
      property :detail,
               getter: ->(*) { material },
               prepare: PREPARE,
               cache_prepare: true,
               class: PreparedMaterial,
               decorator: DetailMaterialDecorator
    end

    it "shares the prepared object but not branch-specific options, and parses independently" do
      store = {}

      hash = DualPageDecorator.new(page).to_hash(
        prepare_cache: store,
        user_options: {worksheet: worksheet, mode: :summary},
        detail: {user_options: {worksheet: worksheet, mode: :summary, window: "W1"}}
      )

      # both representers reuse the one prepared material, prepared with the base options.
      _(worksheet.calls).must_equal [["M-1", :summary]]
      _(store.size).must_equal 1
      _(store.values.first).must_be_instance_of PreparedMaterial # the decorated object is not cached.
      _(store.values.first.mode).must_equal :summary

      # the same-named fragment reads the actual derived result in each branch.
      _(hash).must_equal({
        "brief" => {"summary_line" => "M-1 (summary)"},
        "detail" => {"summary_line" => "M-1 (summary)@W1"}
      })

      # parsing runs each branch's own prepare and setter, never the render cache.
      target = Page.new(material)

      DualPageDecorator.new(target).from_hash(
        {"brief" => {"summary_line" => "M-1 (summary)"}, "detail" => {"summary_line" => "M-1 (summary)@W1"}},
        user_options: {worksheet: worksheet, mode: :summary}
      )

      _(worksheet.calls.size).must_equal 3 # one render prepare, two parse prepares.
      _(target.brief.summary_line).must_equal "M-1 (summary)"
      _(target.detail.summary_line).must_equal "M-1 (summary)@W1"
      _(target.brief).wont_be_same_as store.values.first # outbound content is not written back.
    end

    it "still produces the default representation" do
      prepared = PreparedMaterial.new("M-1", "Label", :summary)

      _(MaterialDecorator.new(prepared).to_hash).must_equal({
        "summary_line" => "M-1 (summary)", "label" => "Label"
      })
    end
  end
end
