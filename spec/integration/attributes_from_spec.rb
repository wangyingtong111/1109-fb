# frozen_string_literal: true

RSpec.describe "Dry::Struct.attributes_from" do
  it "composes attributes at place" do
    module Test
      class Address < Dry::Struct
        attribute :city, "string"
        attribute :zipcode, "coercible.string"
      end

      class User < Dry::Struct
        attribute :name, "coercible.string"
        attributes_from Address
        attribute :age, "coercible.integer"
      end
    end

    expect(Test::User.attribute_names).to eql(
      [:name, :city, :zipcode, :age]
    )
  end

  it "composes within a nested attribute" do
    module Test
      class Address < Dry::Struct
        attribute :city, "string"
        attribute :zipcode, "coercible.string"
      end

      class User < Dry::Struct
        attribute :address do
          attributes_from Address
        end
      end
    end

    expect(Test::User.schema.key(:address).attribute_names).to eql(
      [:city, :zipcode]
    )
  end

  it "composes a nested attribute" do
    module Test
      class Address < Dry::Struct
        attribute :address do
          attribute :city, "string"
          attribute :zipcode, "coercible.string"
        end
      end

      class User < Dry::Struct
        attributes_from Address
      end
    end

    expect(Test::User.schema.key(:address).attribute_names).to eql(
      [:city, :zipcode]
    )
  end

  context "behavior" do
    before do
      module Test
        class Address < Dry::Struct
          attribute :address do
            attribute :city, "string"
            attribute :zipcode, "coercible.string"
          end
        end

        class User < Dry::Struct
          attributes_from Address
        end
      end
    end

    let(:user) { Test::User.new(address: {city: "NYC", zipcode: 123}) }

    it "adds accessors" do
      expect(user.address.city).to eql("NYC")
    end

    it "resets attribute names" do
      expect(Test::User.attribute_names).to eql(%i[address])
    end

    context "when attribute name is not a valid method name" do
      before do
        module Test
          class InvalidName < Dry::Struct
            attribute :"123", "string"
            attribute :":", "string"
            attribute :"with space", "string"
            attribute :"with-dash", "string"
          end
        end
      end

      it "adds an accessor" do
        odd_struct = Test::InvalidName.new(
          "123": "John",
          ":": "Jane",
          "with space": "Doe",
          "with-dash": "Smith"
        )
        expect(odd_struct.public_send(:"123")).to eql("John")
        expect(odd_struct.public_send(:":")).to eql("Jane")
        expect(odd_struct.public_send("with space")).to eql("Doe")
        expect(odd_struct.public_send("with-dash")).to eql("Smith")
      end
    end

    context "inheritance" do
      before do
        class Test::Person < Dry::Struct
        end

        class Test::Citizen < Test::Person
        end

        Test::Person.attributes_from(Test::Address)
      end

      let(:citizen) { Test::Citizen.new(user.to_h) }

      it "adds attributes to subclasses" do
        expect(citizen.address.city).to eql("NYC")
      end
    end

    context "omittable keys" do
      before do
        module Test
          class Address
            attribute? :country, "string"
          end

          class Person < Dry::Struct
            attributes_from Address
          end
        end
      end

      let(:person_without_country) { Test::Person.new(user.to_h) }

      let(:person_with_country) do
        Test::Person.new(
          country: "uk",
          address: {
            city: "London",
            zipcode: 234
          }
        )
      end

      it "adds omittable keys" do
        expect(person_without_country.country).to be_nil
        expect(person_with_country.country).to eql("uk")
      end
    end
  end

  context "overrides" do
    before do
      module Test
        class Note < Dry::Struct
          attribute :code, "string"
          attribute :summary, "string"
        end

        class ReceiptV1 < Dry::Struct
          attribute :note, Note
        end

        class ReceiptV2 < Dry::Struct
          attributes_from ReceiptV1, override: {note: {code: "integer"}}
        end
      end
    end

    it "replaces attributes at precise sub-paths and keeps the rest" do
      receipt = Test::ReceiptV2.new(note: {code: 7, summary: "looks good"})

      expect(receipt.note.code).to be(7)
      expect(receipt.note.summary).to eql("looks good")
    end

    it "rejects input violating the override only in the importing struct" do
      expect { Test::ReceiptV2.new(note: {code: "abc", summary: "x"}) }
        .to raise_error(Dry::Struct::Error, /ReceiptV2::Note.*:code/)

      expect(Test::ReceiptV1.new(note: {code: "abc", summary: "x"}).note.code).to eql("abc")
      expect(Test::Note.new(code: "abc", summary: "x").code).to eql("abc")
    end

    it "keeps defaults of attributes that were not overridden" do
      module Test
        class NoteWithDefault < Dry::Struct
          attribute :code, "string"
          attribute :summary, Dry::Types["string"].default("no summary".freeze)
        end

        class ReceiptWithDefault < Dry::Struct
          attributes_from NoteWithDefault, override: {code: "integer"}
        end
      end

      expect(Test::ReceiptWithDefault.new(code: 1).summary).to eql("no summary")
    end

    it "raises on unknown attribute paths" do
      expect {
        Class.new(Dry::Struct) do
          attributes_from Test::Note, override: {unknown: "integer"}
        end
      }.to raise_error(ArgumentError, /:unknown/)
    end
  end

  context "attribute sources" do
    before do
      module Test
        class Note < Dry::Struct
          attribute :code, "string"
          attribute :summary, "string"
        end

        class ReceiptV1 < Dry::Struct
          attribute :note, Note
        end

        class ReceiptV2 < Dry::Struct
          attributes_from ReceiptV1, override: {note: {code: "integer"}}
        end

        class ReceiptV3 < Dry::Struct
          attributes_from ReceiptV2
        end
      end
    end

    it "reports where each attribute was declared" do
      expect(Test::ReceiptV2.attribute_source(:note)).to be(Test::ReceiptV2)
      expect(Test::ReceiptV2::Note.attribute_source(:code)).to be(Test::ReceiptV2::Note)
      expect(Test::ReceiptV2::Note.attribute_source(:summary)).to be(Test::Note)
    end

    it "reports sources for locally defined attributes" do
      expect(Test::Note.attribute_sources).to eql(
        code: Test::Note, summary: Test::Note
      )
    end

    it "stays queryable in the next composition layer" do
      expect(Test::ReceiptV3.attribute_source(:note)).to be(Test::ReceiptV2)
      expect(
        Test::ReceiptV3.schema.key(:note).type.attribute_source(:summary)
      ).to be(Test::Note)
    end
  end

  context "following the source struct" do
    before do
      module Test
        class Note < Dry::Struct
          attribute :code, "string"
        end

        class Snapshot < Dry::Struct
          attributes_from Note
        end

        class Follower < Dry::Struct
          attributes_from Note, follow: true
        end
      end
    end

    it "adds attributes added to the source later on, only when following" do
      Test::Note.attribute :summary, "string"

      expect(Test::Follower.attribute_names).to include(:summary)
      expect(Test::Follower.new(code: "a", summary: "b").summary).to eql("b")
      expect(Test::Follower.attribute_source(:summary)).to be(Test::Note)

      expect(Test::Snapshot.attribute_names).not_to include(:summary)
    end

    it "does not replace overridden attributes" do
      module Test
        class TightFollower < Dry::Struct
          attributes_from Note, override: {code: "integer"}, follow: true
        end
      end

      Test::Note.attribute :priority, "integer"

      expect(Test::TightFollower.attribute_names).to include(:priority)
      expect(Test::TightFollower.attribute_source(:code)).to be(Test::TightFollower)
      expect { Test::TightFollower.new(code: "abc", priority: 1) }
        .to raise_error(Dry::Struct::Error)
    end
  end
end
