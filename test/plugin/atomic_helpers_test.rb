require "test_helper"
require "shrine/plugins/atomic_helpers"

describe Shrine::Plugins::AtomicHelpers do
  before do
    @attacher = attacher { plugin :atomic_helpers }
    @shrine   = @attacher.shrine_class
  end

  describe "Attacher" do
    describe ".retrieve" do
      describe "for entities" do
        before do
          @shrine.plugin :entity

          @file = @attacher.upload(fakeio)

          @entity_class = entity_class(:file_data)
          @entity       = @entity_class.new(file_data: @file.to_json)
        end

        it "reads attacher attribute on an entity" do
          @entity_class.include @shrine::Attachment.new(:file, store: :other_store)

          attacher = @shrine::Attacher.retrieve(
            entity: @entity,
            name:   :file,
            file:   @file,
          )

          assert_equal @entity,      attacher.record
          assert_equal :file,        attacher.name
          assert_equal :other_store, attacher.store_key
        end

        it "forwards additional options to attacher attribute" do
          @entity_class.include @shrine::Attachment.new(:file, store: :other_store)

          attacher = @shrine::Attacher.retrieve(
            entity: @entity,
            name:   :file,
            file:   @file,
            cache:  :other_cache,
          )

          assert_equal :other_cache, attacher.cache_key
          assert_equal :other_store, attacher.store_key
        end

        it "creates entity attacher if attacher attribute is not defined" do
          attacher = @shrine::Attacher.retrieve(
            entity: @entity,
            name:   :file,
            file:   @file,
          )

          assert_instance_of @shrine::Attacher, attacher
          assert_equal @entity, attacher.record
          assert_equal :file,   attacher.name
          assert_equal :cache,  attacher.cache_key
          assert_equal :store,  attacher.store_key

          attacher.set(nil) # attacher doesn't attempt to write
        end

        it "forwards additional options when creating attacher" do
          attacher = @shrine::Attacher.retrieve(
            entity: @entity,
            name:   :file,
            file:   @file,
            store:  :other_store,
          )

          assert_equal :other_store, attacher.store_key
        end

        it "fails when attached file is different" do
          different_file = @attacher.upload(fakeio)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              entity: @entity,
              name:   :file,
              file:   different_file.data,
            )
          end

          @entity_class.include @shrine::Attachment.new(:file)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              entity: @entity,
              name:   :file,
              file:   different_file.data,
            )
          end
        end

        it "fails when there is no attached file" do
          @entity = @entity_class.new(file_data: nil)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              entity: @entity,
              name:   :file,
              file:   @file.data,
            )
          end

          @entity_class.include @shrine::Attachment.new(:file)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              entity: @entity,
              name:   :file,
              file:   @file.data,
            )
          end
        end
      end

      describe "for models" do
        before do
          @shrine.plugin :model

          @file = @attacher.upload(fakeio)

          @model_class = model_class(:file_data)
          @model       = @model_class.new(file_data: @file.to_json)
        end

        it "reads attacher attribute on a model" do
          @model_class.include @shrine::Attachment.new(:file, store: :other_store)

          attacher = @shrine::Attacher.retrieve(
            model: @model,
            name:  :file,
            file:  @file,
          )

          assert_equal @model,       attacher.record
          assert_equal :file,        attacher.name
          assert_equal :other_store, attacher.store_key
        end

        it "forwards additional options to attacher attribute" do
          @model_class.include @shrine::Attachment.new(:file, store: :other_store)

          attacher = @shrine::Attacher.retrieve(
            model: @model,
            name:  :file,
            file:  @file,
            cache: :other_cache,
          )

          assert_equal :other_cache, attacher.cache_key
          assert_equal :other_store, attacher.store_key
        end

        it "creates model attacher if attacher attribute is not defined" do
          attacher = @shrine::Attacher.retrieve(
            model: @model,
            name:  :file,
            file:  @file,
          )

          assert_instance_of @shrine::Attacher, attacher
          assert_equal @model, attacher.record
          assert_equal :file,  attacher.name
          assert_equal :cache, attacher.cache_key
          assert_equal :store, attacher.store_key

          attacher.attach(fakeio)

          assert_equal attacher.file.to_json, @model.file_data # model attachers write
        end

        it "forwards additional options when creating attacher" do
          attacher = @shrine::Attacher.retrieve(
            model: @model,
            name:  :file,
            file:  @file,
            store: :other_store,
          )

          assert_equal :other_store, attacher.store_key
        end

        it "fails when attached file is different" do
          different_file = @attacher.upload(fakeio)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              model: @model,
              name:  :file,
              file:  different_file.data,
            )
          end

          @model_class.include @shrine::Attachment.new(:file)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              model: @model,
              name:   :file,
              file:   different_file.data,
            )
          end
        end

        it "fails when there is no attached file" do
          @model = @model_class.new(file_data: nil)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              model: @model,
              name:  :file,
              file:  @file.data,
            )
          end

          @model_class.include @shrine::Attachment.new(:file)

          assert_raises Shrine::AttachmentChanged do
            @shrine::Attacher.retrieve(
              model: @model,
              name:  :file,
              file:  @file.data,
            )
          end
        end
      end

      it "requires either entity or model to be passed in" do
        assert_raises ArgumentError do
          @shrine::Attacher.retrieve(
            name: :file,
            file: @file,
          )
        end
      end
    end

    describe "#abstract_atomic_promote" do
      it "promotes the cached file and persists it" do
        @shrine.plugin :derivatives
        attacher = @shrine::Attacher.new

        attacher.attach_cached(fakeio)
        attacher.add_derivative(:plain, fakeio, storage: :cache)

        persisted = false
        attacher.abstract_atomic_promote(
          reload:  false,
          persist: -> { persisted = true },
        )

        assert attacher.stored?
        assert attacher.stored?(attacher.derivatives[:plain])
        assert persisted
      end

      it "restores the cached attachment when persistence is rejected" do
        @shrine.plugin :derivatives
        attacher = @shrine::Attacher.new

        cached_file      = attacher.attach_cached(fakeio)
        cached_derivative = attacher.add_derivative(:plain, fakeio, storage: :cache)

        assert_raises(RuntimeError) do
          attacher.abstract_atomic_promote(
            reload:  false,
            persist: -> { raise "persistence rejected" },
          )
        end

        # the request stays unconfirmed and keeps pointing at the cache
        assert attacher.changed?
        assert attacher.cached?
        assert_equal cached_file, attacher.file
        assert attacher.cached?(attacher.derivatives[:plain])
        assert_equal cached_derivative, attacher.derivatives[:plain]

        # the cache stays readable while nothing is publicly promoted
        assert cached_file.exists?
        assert cached_derivative.exists?
        assert_empty @shrine.storages[:store].store
      end

      it "can be retried after persistence is allowed again" do
        @shrine.plugin :derivatives
        attacher = @shrine::Attacher.new

        cached_file      = attacher.attach_cached(fakeio)
        cached_derivative = attacher.add_derivative(:plain, fakeio, storage: :cache)

        attempts = 0
        persist  = -> do
          attempts += 1
          raise "persistence rejected" if attempts == 1
        end

        assert_raises(RuntimeError) do
          attacher.abstract_atomic_promote(reload: false, persist: persist)
        end

        attacher.abstract_atomic_promote(reload: false, persist: persist)

        assert attacher.stored?
        assert attacher.stored?(attacher.derivatives[:plain])
        refute_equal cached_file.id, attacher.file.id
        refute_equal cached_derivative.id, attacher.derivatives[:plain].id

        # only the confirmed promotion remains in permanent storage
        assert_equal [attacher.file.id, attacher.derivatives[:plain].id].sort,
                     @shrine.storages[:store].store.keys.sort
      end

      it "restores the model column when persistence is rejected" do
        @shrine.plugin :model
        @shrine.plugin :derivatives

        model_class = self.model_class(:file_data)
        model_class.include @shrine::Attachment.new(:file)
        model       = model_class.new
        attacher    = @shrine::Attacher.from_model(model, :file)

        attacher.attach_cached(fakeio)
        attacher.add_derivative(:plain, fakeio, storage: :cache)
        cached_data = model.file_data

        assert_raises(RuntimeError) do
          attacher.abstract_atomic_promote(
            reload:  false,
            persist: -> { raise "persistence rejected" },
          )
        end

        assert_equal cached_data, model.file_data
        assert attacher.cached?
      end

      it "deletes only the uncommitted promotion on an attachment change" do
        @shrine.plugin :entity
        @shrine.plugin :derivatives

        record_class = entity_class(:file_data)
        record       = record_class.new(file_data: nil)
        attacher     = @shrine::Attacher.from_entity(record, :file)

        cached_file = attacher.attach_cached(fakeio)
        attacher.add_derivative(:plain, fakeio, storage: :cache)

        # another writer commits a different attachment in the meantime
        other_record   = record_class.new(file_data: nil)
        other_attacher = @shrine::Attacher.from_entity(other_record, :file)
        other_cached   = other_attacher.attach_cached(fakeio("other"))
        other_attacher.attach(other_cached)
        committed_other = other_attacher.file

        assert_raises(Shrine::AttachmentChanged) do
          attacher.abstract_atomic_promote(
            reload:  -> (&block) { block.call(record_class.new(file_data: committed_other.to_json)) },
            persist: -> { raise "must not persist on conflict" },
          )
        end

        # the other writer's confirmed version is left untouched
        assert committed_other.exists?
        assert_equal [committed_other.id], @shrine.storages[:store].store.keys

        # the original cache stays readable; the conflicting promotion itself
        # is not rolled back (the AttachmentChanged contract is preserved)
        assert cached_file.exists?
        assert attacher.stored?
      end

      it "rolls back without derivatives loaded" do
        attacher = @shrine::Attacher.new

        cached_file = attacher.attach_cached(fakeio)

        assert_raises(RuntimeError) do
          attacher.abstract_atomic_promote(
            reload:  false,
            persist: -> { raise "persistence rejected" },
          )
        end

        assert attacher.cached?
        assert_equal cached_file, attacher.file
        assert_empty @shrine.storages[:store].store
      end
    end

    describe "#abstract_atomic_persist" do
      # tested in activerecord & sequel plugin tests
    end

    describe "#file_data" do
      it "returns file data without metadata or derivatives" do
        @shrine.plugin :derivatives
        @attacher = @shrine::Attacher.new

        @attacher.attach(fakeio, metadata: { "foo" => "bar" })
        @attacher.add_derivatives({ one: fakeio, two: fakeio })

        assert_equal Hash[
          "id"      => @attacher.file.id,
          "storage" => @attacher.file.storage_key.to_s,
        ], @attacher.file_data
      end
    end
  end
end
