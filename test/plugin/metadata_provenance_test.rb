require "test_helper"
require "shrine/plugins/add_metadata"
require "shrine/plugins/refresh_metadata"

describe Shrine::Plugins::AddMetadata do
  before do
    @uploader = uploader { plugin :add_metadata }
    @shrine   = @uploader.class
  end

  def uploaded_file(content = "approved")
    @uploader.upload(fakeio(content))
  end

  def reload(file)
    @shrine.uploaded_file(JSON.parse(file.to_json))
  end

  describe "source-pinned refresh" do
    it "keeps the confirmed value and retains the unadopted extractor candidate" do
      file = uploaded_file
      file.confirm_metadata("description", "manual", confirmation_id: "conf-1", confirmation_version: 1)

      receipt = file.apply_metadata_refresh(
        { "description" => "auto", "pages" => 2 },
        contract: {
          "description" => { "owner" => "manual" },
          "pages" => { "owner" => "extractor" }
        },
        round_id: "round-1"
      )

      assert_equal "manual", file["description"]
      assert_equal 2, file["pages"]
      assert_equal "applied", receipt["status"]

      unadopted = receipt["unadopted"].find { |item| item["field"] == "description" }
      assert_equal "auto", unadopted["candidate"]["value"]
      assert_equal "manual_confirmation", unadopted["reason"]

      candidate = file.metadata_provenance.fields["description"]["candidates"].find do |item|
        item["value"] == "auto"
      end
      assert_equal "not_adopted", candidate["status"]

      reloaded = reload(file)
      assert_equal "manual", reloaded["description"]
      reloaded_candidate = reloaded.metadata_provenance.fields["description"]["candidates"].find do |item|
        item["value"] == "auto"
      end
      assert_equal "not_adopted", reloaded_candidate["status"]
      assert_equal receipt["id"], reloaded.metadata_refresh_receipt["id"]
    end

    it "adopts the extractor candidate after the confirmation is revoked" do
      file = uploaded_file
      file.confirm_metadata("description", "manual", confirmation_version: 1)
      file.apply_metadata_refresh(
        { "description" => "auto" },
        contract: { "description" => { "owner" => "manual" } }
      )

      file.revoke_metadata_confirmation("description", confirmation_version: 2)
      assert_nil file["description"]
      receipt = file.apply_metadata_refresh(
        { "description" => "auto" },
        contract: { "description" => { "owner" => "extractor" } },
        round_id: "round-2"
      )

      assert_equal "auto", file["description"]
      assert_equal "adopted", receipt["selected"]["description"]["decision"]
      assert_equal ["description"], receipt["changed_fields"]
    end
  end

  describe "blank and clear readings" do
    it "distinguishes an empty string from an explicit cleared field" do
      file = uploaded_file
      file.blank_metadata("subtitle", "", confirmation_id: "blank-1")
      file.clear_metadata("notes", reason: "operator_removed")

      assert_equal "", file["subtitle"]
      assert file.metadata_blank?("subtitle")
      assert_equal true, file.metadata_reading("subtitle")["blank"]

      assert_nil file["notes"]
      refute file.metadata.key?("notes")
      assert file.metadata_cleared?("notes")
      assert_equal true, file.metadata_reading("notes")["cleared"]
      assert_equal false, file.metadata_reading("notes")["present"]
    end

    it "does not let an extraction candidate resurrect an explicit clear" do
      file = uploaded_file
      file.clear_metadata("notes")

      receipt = file.apply_metadata_refresh(
        { "notes" => "extracted notes" },
        contract: { "notes" => { "owner" => "extractor" } }
      )

      assert file.metadata_cleared?("notes")
      assert_nil file["notes"]
      assert_equal "explicit_clear", receipt["unadopted"].first["reason"]
    end
  end

  describe "attachment replacement" do
    it "can carry selected confirmed business metadata with its confirmation source" do
      old_file = uploaded_file("original")
      old_file.confirm_metadata(
        "business_description", "cross-file description",
        confirmation_id: "conf-cross-1", confirmation_version: 1
      )

      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("replacement"))
      new_file = attacher.file
      new_file.carry_metadata_from(old_file, fields: ["business_description"])

      assert_equal "cross-file description", new_file["business_description"]
      state = new_file.metadata_provenance.fields["business_description"]
      assert_equal "conf-cross-1", state["current"]["confirmation_id"]
      assert_equal old_file.id, state["carried_from"]["file_id"]

      reloaded = reload(new_file)
      assert_equal "cross-file description", reloaded["business_description"]
      assert_equal "conf-cross-1",
                   reloaded.metadata_provenance.fields["business_description"]["current"]["confirmation_id"]
      assert_equal old_file.id,
                   reloaded.metadata_provenance.fields["business_description"]["carried_from"]["file_id"]
    end

    it "does not carry provenance by default" do
      old_file = uploaded_file("original")
      old_file.confirm_metadata("description", "manual")

      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("replacement"))

      assert_nil attacher.file["description"]
      assert attacher.file.metadata_provenance.empty?
    end

    it "carries the previous attachment through the Attacher helper" do
      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("old"))
      attacher.file.confirm_metadata("description", "attacher carry", confirmation_id: "conf-attacher")

      attacher.attach(fakeio("new"))
      attacher.carry_previous_confirmed_metadata!

      assert_equal "attacher carry", attacher.file["description"]
      assert_equal "conf-attacher",
                   attacher.file.metadata_provenance.fields["description"]["current"]["confirmation_id"]
    end
  end

  describe "versioned refresh contract" do
    it "rejects stale confirmation and policy results independently" do
      file = uploaded_file("same-original")
      file.confirm_metadata("title", "Manual Title", confirmation_id: "title-1", confirmation_version: 1)
      file.revoke_metadata_confirmation("title", confirmation_version: 2, reason: "audit_withdraw")

      receipt = file.apply_metadata_refresh(
        {
          "title" => Shrine::MetadataProvenance::Candidate.new(
            "Old Auto Title", policy_version: 1, confirmation_version: 1, id: "candidate-title-old"
          ),
          "pages" => Shrine::MetadataProvenance::Candidate.new(2, policy_version: 1, id: "candidate-pages-old"),
          "summary" => "current summary"
        },
        contract: {
          "title" => { "owner" => "manual", "policy_version" => 2 },
          "pages" => { "owner" => "extractor", "policy_version" => 2 },
          "summary" => { "owner" => "extractor", "policy_version" => 2 }
        },
        round_id: "stale-round",
        policy_version: 2,
        expected_versions: { "title" => 1 }
      )

      assert_equal "partial_conflict", receipt["status"]
      assert_nil file["title"]
      assert_nil file["pages"]
      assert_equal "current summary", file["summary"]
      assert_equal ["summary"], receipt["changed_fields"]

      title_conflict = receipt["conflicts"].find { |item| item["field"] == "title" }
      pages_conflict = receipt["conflicts"].find { |item| item["field"] == "pages" }
      assert_equal "stale_confirmation_version", title_conflict["reason"]
      assert_equal "stale_policy_version", pages_conflict["reason"]

      reloaded = reload(file)
      read_receipt = reloaded.metadata_refresh_receipt
      assert_equal receipt["id"], read_receipt["id"]
      summary_selection = read_receipt["selected"]["summary"]["id"]
      assert_equal summary_selection,
                   reloaded.metadata_provenance.fields["summary"]["current"]["selection_id"]

      old_title = reloaded.metadata_provenance.fields["title"]["candidates"].find do |candidate|
        candidate["id"] == "candidate-title-old"
      end
      old_pages = reloaded.metadata_provenance.fields["pages"]["candidates"].find do |candidate|
        candidate["id"] == "candidate-pages-old"
      end
      assert_equal "conflict", old_title["status"]
      assert_equal "stale_confirmation_version", old_title["reason"]
      assert_equal "conflict", old_pages["status"]
      assert_equal "stale_policy_version", old_pages["reason"]
    end
  end

  describe "legacy entry points" do
    it "accepts a metadata hash without braces" do
      file = uploaded_file
      receipt = file.apply_metadata_refresh("label" => "auto")

      assert_equal "auto", file["label"]
      assert_equal ["label"], receipt["changed_fields"]
    end

    it "uses a plugin-level refresh contract for every uploaded file" do
      configured_uploader = uploader do
        plugin :add_metadata, metadata_contract: { "label" => { "owner" => "manual" } }
      end
      file = configured_uploader.upload(fakeio)
      file.confirm_metadata("label", "manual")

      receipt = file.apply_metadata_refresh("label" => "auto")

      assert_equal "manual", file["label"]
      assert_equal "manual_confirmation", receipt["unadopted"].first["reason"]
    end

    it "keeps ordinary add_metadata merge semantics" do
      file = uploaded_file
      file.add_metadata("label" => "initial", "reviewer" => "team")
      file.add_metadata("label" => "auto", "pages" => 2)

      assert_equal "auto", file["label"]
      assert_equal 2, file["pages"]
      assert_equal "team", file["reviewer"]
    end

    it "uses the provenance-aware refresh path only when requested" do
      uploader = uploader do
        plugin :add_metadata
        plugin :refresh_metadata
        add_metadata :description do |_io|
          "auto-description"
        end
      end
      shrine = uploader.class
      attacher = shrine::Attacher.new
      attacher.attach(fakeio("approval"))
      attacher.file.confirm_metadata("description", "manual-description", confirmation_id: "conf-refresh")

      attacher.refresh_metadata!(
        provenance: true,
        contract: { "description" => { "owner" => "manual" } },
        round_id: "refresh-round"
      )
      receipt = attacher.file.metadata_refresh_receipt

      assert_equal "manual-description", attacher.file["description"]
      unadopted = receipt["unadopted"].find { |item| item["field"] == "description" }
      assert_equal "auto-description", unadopted["candidate"]["value"]
      assert_equal "manual_confirmation", unadopted["reason"]
    end
  end
end
