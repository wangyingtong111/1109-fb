# frozen_string_literal: true

# A minimal cache backend used by the projection specs.
#
# It stores the serialized Hash directly and returns the very same object on
# read. This lets the specs prove that the serializer never mutates a cached
# fragment when merging per-call, uncachable relationships. It also counts
# cache misses (block executions) and hits per record/namespace so the specs
# can assert which projections are recomputed and which are reused.
class CountingCacheStore
  def initialize
    clear
  end

  def clear
    @entries = {}
    @misses = Hash.new(0)
    @hits = Hash.new(0)
  end

  def fetch(record, options = {}, &block)
    key = storage_key(record, options)
    if @entries.key?(key)
      @hits[key] += 1
      return @entries[key]
    end

    @misses[key] += 1
    @entries[key] = block.call
  end

  def read(record, options = {})
    @entries[storage_key(record, options)]
  end

  def delete(record, options = {})
    !!@entries.delete(storage_key(record, options))
  end

  def misses(record, namespace)
    @misses[storage_key(record, namespace: namespace)]
  end

  def hits(record, namespace)
    @hits[storage_key(record, namespace: namespace)]
  end

  private

  def storage_key(record, options)
    [record.object_id, options[:namespace]]
  end
end
