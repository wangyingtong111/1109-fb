# frozen_string_literal: true

class Writer
  attr_accessor :id, :name, :bio

  def self.fake
    f = new
    f.id = SecureRandom.uuid
    f.name = FFaker::Name.name
    f.bio = FFaker::Lorem.paragraph
    f
  end
end

class Blurb
  attr_accessor :id, :body

  def self.fake
    f = new
    f.id = SecureRandom.uuid
    f.body = FFaker::Lorem.sentence
    f
  end
end

class Novel
  attr_accessor :id, :long_name, :name, :writer, :writer_id

  def self.fake(writer = Writer.fake)
    f = new
    f.id = SecureRandom.uuid
    f.long_name = FFaker::Movie.title
    f.name = FFaker::Book.title
    f.writer = writer
    f.writer_id = writer.id
    f
  end

  # An uncachable relationship: rebuilt on every single serialization call.
  def fresh_blurb
    Blurb.fake
  end
end

module Projection
  PROJECTION_STORE = CountingCacheStore.new

  class WriterSerializer
    include JSONAPI::Serializer

    set_type :writer
    attributes :name

    # Only part of the projection when `show_detail` is requested.
    attribute :bio, if: ->(_writer, params) { params[:show_detail] }

    cache_options(
      store: PROJECTION_STORE,
      namespace: 'writer',
      params: [:show_detail]
    )
  end

  class BlurbSerializer
    include JSONAPI::Serializer

    set_type :blurb
    attributes :body
  end

  class NovelSerializer
    include JSONAPI::Serializer

    set_type :novel
    attributes :long_name, :name

    # Cached relationship. With lazy_load_data its linkage is only rendered
    # when the writer is actually included.
    belongs_to(
      :writer,
      serializer: WriterSerializer,
      cached: true,
      lazy_load_data: true
    )

    # Uncachable relationship: never persisted in the cached fragment. The
    # block is re-evaluated on every call and `id` is read from its result.
    has_one(
      :fresh_blurb,
      id_method_name: :id,
      serializer: BlurbSerializer,
      cached: false
    ) { |record| record.fresh_blurb }

    cache_options(
      store: PROJECTION_STORE,
      namespace: 'novel',
      params: [:show_detail]
    )
  end
end
