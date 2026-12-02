require "test_helper"

class PartialTest < Minitest::Spec
  class Profile
    attr_accessor :people, :description, :show_description

    def initialize(people: nil, description: nil, show_description: false)
      @people = people
      @description = description
      @show_description = show_description
    end
  end

  let(:profile_representer) do
    Module.new do
      include Representable::Hash
      collection :people
      property :description
    end
  end

  it "only applies selected fields and preserves omitted ones" do
    profile = Profile.new(people: ["A"], description: "old").extend(profile_representer)

    profile.from_hash({"people" => []}, partial: [:people])

    _(profile.people).must_equal []
    _(profile.description).must_equal "old"
  end

  it "does not clear the same group again when it is not part of the next operation" do
    profile = Profile.new(people: ["A"], description: "old").extend(profile_representer)

    profile.from_hash({"people" => []}, partial: [:people])
    profile.from_hash({"description" => "new"}, partial: [:description])

    _(profile.people).must_equal []
    _(profile.description).must_equal "new"
    _(profile.selected_fields).must_equal [:description]
  end

  it "treats nil as a clear only when the property declares nil" do
    profile = Profile.new(people: ["A"], description: "old").extend(profile_representer)
    profile.from_hash({"description" => nil}, partial: true)
    _(profile.description).must_equal "old"
    _(profile.written_fields).must_equal []

    nilable_representer = Module.new do
      include Representable::Hash
      property :description, render_nil: true
    end
    profile = Profile.new(people: ["A"], description: "old").extend(nilable_representer)
    profile.from_hash({"description" => nil}, partial: true)

    _(profile.description).must_be_nil
    _(profile.written_fields).must_equal [:description]
  end

  it "does not apply defaults for omitted fields in partial mode" do
    default_representer = Module.new do
      include Representable::Hash
      property :description, default: "default"
    end
    profile = Profile.new(description: "old").extend(default_representer)

    profile.from_hash({}, partial: [:description])
    _(profile.description).must_equal "old"

    profile.from_hash({})
    _(profile.description).must_equal "default"
  end

  it "updates nested objects in place without replacing omitted fields" do
    address_class = Struct.new(:city, :zip)
    person_class = Struct.new(:address)
    address_representer = Module.new do
      include Representable::Hash
      property :city
      property :zip, default: "000"
    end
    person_representer = Module.new do
      include Representable::Hash
      property :address, class: address_class, extend: address_representer
    end
    person = person_class.new(address_class.new("old city", "old zip")).extend(person_representer)

    person.from_hash({"address" => {"city" => "new city"}}, partial: [:address])

    _(person.address.city).must_equal "new city"
    _(person.address.zip).must_equal "old zip"
  end

  it "records only fields that are actually rendered" do
    conditional_representer = Module.new do
      include Representable::Hash
      collection :people
      property :description, if: ->(*) { show_description }, render_nil: true
    end
    source = Profile.new(people: ["A"], description: "old").extend(conditional_representer)

    document = source.to_hash(partial: [:people, :description])

    _(document).must_equal({"people" => ["A"]})
    _(source.rendered_fields).must_equal [:people]

    target = Profile.new(people: ["A"], description: "keep", show_description: true).extend(conditional_representer)
    target.from_hash(document, partial: source.receipt)

    _(target.description).must_equal "keep"
  end

  it "keeps separate round-trip boundaries for two views of one object" do
    represented = Profile.new(people: ["A"], description: "old")
    first = Class.new(Representable::Decorator) do
      include Representable::Hash
      collection :people
    end.new(represented)
    second = Class.new(Representable::Decorator) do
      include Representable::Hash
      property :description
    end.new(represented)

    first.to_hash(partial: true)
    second.to_hash(partial: true)

    _(first.rendered_fields).must_equal [:people]
    _(second.rendered_fields).must_equal [:description]
  end

  it "only lets a writable branch consume the partial intent" do
    outbound = Class.new(Representable::Decorator) do
      include Representable::Hash
      collection :people, writeable: false
      property :description, writeable: false
    end
    editable = Class.new(Representable::Decorator) do
      include Representable::Hash
      collection :people
      property :description
    end

    source = outbound.new(Profile.new(people: [], description: "old"))
    document = source.to_hash(partial: [:people])
    target = Profile.new(people: ["A"], description: "keep")

    _(editable.new(target).from_hash(document, partial: source.receipt)).must_equal target
    _(target.people).must_equal []
    _(target.description).must_equal "keep"
  end

  it "does not count a no-op partial write twice" do
    profile = Profile.new(people: ["A"]).extend(profile_representer)

    profile.from_hash({"people" => []}, partial: true)
    _(profile.deleted_fields).must_equal [:people]

    profile.from_hash({"people" => []}, partial: true)

    _(profile.receipt.written_fields).must_equal []
    _(profile.receipt.deleted_fields).must_equal []
  end

  it "keeps selections and earlier pending state when a write fails" do
    failing_representer = Module.new do
      include Representable::Hash
      collection :people, setter: ->(*) { raise "write failed" }
      property :description
    end
    profile = Profile.new(people: ["A"], description: "old").extend(failing_representer)

    profile.from_hash({"description" => "pending"}, partial: [:description])
    _(profile.written_fields).must_equal [:description]

    error = assert_raises(RuntimeError) do
      profile.from_hash({"people" => []}, partial: [:people])
    end

    _(error.message).must_equal "write failed"
    _(profile.selected_fields).must_equal [:people]
    _(profile.receipt.written_fields).must_equal []
    _(profile.written_fields).must_equal [:description]
  end
end
