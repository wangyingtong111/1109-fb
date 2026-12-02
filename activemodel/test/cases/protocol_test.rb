# frozen_string_literal: true

require "cases/helper"

class ClauseV1
  include ActiveModel::Model
  include ActiveModel::Attributes

  attribute :body, :string
  attribute :related, default: []

  extend ActiveModel::Protocol
end

class ClauseV2
  include ActiveModel::Model
  include ActiveModel::Attributes

  attribute :body, :string
  attribute :related, default: []

  extend ActiveModel::Protocol
end

class ClauseBase
  include ActiveModel::Model
  include ActiveModel::Attributes

  extend ActiveModel::Protocol
end

# Inherits its base but declares no independent public name.
class SpecialClause < ClauseBase
end

class ClauseAlpha
  include ActiveModel::Model
  extend ActiveModel::Protocol
end

class ClauseBeta
  include ActiveModel::Model
  extend ActiveModel::Protocol
end

class ProtocolIssueTest < ActiveModel::TestCase
  teardown { ActiveModel::Protocol.reset! }

  test "declaring an outbound alias does not change the global model name" do
    ClauseV1.protocol_name(:archive, "clause")

    assert_equal "ClauseV1", ClauseV1.model_name.name
    assert_equal "clause_v1", ClauseV1.model_name.param_key
    assert_equal "clause", ClauseV1.protocol_external_name(:archive)
  end

  test "same model can carry different names in different protocols" do
    ClauseV1.protocol_name(:v1, "clause")
    ClauseV2.protocol_name(:v2, "entry")

    assert_equal "clause", ActiveModel::Protocol.external_name_for(:v1, ClauseV1)
    assert_equal "entry", ActiveModel::Protocol.external_name_for(:v2, ClauseV2)

    assert_equal "ClauseV1", ClauseV1.model_name.name
    assert_equal "ClauseV2", ClauseV2.model_name.name
  end

  test "re-declaring the same mapping is idempotent" do
    assert_equal "clause", ClauseV1.protocol_name(:archive, "clause")
    assert_nothing_raised { ClauseV1.protocol_name(:archive, "clause") }
  end

  test "two distinct models cannot share an alias in one contract" do
    ClauseAlpha.protocol_name(:archive, "shared")

    error = assert_raises(ActiveModel::ProtocolError) do
      ClauseBeta.protocol_name(:archive, "shared")
    end

    assert_match(/shared/, error.message)
    assert_match(/ClauseAlpha/, error.message)
    assert_match(/ClauseBeta/, error.message)
  end

  test "the same alias is allowed across different protocols" do
    ClauseAlpha.protocol_name(:a, "shared")
    assert_nothing_raised { ClauseBeta.protocol_name(:b, "shared") }
  end

  test "an inherited type without its own name follows the base type" do
    ClauseBase.protocol_name(:archive, "base_clause")

    assert_equal "base_clause", ActiveModel::Protocol.external_name_for(:archive, SpecialClause)
    assert_equal ClauseBase, ActiveModel::Protocol.class_for(:archive, "base_clause")
    assert_equal "special_clause", SpecialClause.model_name.param_key
  end

  test "two real subtypes claiming one name expose both conflict sources" do
    ClauseAlpha.protocol_name(:archive, "same")

    error = assert_raises(ActiveModel::ProtocolError) do
      ClauseBeta.protocol_name(:archive, "same")
    end

    assert_includes error.message, ClauseAlpha.name
    assert_includes error.message, ClauseBeta.name
  end

  test "a matching human title is not treated as an issued protocol name" do
    ClauseV1.protocol_name(:archive, "clause")

    assert ActiveModel::Protocol.issued?(:archive, "clause")
    assert_not ActiveModel::Protocol.issued?(:archive, ClauseV1.model_name.human)
    assert_not ActiveModel::Protocol.issued?(:archive, "Clause v1")
  end

  test "issued names are listed per protocol" do
    ClauseV1.protocol_name(:archive, "clause")
    ClauseV2.protocol_name(:archive, "entry")

    assert_equal %w(clause entry).sort, ActiveModel::Protocol.names_for(:archive).sort
  end
end

class ProtocolPackerTest < ActiveModel::TestCase
  setup do
    ActiveModel::Protocol.reset!
    ClauseV1.protocol_name(:archive, "clause")
    ClauseV2.protocol_name(:archive, "entry")
    @packer = ActiveModel::Protocol::Packer.new(:archive)
  end

  teardown { ActiveModel::Protocol.reset! }

  test "V1 packs as clause and V2 packs as entry in one request" do
    v1 = ClauseV1.new(body: "first")
    v2 = ClauseV2.new(body: "second")

    packed_v1 = @packer.pack(v1, section: :archive)
    packed_v2 = @packer.pack(v2, section: :archive)

    assert_equal "clause", packed_v1[:type]
    assert_equal "entry", packed_v2[:type]
    assert_equal :archive, packed_v1[:protocol]
    assert_equal :archive, packed_v2[:protocol]
  end

  test "archive alias never changes param_key or model class name" do
    packed = @packer.pack(ClauseV1.new(body: "x"), section: :archive)

    assert_equal "clause_v1", packed[:param_key]
    assert_equal "ClauseV1", ClauseV1.model_name.name
  end

  test "internal review keeps the common name and internal param key" do
    record = ClauseV1.new(body: "internal", related: [])
    packed = @packer.pack(record, section: :internal, associations: [:related])

    assert_equal "ClauseV1", packed[:type]
    assert_nil packed[:protocol]
    assert_equal "clause_v1", packed[:param_key]
    assert_equal({ "body" => "internal", "related" => [] }, packed[:attributes])
  end

  test "internal and archive sections can reference the same clause in one export" do
    record = ClauseV1.new(body: "shared")

    internal = @packer.pack(record, section: :internal)
    archive = @packer.pack(record, section: :archive)

    assert_equal "ClauseV1", internal[:type]
    assert_equal "clause", archive[:type]
    assert_equal "clause_v1", internal[:param_key]
    assert_equal "clause_v1", archive[:param_key]
    assert_equal "ClauseV1", ClauseV1.model_name.name
  end

  test "reading an archive alias locates the original business type" do
    packed = @packer.pack(ClauseV1.new(body: "x"), section: :archive)
    read = @packer.read(packed)

    assert_equal ClauseV1, read[:model]
    assert_equal "clause", read[:type]
    assert_equal "clause_v1", read[:param_key]
    assert_equal :archive, read[:section]
  end

  test "both issued names read back to their own model" do
    v1 = @packer.read(@packer.pack(ClauseV1.new, section: :archive))
    v2 = @packer.read(@packer.pack(ClauseV2.new, section: :archive))

    assert_equal ClauseV1, v1[:model]
    assert_equal ClauseV2, v2[:model]
  end

  test "the alias is not recognized in the internal section" do
    payload = { section: :internal, type: "clause", attributes: {} }

    assert_raises(ActiveModel::ProtocolError) { @packer.read(payload) }
  end

  test "an internal payload resolves through the real class name only" do
    payload = { section: :internal, type: "ClauseV1", attributes: { "body" => "x" } }
    read = @packer.read(payload)

    assert_equal ClauseV1, read[:model]
    assert_nil read[:protocol]
  end

  test "an unknown archive name cannot resolve to a model" do
    payload = { section: :archive, type: "not_issued", attributes: {} }

    assert_raises(ActiveModel::ProtocolError) { @packer.read(payload) }
  end

  test "an alias in one protocol does not affect another" do
    other = ActiveModel::Protocol::Packer.new(:other_contract)
    packed = @packer.pack(ClauseV1.new, section: :archive)

    assert_raises(ActiveModel::ProtocolError) { other.read(packed) }
  end

  test "forwarding from an old protocol and back keeps forms unaffected" do
    old = ActiveModel::Protocol::Packer.new(:v1)
    new = ActiveModel::Protocol::Packer.new(:v2)

    ClauseV1.protocol_name(:v1, "clause")
    forwarded =
      assert_raises(ActiveModel::ProtocolError) do
        new.read(section: :archive, type: "clause", attributes: {})
      end

    # Not issued under v2 yet: the new protocol must not accept v1's alias.
    assert_kind_of ActiveModel::ProtocolError, forwarded
    ClauseV1.protocol_name(:v2, "clause")
    read = new.read(section: :archive, type: "clause", attributes: {})

    assert_equal ClauseV1, read[:model]
    assert_equal "clause_v1", old.pack(ClauseV1.new, section: :internal)[:param_key]
    assert_equal "clause_v1", ClauseV1.model_name.param_key
  end

  test "validation errors keep the original field and model identity" do
    record = ClauseV1.new
    record.valid?
    record.errors.add(:body, :blank, message: "can't be blank")

    packed = @packer.pack(record, section: :archive)

    assert_equal "clause", packed[:type]
    error = packed[:errors].first
    assert_equal "ClauseV1", error[:model]
    assert_equal "clause_v1", error[:param_key]
    assert_equal :body, error[:attribute]
  end

  test "a self-referential archive list packs without mutating the model" do
    record = ClauseV1.new(body: "root")
    record.related << record

    packed = @packer.pack(record, section: :archive, associations: [:related])

    assert_equal "clause", packed[:type]
    nested = packed[:attributes]["related"].first
    assert_equal "clause", nested[:type]
    assert_equal "clause", nested[:attributes]["related"].first[:ref]
    assert_equal "ClauseV1", ClauseV1.model_name.name
  end

  test "associated clauses in the internal section keep common names" do
    child = ClauseV2.new(body: "child")
    parent = ClauseV1.new(body: "parent", related: [child])

    packed = @packer.pack(parent, section: :internal, associations: [:related])

    assert_equal "ClauseV1", packed[:type]
    assert_equal "ClauseV2", packed[:attributes]["related"].first[:type]
  end

  test "an unknown section is rejected" do
    assert_raises(ArgumentError) do
      @packer.pack(ClauseV1.new, section: :mystery)
    end
  end
end
