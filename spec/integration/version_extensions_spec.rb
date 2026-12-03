# frozen_string_literal: true

require "json"
require "dry/struct"

RSpec.describe "versioned extension fields across the contract chain" do
  let(:relay) { Dry::Struct::Relay }

  let(:part) do
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v1"
      attribute :units, Dry::Types["coercible.integer"]
    end
  end

  let(:envelope) do
    part_class = part
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v1"
      attribute :body, part_class
    end
  end

  let(:legacy_part) do
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v0"
      attribute :units, Dry::Types["coercible.integer"]
    end
  end

  let(:legacy_envelope) do
    part_class = legacy_part
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v0"
      attribute :body, part_class
    end
  end

  let(:extra_note) do
    Class.new(Dry::Struct) do
      attribute :note, Dry::Types["strict.string"]
    end
  end

  let(:target_part_v2) do
    extra_class = extra_note
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v2"
      attribute :units, Dry::Types["coercible.integer"]
      attribute :extra, extra_class
    end
  end

  let(:target_envelope_v2) do
    target_part = target_part_v2
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "v2"
      attribute :body, target_part
    end
  end

  let(:other_part) do
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "other-v1"
      attribute :units, Dry::Types["coercible.integer"]
    end
  end

  let(:other_envelope) do
    other = other_part
    Class.new(Dry::Struct) do
      contract_name "spec-archive"
      contract_version "other-v1"
      attribute :body, other
    end
  end

  before do
    relay.registry.clear
    relay.register(legacy_envelope)
    relay.register(envelope)
    relay.register(target_envelope_v2)
    relay.register(other_envelope)
  end

  def headline_payload
    source = {body: {units: "7"}}
    source[:body][:extra] = {note: "seen"}
    source
  end

  describe "stock constructor and hash view" do
    it "coerces declared fields and keeps unknown nested segments in to_h" do
      record = envelope.new(headline_payload)

      expect(record.body.units).to eql(7)
      expect(record.body.units).to be_a(Integer)
      expect(record.to_h).to eql(body: {units: 7, extra: {note: "seen"}})
    end

    it "keeps the classic filtered hash when no extension is present" do
      expect(envelope.new(body: {units: "7"}).to_h).to eql(body: {units: 7})
      expect(envelope.new(body: {units: "7"}).to_business_h).to eql(body: {units: 7})
    end

    it "does not promote unknown keys into business attributes or accessors" do
      record = envelope.new(headline_payload)

      expect(record.body.attributes).to eql(units: 7)
      expect(record.body).not_to respond_to(:extra)
      expect { record.body[:extra] }.to raise_error(Dry::Struct::MissingAttributeError)
    end

    it "deep-copies extension data so callers and hash views do not share containers" do
      payload = headline_payload
      record = envelope.new(payload)

      expect(record.body.extension_fragment[:extra]).not_to equal(payload[:body][:extra])

      payload[:body][:extra][:note] = "caller-changed"
      expect(record.to_h[:body][:extra][:note]).to eql("seen")

      view = record.to_h
      view[:body][:extra][:note] = "view-changed"
      expect(record.to_h[:body][:extra][:note]).to eql("seen")
    end

    it "keeps strict schemas rejecting unknown keys" do
      strict = Class.new(Dry::Struct) do
        schema schema.strict
        attribute :units, Dry::Types["coercible.integer"]
      end

      expect { strict.new(units: "7", extra: {note: "seen"}) }
        .to raise_error(Dry::Struct::Error)
    end
  end

  describe Dry::Struct::Relay::Delivery do
    let(:delivery) { relay.receive(envelope, headline_payload) }

    it "carries business values and version extensions with a receipt" do
      expect(delivery.record.body.units).to eql(7)
      expect(delivery.fetch(:body, :extra, :note)).to eql("seen")
      expect(delivery.extensions).to eql(body: {extra: {note: "seen"}})
      expect(delivery.receipt.source_version).to eql("v1")
      expect(delivery.receipt.paths).to include([:body, :extra, :note])
    end

    it "indexes shared field names by their real parent path" do
      shared = Class.new(Dry::Struct) do
        attribute :a, Dry::Struct do
          attribute :id, Dry::Types["integer"]
        end
        attribute :b, Dry::Struct do
          attribute :id, Dry::Types["integer"]
        end
      end

      shared_delivery = relay.receive(
        shared,
        {
          a: {id: 1, extra: {note: "a"}},
          b: {id: 2, extra: {note: "b"}}
        }
      )

      expect(shared_delivery.fetch(:a, :extra, :note)).to eql("a")
      expect(shared_delivery.fetch(:b, :extra, :note)).to eql("b")
      expect(shared_delivery.staged_fields.keys).to include(
        [:a, :extra, :note], [:b, :extra, :note]
      )
    end

    describe "#to_target" do
      it "validates extension segments once the target declares them" do
        handoff = delivery.to_target(target_envelope_v2)

        expect(handoff).to be_ok
        expect(handoff.record.body.extra.note).to eql("seen")
        expect(handoff.business).to eql(body: {units: 7, extra: {note: "seen"}})
      end

      it "raises declaration validation errors for migrated values" do
        bad = relay.receive(envelope, {body: {units: "7", extra: {note: 123}}})

        expect { bad.to_target(target_envelope_v2) }.to raise_error(Dry::Struct::Error)
      end

      it "reports origin and target-local values as separate sources" do
        handoff = delivery.to_target(
          target_envelope_v2,
          settings: {body: {extra: {note: "local"}}}
        )

        entries = handoff.provenance["body.extra.note"]
        kinds = entries.map { |entry| entry[:kind] }

        expect(kinds).to include("origin_extension", "target_settings")
        expect(entries.find { |entry| entry[:kind] == "origin_extension" }[:value]).to eql("seen")
        expect(entries.find { |entry| entry[:kind] == "target_settings" }[:value]).to eql("local")
        expect(handoff.record.body.extra.note).to eql("seen")
      end

      it "keeps dual provenance when the migrated value matches an explicit one" do
        handoff = delivery.to_target(
          target_envelope_v2,
          explicit: {body: {extra: {note: "seen"}}}
        )

        expect(handoff).to be_ok
        entries = handoff.provenance["body.extra.note"]
        expect(entries.map { |entry| entry[:kind] }).to eql(%w[origin_extension relay_explicit])
        expect(entries.all? { |entry| entry[:adopted] == true }).to be(true)
      end

      it "returns a concrete conflict instead of last-wins when values differ" do
        handoff = delivery.to_target(
          target_envelope_v2,
          explicit: {body: {extra: {note: "different"}}}
        )

        expect(handoff).to be_conflict
        conflict = handoff.conflicts.first
        expect(conflict.path).to eql([:body, :extra, :note])
        expect(conflict.origin_value).to eql("seen")
        expect(conflict.explicit_value).to eql("different")
        expect(handoff.record).to be_nil
        expect { handoff.raise_if_conflict! }.to raise_error(relay::ConflictError)
        expect(delivery.fetch(:body, :extra, :note)).to eql("seen")
      end

      it "does not treat a field as confirmed for a target that still lacks it" do
        handoff = delivery.to_target(other_envelope)

        expect(handoff).to be_ok
        expect(handoff.record.body).not_to respond_to(:extra)
        expect(handoff.business).to eql(body: {units: 7})
        expect(handoff.values).to eql(body: {units: 7, extra: {note: "seen"}})
        expect(handoff.provenance["body.extra.note"].first[:kind]).to eql("origin_extension")
      end
    end

    describe "receipt version query" do
      it "reports which contract versions had not declared the path" do
        expect(delivery.receipt.missing_versions_for([:body, :extra, :note]))
          .to contain_exactly("v0", "v1", "other-v1")
        expect(delivery.receipt.declaring_versions_for([:body, :extra, :note])).to eql(["v2"])
      end
    end

    describe "#patch" do
      it "re-validates only the affected declared fragment" do
        patched = delivery.patch([:body, :units], "9")

        expect(patched.record.body.units).to eql(9)
        expect(patched.fetch(:body, :extra, :note)).to eql("seen")
        expect(delivery.record.body.units).to eql(7)
        expect { delivery.patch([:body, :units], "bad") }.to raise_error(Dry::Struct::Error)
      end

      it "updates a staged extension segment while keeping determined fields" do
        patched = delivery.patch([:body, :extra, :note], "corrected")

        expect(patched.fetch(:body, :extra, :note)).to eql("corrected")
        expect(patched.record.body.units).to eql(7)
        expect(delivery.fetch(:body, :extra, :note)).to eql("seen")
      end
    end

    describe "archive and replay" do
      it "round-trips through JSON without re-selecting defaults" do
        calls = 0
        defaulted_part = Class.new(Dry::Struct) do
          attribute :units, Dry::Types["coercible.integer"]
          attribute :status, Dry::Types["string"].default { calls += 1; "approved" }
        end
        defaulted_envelope = Class.new(Dry::Struct) { attribute :body, defaulted_part }

        source_delivery = relay.receive(
          defaulted_envelope,
          {body: {units: "7", extra: {note: "seen"}}}
        )
        calls_after_receive = calls

        archive = JSON.parse(JSON.generate(source_delivery.archive), symbolize_names: true)
        replayed = relay::Delivery.replay(archive, contract: defaulted_envelope)

        expect(calls).to eql(calls_after_receive)
        expect(replayed.to_h).to eql(source_delivery.to_h)
        expect(replayed.fetch(:body, :extra, :note)).to eql("seen")
      end
    end
  end
end
