# frozen_string_literal: true

require 'spec_helper'

RSpec.describe JSONAPI::Serializer, 'cache projection boundaries' do
  let(:writer) { Writer.fake }
  let(:novel) { Novel.fake(writer) }
  let(:store) { Projection::PROJECTION_STORE }

  before { store.clear }

  def serialize(serializer, record, options = {})
    serializer.new(record, options).serializable_hash
  end

  describe 'sparse fieldset projections' do
    it 'keeps the long_name projection separate from the full fieldset' do
      sparse = serialize(Projection::NovelSerializer, novel, fields: { novel: [:long_name] })
      full = serialize(Projection::NovelSerializer, novel)

      expect(sparse[:data][:attributes].keys).to eq([:long_name])
      expect(full[:data][:attributes].keys).to eq(%i[long_name name])

      expect(store.read(novel, namespace: 'novel-fieldset:long_name')).to be_present
      expect(store.read(novel, namespace: 'novel')[:attributes].keys).to eq(%i[long_name name])
    end

    it 'treats reordered field inputs as the same cached projection' do
      serialize(Projection::NovelSerializer, novel, fields: { novel: %i[long_name name] })

      expect do
        serialize(Projection::NovelSerializer, novel, fields: { novel: %i[name long_name] })
      end.not_to(change { store.misses(novel, 'novel-fieldset:long_name_name') })

      expect(store.hits(novel, 'novel-fieldset:long_name_name')).to eq(1)
    end

    it 'distinguishes an explicit empty fieldset from the full fieldset' do
      empty = serialize(Projection::NovelSerializer, novel, fields: { novel: [] })

      expect(empty[:data][:attributes]).to eq({})
      expect(store.read(novel, namespace: 'novel-fieldset:')).to be_present
      expect(store.read(novel, namespace: 'novel')).to be_nil
    end
  end

  describe 'params declared as part of the projection' do
    it 'partitions the cache on the declared param value' do
      plain = serialize(Projection::WriterSerializer, writer)
      detail = serialize(Projection::WriterSerializer, writer, params: { show_detail: true })

      expect(plain[:data][:attributes]).not_to have_key(:bio)
      expect(detail[:data][:attributes]).to have_key(:bio)

      expect(store.read(writer, namespace: 'writer')).to be_present
      expect(store.read(writer, namespace: 'writer-params:show_detail:true')).to be_present
    end

    it 'does not invalidate reusable fragments for undeclared params' do
      serialize(Projection::WriterSerializer, writer)

      expect do
        serialize(
          Projection::WriterSerializer,
          writer,
          params: { unrelated_temporary_param: 'whatever' }
        )
      end.not_to(change { store.misses(writer, 'writer') })

      expect(store.hits(writer, 'writer')).to eq(1)
    end
  end

  describe 'cached relationship linkage and includes' do
    it 'only renders linkage and included data when the relationship is included' do
      without_include = serialize(Projection::NovelSerializer, novel)
      with_include = serialize(Projection::NovelSerializer, novel, include: [:writer])

      expect(without_include[:data][:relationships][:writer]).not_to have_key(:data)
      expect(without_include).not_to have_key(:included)

      expect(with_include[:data][:relationships][:writer][:data]).to eq(
        id: writer.id, type: :writer
      )
      expect(with_include[:included].first[:id]).to eq(writer.id)
      expect(with_include[:included].first[:type]).to eq(:writer)
    end

    it 'partitions the cache by active include path and reuses equal projections' do
      serialize(Projection::NovelSerializer, novel, include: [:writer])

      expect(store.read(novel, namespace: 'novel-include:writer')).to be_present

      expect do
        serialize(Projection::NovelSerializer, novel, include: [:writer])
      end.not_to(change { store.misses(novel, 'novel-include:writer') })

      expect(store.hits(novel, 'novel-include:writer')).to eq(1)
    end

    it 'recomputes the no-include projection independently of the included one' do
      serialize(Projection::NovelSerializer, novel)
      serialize(Projection::NovelSerializer, novel, include: [:writer])

      expect(store.misses(novel, 'novel')).to eq(1)
      expect(store.misses(novel, 'novel-include:writer')).to eq(1)

      expect do
        serialize(Projection::NovelSerializer, novel)
      end.not_to(change { store.misses(novel, 'novel') })
    end
  end

  describe 'uncachable relationships' do
    it 'rebuilds the relationship for every call without touching the cached fragment' do
      first = serialize(Projection::NovelSerializer, novel)
      second = serialize(Projection::NovelSerializer, novel)

      first_id = first[:data][:relationships][:fresh_blurb][:data][:id]
      second_id = second[:data][:relationships][:fresh_blurb][:data][:id]

      expect(first_id).not_to eq(second_id)

      held = store.read(novel, namespace: 'novel')
      expect(held[:relationships]).to have_key(:writer)
      expect(held[:relationships]).not_to have_key(:fresh_blurb)
    end

    it 'does not let a later call see an uncached relationship from a previous call' do
      serialize(Projection::NovelSerializer, novel)
      later = serialize(Projection::NovelSerializer, novel)

      expect(later[:data][:relationships]).to have_key(:fresh_blurb)
      expect(store.read(novel, namespace: 'novel')[:relationships].keys).to eq([:writer])
    end
  end

  describe 'parent and child projections' do
    it 'reuses the parent fragment while the child selects its own projection' do
      serialize(Projection::NovelSerializer, novel, include: [:writer])

      expect do
        serialize(
          Projection::NovelSerializer,
          novel,
          include: [:writer],
          fields: { writer: [:name] }
        )
      end.not_to(change { store.misses(novel, 'novel-include:writer') })

      child = serialize(
        Projection::NovelSerializer,
        novel,
        include: [:writer],
        fields: { writer: [:name] }
      )

      expect(child[:included].first[:attributes].keys).to eq([:name])
      expect(store.hits(novel, 'novel-include:writer')).to be >= 1
    end

    it 'isolates child include changes from the parent cached fragment' do
      serialize(Projection::NovelSerializer, novel)

      expect do
        serialize(Projection::NovelSerializer, novel, include: [:writer])
      end.not_to(change { store.misses(novel, 'novel') })

      expect(store.hits(novel, 'novel')).to eq(1)
    end
  end

  describe 'returned payload consistency' do
    it 'keeps attributes, linkage and included data mutually consistent' do
      payload = serialize(
        Projection::NovelSerializer,
        novel,
        include: [:writer],
        params: { show_detail: true }
      )

      linkage_id = payload[:data][:relationships][:writer][:data][:id]
      included = payload[:included].first

      expect(linkage_id).to eq(writer.id)
      expect(included[:id]).to eq(writer.id)
      expect(included[:type]).to eq(:writer)
      expect(included[:attributes]).to have_key(:bio)
    end
  end
end
