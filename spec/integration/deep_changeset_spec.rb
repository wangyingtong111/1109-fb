# frozen_string_literal: true

RSpec.describe Dry::Struct, "#new with nested changesets" do
  before do
    module Test
      class Content < Dry::Struct
        attribute :title, "string"
      end

      class Article < Content
        attribute :body, "string"
      end

      class Memo < Dry::Struct
        attribute :owner, Dry::Types["string"].optional
        attribute :memo, "string"
      end

      class Receipt < Dry::Struct
        attribute :details, Test::Content
        attribute :note, Test::Memo
      end
    end
  end

  let(:article) { Test::Article.new(title: "Issued", body: "final") }
  let(:receipt) { Test::Receipt.new(details: article, note: {owner: "Jen", memo: "keep"}) }

  describe "partial updates" do
    it "rebuilds only the changed nested struct" do
      updated = receipt.new(note: {owner: "Ann"})

      expect(updated.note.owner).to eql("Ann")
      expect(updated.note.memo).to eql("keep")
      expect(updated.note).not_to be(receipt.note)
    end

    it "keeps the identity of untouched nested structs" do
      updated = receipt.new(note: {owner: "Ann"})

      expect(updated.details).to be(article)
    end

    it "clears a clearable field with nil while keeping the key present" do
      updated = receipt.new(note: {owner: nil})

      expect(updated.note.owner).to be_nil
      expect(updated.note.memo).to eql("keep")
      expect(updated.note.attributes).to have_key(:owner)
    end

    it "distinguishes not provided keys from explicitly given ones" do
      memo_type = Class.new(Dry::Struct) do
        attribute? :owner, Dry::Types["string"].optional
        attribute :memo, "string"
      end

      sparse = memo_type.new(memo: "only")
      expect(sparse.attributes).not_to have_key(:owner)

      cleared = sparse.new(owner: "Jen").new(owner: nil)
      expect(cleared.attributes).to have_key(:owner)
      expect(cleared.owner).to be_nil
    end

    it "raises with the attribute path when clearing a field that is not clearable" do
      expect { receipt.new(note: {memo: nil}) }.to raise_error(
        Dry::Struct::Error, /note.*:memo/
      )

      expect(receipt.note.memo).to eql("keep")
    end

    it "validates nested values with the nested struct's own schema" do
      expect { receipt.new(note: {memo: 5}) }.to raise_error(Dry::Struct::Error, /note/)
    end

    it "keeps the subclass of the current value when patching" do
      updated = receipt.new(details: {body: "v2"})

      expect(updated.details).to be_a(Test::Article)
      expect(updated.details.title).to eql("Issued")
      expect(updated.details.body).to eql("v2")
    end

    it "still accepts whole-object replacements" do
      replacement = Test::Memo.new(owner: "Bo", memo: "new")

      expect(receipt.new(note: replacement).note).to be(replacement)
      expect(receipt.new(note: {owner: "Bo", memo: "new"}).note).to eql(replacement)
    end

    it "clears a nested struct when its type allows nil" do
      type = Class.new(Dry::Struct) do
        attribute :note, Test::Memo.optional
      end
      original = type.new(note: {owner: "Jen", memo: "keep"})

      expect(original.new(note: nil).note).to be_nil
    end

    it "applies changes atomically when several groups are patched" do
      type = Class.new(Dry::Struct) do
        attribute :note, Test::Memo
        attribute :summary, Test::Memo
      end
      original = type.new(
        note: {owner: "Jen", memo: "a"},
        summary: {owner: "Sam", memo: "b"}
      )

      expect { original.new(note: {owner: "Ann"}, summary: {memo: nil}) }
        .to raise_error(Dry::Struct::Error)

      expect(original.note.owner).to eql("Jen")
      expect(original.summary.memo).to eql("b")
    end
  end

  describe "custom field transforms" do
    it "doesn't commit transforms twice for unchanged content" do
      memo_type = Class.new(Dry::Struct) do
        attribute :owner, "string"
        attribute :memo, Dry::Types["string"].constructor { |value| "#{value}!" }
      end
      type = Class.new(Dry::Struct) do
        attribute :note, memo_type
      end
      original = type.new(note: {owner: "Jen", memo: "keep"})

      expect(original.note.memo).to eql("keep!")
      expect(original.new(note: {owner: "Ann"}).note.memo).to eql("keep!")
    end

    it "constructs the changed content exactly once" do
      count = 0
      memo_type = Class.new(Dry::Struct) do
        attribute :owner, "string"
        attribute :memo, "string"

        define_method(:initialize) do |attributes|
          count += 1
          super(attributes)
        end
      end
      type = Class.new(Dry::Struct) do
        attribute :note, memo_type
      end
      original = type.new(note: {owner: "Jen", memo: "keep"})

      expect { original.new(note: {owner: "Ann"}) }.to change { count }.by(1)
    end
  end

  describe "aliased attributes" do
    let(:memo) { Test::Memo.new(owner: "Jen", memo: "keep") }

    context "without a declaration" do
      before do
        stub_const("Test::AliasedReceipt", Class.new(Dry::Struct) do
          attribute :preview, Test::Memo
          attribute :official, Test::Memo
        end)
      end

      it "builds a separate replacement for each patched target" do
        receipt = Test::AliasedReceipt.new(preview: memo, official: memo)

        updated = receipt.new(preview: {owner: "Ann"})
        expect(updated.preview.owner).to eql("Ann")
        expect(updated.official).to be(memo)

        both = receipt.new(preview: {owner: "Ann"}, official: {owner: "Ann"})
        expect(both.preview).not_to be(both.official)
      end
    end

    context "with link_attributes" do
      before do
        stub_const("Test::AliasedReceipt", Class.new(Dry::Struct) do
          attribute :preview, Test::Memo
          attribute :official, Test::Memo

          link_attributes :preview, :official
        end)
      end

      let(:receipt) { Test::AliasedReceipt.new(preview: memo, official: memo) }

      it "updates confirmed aliases together with a single new instance" do
        updated = receipt.new(preview: {owner: "Ann"})

        expect(updated.preview.owner).to eql("Ann")
        expect(updated.official.owner).to eql("Ann")
        expect(updated.preview).to be(updated.official)
      end

      it "merges compatible patches for the same identity" do
        updated = receipt.new(preview: {owner: "Ann"}, official: {memo: "changed"})

        expect(updated.preview.owner).to eql("Ann")
        expect(updated.preview.memo).to eql("changed")
        expect(updated.preview).to be(updated.official)
      end

      it "raises a conflict error showing both paths on incompatible values" do
        expect {
          receipt.new(preview: {owner: "Ann"}, official: {owner: "Bo"})
        }.to raise_error(Dry::Struct::ConflictingAliasesError, /preview\.owner vs official\.owner/)

        expect(receipt.preview).to be(memo)
        expect(receipt.official).to be(memo)
      end

      it "detaches a single alias given an explicit replacement" do
        draft = Class.new(Test::Memo).new(owner: "Tmp", memo: "draft")

        detached = receipt.new(preview: draft)

        expect(detached.preview).to be(draft)
        expect(detached.official).to be(memo)
        expect(detached.official.class).to be(Test::Memo)
      end

      it "doesn't re-merge detached instances when reconstructing copies" do
        other = Test::Memo.new(owner: "Jen", memo: "keep")
        detached = receipt.new(preview: other)

        copy = detached.new(official: {owner: "Ann"})
        expect(copy.preview).to be(other)
        expect(copy.official.owner).to eql("Ann")

        again = detached.new(preview: {memo: "x"})
        expect(again.official).to be(memo)
      end

      it "is inherited by subclasses" do
        child = Class.new(Test::AliasedReceipt)
        updated = child.new(preview: memo, official: memo).new(preview: {owner: "Ann"})

        expect(updated.preview).to be(updated.official)
      end
    end

    describe ".link_attributes" do
      it "requires at least two known attribute names" do
        expect {
          Class.new(Dry::Struct) do
            attribute :note, Test::Memo
            link_attributes :note
          end
        }.to raise_error(ArgumentError, /at least two/)

        expect {
          Class.new(Dry::Struct) do
            attribute :note, Test::Memo
            link_attributes :note, :missing
          end
        }.to raise_error(ArgumentError, /:missing/)
      end

      it "rejects linking the same attribute twice" do
        expect {
          Class.new(Dry::Struct) do
            attribute :preview, Test::Memo
            attribute :official, Test::Memo
            attribute :copy, Test::Memo

            link_attributes :preview, :official
            link_attributes :official, :copy
          end
        }.to raise_error(ArgumentError, /:official/)
      end
    end
  end
end
