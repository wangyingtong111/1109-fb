# frozen_string_literal: true

RSpec.describe "Dry::Struct.projection" do
  before do
    module Test
      class InternalContract < Dry::Struct
        attribute :code, "string"
      end

      StoreContract = InternalContract.projection(:code)
    end
  end

  it "builds a standalone struct from a subset of attributes" do
    contract = Test::StoreContract.new(code: "C-1")

    expect(contract.code).to eql("C-1")
    expect(Test::StoreContract.attribute_names).to eql([:code])
    expect(Test::StoreContract.superclass).to be(Dry::Struct)
    expect(Test::StoreContract).not_to be <= Test::InternalContract
  end

  it "accepts arrays of keys" do
    projected = Test::InternalContract.projection(%i[code])

    expect(projected.attribute_names).to eql([:code])
  end

  context "when the source gains a required attribute later" do
    before do
      Test::InternalContract.attribute :ref, "string"
    end

    it "keeps accepting input with only the projected keys" do
      contract = Test::StoreContract.new(code: "C-1")

      expect(contract.code).to eql("C-1")
    end

    it "doesn't leak the late attribute into reflection" do
      expect(Test::StoreContract.attribute_names).to eql([:code])
    end

    it "doesn't leak the late attribute into the output" do
      expect(Test::StoreContract.new(code: "C-1").to_h).to eql(code: "C-1")
    end

    it "doesn't define an accessor for the late attribute" do
      expect(Test::StoreContract.new(code: "C-1")).not_to respond_to(:ref)
    end

    it "doesn't weaken the source schema" do
      expect(Test::InternalContract.attribute_names).to eql(%i[code ref])
      expect { Test::InternalContract.new(code: "C-1") }.to raise_error(Dry::Struct::Error)
      expect(Test::InternalContract.new(code: "C-1", ref: "R-1").ref).to eql("R-1")
    end

    it "keeps source instances readable through the original contract" do
      receipt = Test::InternalContract.new(code: "C-1", ref: "R-1")

      expect(receipt.to_h).to eql(code: "C-1", ref: "R-1")
    end

    it "lets regular subclasses validate the late attribute" do
      class Test::SubContract < Test::InternalContract
      end

      expect(Test::SubContract.attribute_names).to eql(%i[code ref])
      expect { Test::SubContract.new(code: "C-1") }.to raise_error(Dry::Struct::Error)
    end

    it "keeps attributes_from syncing late attributes" do
      class Test::SyncedContract < Dry::Struct
        attributes_from Test::InternalContract
      end

      expect(Test::SyncedContract.attribute_names).to eql(%i[code ref])
    end
  end

  context "with :except" do
    before do
      module Test
        class WideContract < Dry::Struct
          attribute :code, "string"
          attribute :ref, "string"
          attribute :note, "string"
        end
      end
    end

    it "excludes the listed attributes and keeps the rest" do
      projected = Test::WideContract.projection(except: :ref)

      expect(projected.attribute_names).to eql(%i[code note])
      expect(projected.new(code: "C-1", note: "n").to_h).to eql(code: "C-1", note: "n")
    end

    it "raises a source-aware error for unknown exclusions" do
      expect { Test::WideContract.projection(except: :unknown) }.to raise_error(
        Dry::Struct::ProjectionError,
        /:unknown.*Test::WideContract/
      )
    end
  end

  context "with a block" do
    it "allows the projection to define attributes of its own" do
      projected = Test::InternalContract.projection(:code) do
        attribute :locale, "string"
      end

      expect(projected.attribute_names).to eql(%i[code locale])
      expect(projected.new(code: "C-1", locale: "en").locale).to eql("en")
    end

    it "raises a source-aware error when a new attribute conflicts with a projected one" do
      expect {
        Test::InternalContract.projection(:code) do
          attribute :code, "integer"
        end
      }.to raise_error(
        Dry::Struct::RepeatedAttributeError,
        /Attribute :code has already been defined \(projected from Test::InternalContract\)/
      )
    end
  end

  context "with omittable keys" do
    before do
      module Test
        class OmittableContract < Dry::Struct
          attribute :code, "string"
          attribute? :country, "string"
        end
      end
    end

    it "preserves omittable keys" do
      projected = Test::OmittableContract.projection(:code, :country)

      expect(projected.new(code: "C-1").country).to be_nil
      expect(projected.new(code: "C-1", country: "uk").country).to eql("uk")
    end
  end

  context "with invalid input" do
    it "raises a source-aware error for unknown attributes" do
      expect { Test::InternalContract.projection(:code, :missing) }.to raise_error(
        Dry::Struct::ProjectionError,
        /:missing.*Test::InternalContract/
      )
    end

    it "rejects combining keys and :except" do
      expect { Test::InternalContract.projection(:code, except: :ref) }.to raise_error(
        ArgumentError, /not both/
      )
    end

    it "rejects an empty projection" do
      expect { Test::InternalContract.projection }.to raise_error(
        ArgumentError, /at least one attribute name/
      )
    end
  end
end
