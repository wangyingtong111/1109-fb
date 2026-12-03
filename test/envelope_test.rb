require 'minitest/autorun'
require 'representable/hash'

class EnvelopeTest < Minitest::Test
  Material = Struct.new(:name, :record)

  class MaterialRepresenter < Representable::Decorator
    include Representable::Hash
    property :name
    property :record
  end

  class DualProtocolRepresenter < Representable::Decorator
    include Representable::Hash
    envelope :record
    property :name
    property :record
  end

  class VersionedRepresenter < Representable::Decorator
    include Representable::Hash
    envelope :record, version: 2
    property :name
    property :record
  end

  class StrictMaterial
    attr_accessor :name

    attr_reader :record

    def record=(value)
      raise ArgumentError, 'material number must start with R' unless value.is_a?(String) && value.start_with?('R')
      @record = value
    end
  end

  class StrictMaterialRepresenter < Representable::Decorator
    include Representable::Hash
    envelope :record
    property :name
    property :record
  end

  V2_DOCUMENT = {
    'version' => 2,
    'record' => {'name' => 'Case', 'record' => 'R7'}
  }.freeze

  LEGACY_DOCUMENT = {'name' => 'Case', 'record' => 'R7'}.freeze

  def test_legacy_document_keeps_old_contract
    material = Material.new
    representer = MaterialRepresenter.new(material)

    assert_equal material, representer.from_hash(LEGACY_DOCUMENT)
    assert_equal Material.new('Case', 'R7'), material
    assert_nil representer.envelope_context
    assert_equal LEGACY_DOCUMENT, representer.to_hash
  end

  def test_versioned_document_round_trips_outer_and_inner_keys
    material = Material.new
    representer = MaterialRepresenter.new(material)

    representer.from_hash(V2_DOCUMENT)

    assert_equal Material.new('Case', 'R7'), material
    assert_equal :versioned, representer.envelope_context.protocol
    assert_equal 'record', representer.envelope_context.key
    assert_equal 2, representer.envelope_context.version
    assert_equal(
      {'version' => 'Integer', 'record' => {'name' => 'String', 'record' => 'String'}},
      representer.envelope_context.shape
    )
    assert_equal V2_DOCUMENT, representer.to_hash
  end

  def test_old_protocol_export_keeps_version_metadata_without_model_field
    representer = MaterialRepresenter.new(Material.new)
    representer.from_hash(V2_DOCUMENT)

    assert_equal LEGACY_DOCUMENT, representer.to_hash(wrap: false)
    assert_equal LEGACY_DOCUMENT, representer.to_hash(protocol: :legacy)
    assert_equal 2, representer.envelope_context.version
    assert_equal V2_DOCUMENT, representer.to_hash
  end

  def test_declared_dual_protocol_does_not_guess_legacy_as_versioned
    legacy = DualProtocolRepresenter.new(Material.new)
    legacy.from_hash(LEGACY_DOCUMENT)

    assert_equal :legacy, legacy.envelope_context.protocol
    assert_equal LEGACY_DOCUMENT, legacy.to_hash

    versioned = DualProtocolRepresenter.new(Material.new)
    versioned.from_hash(V2_DOCUMENT)

    assert_equal :versioned, versioned.envelope_context.protocol
    assert_equal V2_DOCUMENT, versioned.to_hash
  end

  def test_declared_version_uses_configured_protocol
    representer = VersionedRepresenter.new(Material.new)
    representer.from_hash(V2_DOCUMENT)

    assert_equal V2_DOCUMENT, representer.to_hash
    assert_equal 2, representer.envelope_context.version
    assert_equal 'Case', representer.represented.name
    assert_equal 'R7', representer.represented.record
  end

  def test_missing_version_reports_its_location
    representer = DualProtocolRepresenter.new(Material.new)
    error = assert_raises(Representable::EnvelopeError) do
      representer.from_hash('record' => {'name' => 'Case', 'record' => 'R7'})
    end

    assert_equal :missing_version, error.reason
    assert_equal '$.version', error.path
    assert_includes error.message, 'version'

    next_legacy = DualProtocolRepresenter.new(Material.new)
    next_legacy.from_hash(LEGACY_DOCUMENT)
    assert_equal LEGACY_DOCUMENT, next_legacy.to_hash
  end

  def test_explicit_call_envelope_options
    representer = MaterialRepresenter.new(Material.new('Case', 'R7'))

    assert_equal V2_DOCUMENT, representer.to_hash(envelope: {key: 'record', version: 2})

    parsed = MaterialRepresenter.new(Material.new)
    parsed.from_hash(V2_DOCUMENT, envelope: {key: 'record'})
    assert_equal Material.new('Case', 'R7'), parsed.represented
    assert_equal V2_DOCUMENT, parsed.to_hash
  end

  def test_batch_preview_isolates_each_contract_and_failure
    batch = {
      'version' => 2,
      'revisions' => [
        V2_DOCUMENT,
        LEGACY_DOCUMENT,
        {'record' => {'name' => 'Broken', 'record' => 'R9'}},
        {'version' => 2, 'record' => {'name' => 'Strict', 'record' => 123}}
      ]
    }

    results = Representable::Hash::EnvelopeBatch.preview(batch) do |fragment, index|
      model = index == 3 ? StrictMaterial.new : Material.new
      contract = index == 3 ? StrictMaterialRepresenter : DualProtocolRepresenter
      representer = contract.new(model)
      representer.from_hash(fragment)
      representer
    end

    assert_equal 4, results.size

    first = results[0]
    assert first.ok
    assert_equal V2_DOCUMENT, first.hash
    assert_equal 2, first.envelope[:version]
    assert_equal 'R7', first.representer.represented.record

    second = results[1]
    assert second.ok
    assert_equal LEGACY_DOCUMENT, second.hash
    assert_equal :legacy, second.envelope[:protocol]

    missing_version = results[2]
    refute missing_version.ok
    assert_equal :missing_version, missing_version.reason
    assert_equal '$.version', missing_version.error.path

    inner_error = results[3]
    refute inner_error.ok
    assert_equal :inner_field_error, inner_error.reason
    assert_includes inner_error.error.message, 'material number'

    assert results[0].ok && results[1].ok
  end
end
