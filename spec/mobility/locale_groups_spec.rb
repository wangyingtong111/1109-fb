# frozen_string_literal: true
require "spec_helper"
require "mobility"

RSpec.describe Mobility::LocaleGroups do
  LG = described_class

  # Builds the approval-material contract from the brief: title and abstract
  # are required, footer is optional, preference is French then English.
  def approval_contract(footer_policy: :selected_locale)
    LG::GroupContract.new(
      :approval,
      field_options: {
        title: { required: true },
        abstract: { required: true },
        footer: { optional_policy: footer_policy }
      },
      locale_preference: %i[fr en]
    )
  end

  def build_store(override = {})
    store = LG::VersionedStore.new
    store.create(:doc, type: :approval, values: {
      title: { fr: "Projet", en: "Plan" },
      abstract: { fr: nil, en: "Ready" },
      footer: { fr: "Pied", en: "Foot" }
    }.merge(override))
    store
  end

  def service(store, id: :doc)
    LG::Service.new(source: store.for_record(id))
  end

  describe LG::FieldContract do
    it "treats blank values as incomplete by default" do
      contract = LG::FieldContract.new(:abstract, required: true)
      expect(contract.complete?("")).to eq(false)
      expect(contract.complete?(nil)).to eq(false)
      expect(contract.complete?("Ready")).to eq(true)
    end

    it "lets the field contract decide whether an empty value is complete" do
      contract = LG::FieldContract.new(:abstract, required: true,
                                       complete: ->(value) { !value.nil? })
      expect(contract.complete?("")).to eq(true)
      expect(contract.complete?(nil)).to eq(false)
    end

    it "rejects unknown optional policies" do
      expect { LG::FieldContract.new(:footer, optional_policy: :nope) }
        .to raise_error(ArgumentError)
    end
  end

  describe LG::GroupContract do
    it "derives required fields from inline field options" do
      expect(approval_contract.required_fields).to eq(%i[title abstract])
    end

    it "resolves required fields from the record type at read time" do
      contract = LG::GroupContract.new(
        :page,
        required: ->(record) { record.type == :legal ? %i[title body] : %i[title] },
        field_options: { title: {}, body: {} },
        locale_preference: %i[fr]
      )
      record = Struct.new(:type).new(:note)
      expect(contract.required_fields(record)).to eq([:title])
    end

    it "produces distinct fingerprints for different completeness contracts" do
      strict = approval_contract
      lenient = LG::GroupContract.new(
        :approval,
        field_options: {
          title: { required: true },
          abstract: { required: true, complete: ->(value) { !value.nil? } }
        },
        locale_preference: %i[fr en]
      )
      expect(lenient.fingerprint).not_to eq(strict.fingerprint)
    end
  end

  describe "whole-group selection" do
    it "skips French for a missing abstract and adopts the English group" do
      view = service(build_store).formal_view(approval_contract)

      expect(view.selected_locale).to eq(:en)
      expect(view).to be_issuable
      expect(view.values).to include(title: "Plan", abstract: "Ready")

      fr = view.selection.candidates.find { |c| c.locale == :fr }
      en = view.selection.candidates.find { |c| c.locale == :en }
      expect(fr).not_to be_complete
      expect(fr.missing).to eq([:abstract])
      expect(fr.skipped_at).to eq(:abstract)
      expect(en).to be_complete
    end

    it "reports the real adoption method on the formal view" do
      view = service(build_store).formal_view(approval_contract)
      expect(view.adoption).to include(
        view: :formal,
        selected_locale: :en,
        issuable: true,
        version: 0,
        cache_hit: false
      )
    end

    it "keeps per-locale fields available through the editor view" do
      edit = service(build_store).edit_view(approval_contract)

      expect(edit.selected_locale).to eq(:en)
      expect(edit.locale_field(:title, :fr)).to eq("Projet")
      expect(edit.locale_field(:abstract, :fr)).to be_nil
      expect(edit.field_by_locale(:title)).to eq(fr: "Projet", en: "Plan")
      expect(edit.adoption[:view]).to eq(:edit)
    end

    it "does not let a cache entry cross a real update" do
      store = build_store
      svc = service(store)

      expect(svc.formal_view(approval_contract).selected_locale).to eq(:en)
      cached = svc.formal_view(approval_contract)
      expect(cached.selection).to be_cache_hit
      expect(cached.selected_locale).to eq(:en)

      store.write(:doc, :abstract, :fr, "Pret")
      updated = svc.formal_view(approval_contract)
      expect(updated.selection).not_to be_cache_hit
      expect(updated.selected_locale).to eq(:fr)
      expect(updated.values[:abstract]).to eq("Pret")
      expect(updated.version).to eq(1)
    end

    it "keeps an earlier retained result on its original basis after a later read" do
      store = build_store
      svc = service(store)
      older_snapshot = svc.take_snapshot
      older = svc.select(older_snapshot, approval_contract)

      store.write(:doc, :abstract, :fr, "Pret")
      fresh_snapshot = svc.take_snapshot

      retained = svc.select(older_snapshot, approval_contract)
      fresh = svc.select(fresh_snapshot, approval_contract)

      expect(retained.selected_locale).to eq(:en)
      expect(retained.version).to eq(older_snapshot.version)
      expect(fresh.selected_locale).to eq(:fr)
      expect(fresh.version).to eq(fresh_snapshot.version)
    end

    it "lists missing items for an unissuable draft" do
      store = LG::VersionedStore.new
      store.create(:draft, values: {
        title: { fr: "Projet", en: "Plan" },
        abstract: { fr: nil, en: nil }
      })
      result = service(store, id: :draft).formal_view(approval_contract)

      expect(result).not_to be_issuable
      expect(result.selected_locale).to be_nil
      expect(result.selection.missing_fields).to eq([:abstract])
      expect(result.selection.missing_by_locale).to eq(
        fr: [:abstract], en: [:abstract]
      )
    end

    it "leaves whether an empty abstract counts to the field contract" do
      store = LG::VersionedStore.new
      store.create(:blank, values: {
        title: { fr: "Projet" },
        abstract: { fr: "" }
      })
      lenient = LG::GroupContract.new(
        :approval,
        field_options: {
          title: { required: true },
          abstract: { required: true, complete: ->(value) { !value.nil? } }
        },
        locale_preference: %i[fr en]
      )
      svc = service(store, id: :blank)

      expect(svc.formal_view(approval_contract)).not_to be_issuable
      expect(svc.formal_view(lenient)).to be_issuable
      expect(svc.formal_view(lenient).values[:abstract]).to eq("")
    end
  end

  describe "optional field policies" do
    it "restricts selected-locale optionals to the adopted language" do
      view = service(build_store).formal_view(approval_contract(footer_policy: :selected_locale))
      footer = view.field_sources[:footer]

      expect(footer.source_locale).to eq(:en)
      expect(footer.value).to eq("Foot")
      expect(footer.policy).to eq(:selected_locale)
    end

    it "allows independent optionals to fall back on their own" do
      store = build_store(footer: { fr: "Pied" })
      view = service(store).formal_view(approval_contract(footer_policy: :independent))
      footer = view.field_sources[:footer]

      expect(view.selected_locale).to eq(:en)
      expect(footer.source_locale).to eq(:fr)
      expect(footer.value).to eq("Pied")
      expect(footer.policy).to eq(:independent)
    end

    it "returns a nil independent optional when no locale has a value" do
      store = build_store(footer: {})
      footer = service(store).formal_view(
        approval_contract(footer_policy: :independent)
      ).field_sources[:footer]

      expect(footer.value).to be_nil
      expect(footer.source_locale).to be_nil
      expect(footer.policy).to eq(:independent)
    end
  end

  describe "multi-group issuance" do
    let(:page_contract) do
      LG::GroupContract.new(
        :page,
        required: ->(record) { record.type == :approval ? %i[title abstract] : %i[title] },
        field_options: { title: {}, abstract: {} },
        locale_preference: %i[fr en]
      )
    end

    it "judges both groups from the same read version" do
      issuance = service(build_store).issue(approval_contract, page_contract)

      expect(issuance).to be_consistent_versions
      expect(issuance.selections.map(&:selected_locale)).to eq(%i[en en])
      expect(issuance.adoption.map { |entry| entry[:version] }.uniq).to eq([0])
    end

    it "does not switch a later group when a write completes after the snapshot" do
      store = build_store
      svc = service(store)
      issuance = svc.issue(approval_contract, page_contract)

      store.write(:doc, :abstract, :fr, "Pret")
      reissued = svc.issue(approval_contract, page_contract)

      expect(issuance.version).to eq(0)
      expect(issuance.selections.map(&:selected_locale)).to eq(%i[en en])
      expect(reissued.version).to eq(1)
      expect(reissued.selections.map(&:selected_locale)).to eq(%i[fr fr])
    end

    it "keeps a later group on the shared snapshot if a write lands mid-issuance" do
      store = build_store
      svc = service(store)
      snapshot = svc.take_snapshot
      first = svc.select(snapshot, approval_contract)

      store.write(:doc, :abstract, :fr, "Pret")
      second = svc.select(snapshot, page_contract)

      expect(first.selected_locale).to eq(:en)
      expect(second.selected_locale).to eq(:en)
      expect(second.version).to eq(snapshot.version)
    end

    it "builds both views for every group, each with its adoption method" do
      issuance = service(build_store).issue(approval_contract, page_contract)
      formal = issuance.formal_views
      edit = issuance.edit_views

      expect(formal.keys).to eq(%i[approval page])
      expect(formal[:approval]).to be_a(LG::FormalView)
      expect(edit[:page]).to be_a(LG::EditView)
      expect(edit[:page].adoption[:view]).to eq(:edit)
    end
  end

  describe LG::MobilitySource do
    it "reads raw per-locale values with fallbacks disabled and snapshots them" do
      model_class = Struct.new(:title_fr, :title_en) do
        def title(locale:, fallback:)
          raise "fallback must be disabled" if fallback
          public_send("title_#{locale}")
        end
      end
      model = model_class.new("Projet", "Plan")
      source = LG::MobilitySource.new(model, fields: %i[title], locales: %i[fr en])

      snapshot = source.take_snapshot
      expect(snapshot.read(:title, :fr)).to eq("Projet")
      expect(source.read_field(:title, :en)).to eq("Plan")
    end

    it "uses a supplied version callable for the data version" do
      model = Object.new
      source = LG::MobilitySource.new(model, fields: %i[title], locales: %i[fr],
                                             version: ->(record) { 7 })
      expect(source.record_version).to eq(7)
    end
  end
end
