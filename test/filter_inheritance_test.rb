require "test_helper"

class FilterInheritanceTest < Minitest::Spec
  NoteModel = Struct.new(:note)

  Normalize = ->(input, _options) { input.downcase }
  Preserve  = ->(input, _options) { input }
  Upcase    = ->(input, _options) { input.upcase }
  AddSource = ->(input, _options) { "#{input}-manual" }
  AddRender = ->(input, _options) { "#{input}-rendered" }

  class AnonymousBase < Representable::Decorator
    include Representable::Hash

    property :note,
             parse_filter:  [FilterInheritanceTest::Normalize, FilterInheritanceTest::AddSource],
             render_filter: [FilterInheritanceTest::AddRender, FilterInheritanceTest::AddSource]
  end

  class AnonymousPatched < AnonymousBase
    property :note, parse_filter: FilterInheritanceTest::Preserve
  end

  class AnonymousWithoutSource < AnonymousBase
    property :note, parse_filter: Representable::DeleteFilter(index: 1)
  end

  class RenderPatched < AnonymousBase
    property :note, render_filter: FilterInheritanceTest::Preserve
  end

  def parse_with(representer, input="Hello")
    NoteModel.new.tap { |model| representer.new(model).from_hash("note" => input) }.note
  end

  it "updates only the addressed inherited parse step and keeps its tail" do
    _(parse_with(AnonymousBase)).must_equal "hello-manual"
    _(parse_with(AnonymousPatched)).must_equal "Hello-manual"
    _(parse_with(AnonymousBase)).must_equal "hello-manual"
  end

  it "keeps render filters independent and reusable" do
    _(AnonymousBase.new(NoteModel.new("Hello")).to_hash).must_equal({"note" => "Hello-rendered-manual"})
    _(AnonymousPatched.new(NoteModel.new("Hello")).to_hash).must_equal({"note" => "Hello-rendered-manual"})
    _(RenderPatched.new(NoteModel.new("Hello")).to_hash).must_equal({"note" => "Hello-manual"})
  end

  it "removes a step in one derived chain without changing siblings" do
    _(parse_with(AnonymousWithoutSource)).must_equal "hello"
    _(parse_with(AnonymousPatched)).must_equal "Hello-manual"
  end

  it "appends plain filters when the property is explicitly inherited" do
    representer = Class.new(AnonymousBase) do
      property :note,
               inherit: true,
               parse_filter: ->(input, _options) { "#{input}!" }
    end

    _(parse_with(representer)).must_equal "hello-manual!"
    _(parse_with(AnonymousBase)).must_equal "hello-manual"
  end

  class NamedBase < Representable::Decorator
    include Representable::Hash

    property :note, parse_filter: [
      Representable.Filter(:normalize, FilterInheritanceTest::Normalize),
      Representable.Filter(:source, FilterInheritanceTest::AddSource)
    ]
  end

  class NamedReplacement < NamedBase
    property :note, parse_filter: Representable.ReplaceFilter(:normalize, FilterInheritanceTest::Preserve)
  end

  class NamedWithoutSource < NamedBase
    property :note, parse_filter: Representable.DeleteFilter(:source)
  end

  Dependent = ->(input, _options) { "#{input}-dependent" }

  class DependencyBase < Representable::Decorator
    include Representable::Hash

    property :note, parse_filter: [
      Representable.Filter(:normalize, FilterInheritanceTest::Normalize),
      Representable.Filter(:source, FilterInheritanceTest::AddSource),
      Representable.Filter(:dependent, FilterInheritanceTest::Dependent)
    ]
  end

  class DependencyCurrent < DependencyBase
    property :note, parse_filter: Representable.ReplaceFilter(:normalize, FilterInheritanceTest::Preserve)
  end

  it "replaces and deletes named steps in place" do
    _(parse_with(NamedBase)).must_equal "hello-manual"
    _(parse_with(NamedReplacement)).must_equal "Hello-manual"
    _(parse_with(NamedWithoutSource)).must_equal "hello"
  end

  it "passes a replacement result to later steps without changing a published version" do
    _(parse_with(DependencyBase)).must_equal "hello-manual-dependent"
    _(parse_with(DependencyCurrent)).must_equal "Hello-manual-dependent"
    _(parse_with(DependencyBase)).must_equal "hello-manual-dependent"
  end

  it "supports a replacement hash" do
    representer = Class.new(NamedBase) do
      property :note, parse_filter: {replace: :normalize, with: FilterInheritanceTest::Preserve}
    end

    _(parse_with(representer)).must_equal "Hello-manual"
  end

  it "updates filters even when another property option changes" do
    representer = Class.new(NamedBase) do
      property :note, as: :note, parse_filter: Representable::DeleteFilter(:source)
    end

    _(parse_with(representer)).must_equal "hello"
  end

  it "rejects a named step that does not exist while defining the representer" do
    error = assert_raises(Representable::Pipeline::StepNotFound) do
      Class.new(NamedBase) do
        property :note, parse_filter: Representable.DeleteFilter(:missing)
      end
    end

    _(error.message).must_match ":parse_filter"
    _(error.message).must_match "note"
  end

  it "requires an occurrence when the same name appears more than once" do
    duplicate = Class.new(Representable::Decorator) do
      include Representable::Hash

      property :note, parse_filter: [
        Representable.Filter(:normalize, FilterInheritanceTest::Normalize),
        Representable.Filter(:normalize, FilterInheritanceTest::Preserve),
        Representable.Filter(:source, FilterInheritanceTest::AddSource)
      ]
    end

    assert_raises(Representable::Pipeline::AmbiguousStep) do
      Class.new(duplicate) do
        property :note, parse_filter: Representable.ReplaceFilter(:normalize, FilterInheritanceTest::Preserve)
      end
    end

    representer = Class.new(duplicate) do
      property :note, parse_filter: Representable.ReplaceFilter(:normalize, FilterInheritanceTest::Upcase, occurrence: 2)
    end

    _(representer.definitions.get(:note)[:parse_filter].length).must_equal 3
    _(parse_with(representer)).must_equal "HELLO-manual"
  end

  it "reports an out-of-range index during definition" do
    assert_raises(Representable::Pipeline::StepNotFound) do
      Class.new(NamedBase) do
        property :note, parse_filter: Representable::DeleteFilter(index: 2)
      end
    end
  end

  it "rejects an update operation when there is no inherited pipeline" do
    assert_raises(Representable::Pipeline::StepNotFound) do
      Class.new(Representable::Decorator) do
        include Representable::Hash
        property :note, parse_filter: Representable::DeleteFilter(:source)
      end
    end
  end

  it "exposes step names and execution order" do
    _(NamedBase.definitions.get(:note)[:parse_filter].step_names).must_equal %w[normalize source]

    trace = []
    NamedBase.new(NoteModel.new).from_hash({"note" => "Hello"}, pipeline_trace: trace)
    filter_steps = trace.select { |property, _step| property == "note" }.map(&:last)

    _(filter_steps).must_include "normalize"
    _(filter_steps).must_include "source"
  end
end
