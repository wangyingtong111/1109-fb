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
      # tested in activerecord & sequel plugin tests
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
          "version" => @attacher.file.version,
        ], @attacher.file_data
      end
    end
  end

  describe "attachment versions" do
    before do
      @shrine.plugin :entity
      @entity_class = entity_class(:file_data)
    end

    it "detects when the file was replaced at the same location" do
      # version 1 is received at a location derived from the record
      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("version 1"), location: "case-7")
      file_v1 = attacher.file

      payload_v1 = attacher.file_data # enqueued job reference

      # version 2 is submitted to the same location
      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("version 2"), location: "case-7")
      file_v2 = attacher.file

      assert_equal file_v1.id, file_v2.id # same storage key
      refute_equal file_v1.version, file_v2.version

      entity = @entity_class.new(file_data: file_v2.to_json)

      # the pending version 1 task is recognized as outdated
      assert_raises Shrine::AttachmentChanged do
        @shrine::Attacher.retrieve(entity: entity, name: :file, file: payload_v1)
      end

      # the version 2 task is unaffected and reads the submitted content
      retrieved = @shrine::Attacher.retrieve(entity: entity, name: :file, file: attacher.file_data)

      assert_equal "version 2", retrieved.file.read
    end

    it "doesn't change the version when only metadata is refreshed" do
      @shrine.plugin :refresh_metadata

      attacher = @shrine::Attacher.new
      attacher.attach(fakeio("version 1"), location: "case-7", metadata: { "foo" => "bar" })

      payload = attacher.file_data

      attacher = @shrine::Attacher.from_data(attacher.data)
      attacher.refresh_metadata!

      entity = @entity_class.new(file_data: attacher.data.to_json)

      retrieved = @shrine::Attacher.retrieve(entity: entity, name: :file, file: payload)

      assert_equal payload["version"], retrieved.file.version
      assert_equal "version 1", retrieved.file.read
    end

    it "checks the version again before atomic persistence" do
      file_v1 = @attacher.upload(fakeio("version 1"), location: "case-7")
      attacher = @shrine::Attacher.from_entity(@entity_class.new(file_data: file_v1.to_json), :file)

      # another process replaces the file at the same location in the meanwhile
      file_v2 = @attacher.upload(fakeio("version 2"), location: "case-7")
      replaced_entity = @entity_class.new(file_data: file_v2.to_json)

      persisted = false

      assert_raises Shrine::AttachmentChanged do
        attacher.abstract_atomic_persist(
          reload: -> (&block) { block.call replaced_entity },
          persist: -> { persisted = true },
        )
      end

      refute persisted
    end

    it "atomically persists when the version still matches" do
      file = @attacher.upload(fakeio("version 1"), location: "case-7")
      entity = @entity_class.new(file_data: file.to_json)
      attacher = @shrine::Attacher.from_entity(entity, :file)

      persisted = false

      attacher.abstract_atomic_persist(
        reload: -> (&block) { block.call entity },
        persist: -> { persisted = true },
      )

      assert persisted
    end

    it "atomically persists when only metadata has changed" do
      file = @attacher.upload(fakeio("version 1"), location: "case-7")
      attacher = @shrine::Attacher.from_entity(@entity_class.new(file_data: file.to_json), :file)

      refreshed_data = file.data.merge("metadata" => file.metadata.merge("foo" => "bar"))
      refreshed_entity = @entity_class.new(file_data: refreshed_data.to_json)

      persisted = false

      attacher.abstract_atomic_persist(
        reload: -> (&block) { block.call refreshed_entity },
        persist: -> { persisted = true },
      )

      assert persisted
    end

    it "keeps the original reference valid when storage change fails and reference is restored" do
      cached_file = @attacher.upload(fakeio("content"), :cache, location: "case-7")
      entity = @entity_class.new(file_data: cached_file.to_json)

      payload = @shrine::Attacher.from_entity(entity, :file).file_data

      attacher = @shrine::Attacher.retrieve(entity: entity, name: :file, file: payload)

      # the storage change itself succeeds, but persisting it fails, so the
      # record keeps referencing the original file
      error = assert_raises RuntimeError do
        attacher.abstract_atomic_promote(
          location: "case-7",
          reload: -> (&block) { block.call entity },
          persist: -> { fail "database is down" },
        )
      end
      assert_equal "database is down", error.message

      # the underlying content at the same storage path gets overwritten
      @shrine.storages[:cache].store["case-7"] = "tampered"

      # the original batch is still considered valid, because versions are
      # compared from file data, not from storage content
      retrieved = @shrine::Attacher.retrieve(entity: entity, name: :file, file: payload)

      assert_equal cached_file.version, retrieved.file.version
    end

    describe "legacy payloads" do
      before do
        @file = @attacher.upload(fakeio)
        @legacy_data = { "id" => @file.id, "storage" => "store" } # no version
        @entity = @entity_class.new(file_data: @file.to_json)
      end

      it "falls back to location & storage comparison by default" do
        attacher = @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data)

        assert_equal @file, attacher.file

        assert_raises Shrine::AttachmentChanged do
          @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data.merge("id" => "other"))
        end
      end

      it "raises a retryable error in strict mode" do
        @shrine.plugin :atomic_helpers, legacy_version: :strict

        assert_raises Shrine::AttachmentVersionUnknown do
          @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data)
        end
      end

      it "uses the application-declared check when configured" do
        @shrine.plugin :atomic_helpers, legacy_version: -> (referenced, current) { referenced.id == current.id }

        attacher = @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data)
        assert_equal @file, attacher.file

        @shrine.plugin :atomic_helpers, legacy_version: -> (referenced, current) { false }

        assert_raises Shrine::AttachmentChanged do
          @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data)
        end
      end

      it "raises a retryable error when the application-declared check cannot determine the version" do
        @shrine.plugin :atomic_helpers, legacy_version: -> (referenced, current) { nil }

        assert_raises Shrine::AttachmentVersionUnknown do
          @shrine::Attacher.retrieve(entity: @entity, name: :file, file: @legacy_data)
        end
      end

      it "applies the legacy strategy on atomic persistence" do
        @shrine.plugin :atomic_helpers, legacy_version: :strict

        legacy_file = @shrine.uploaded_file(@legacy_data)
        attacher = @shrine::Attacher.from_entity(@entity, :file)

        assert_raises Shrine::AttachmentVersionUnknown do
          attacher.abstract_atomic_persist(
            legacy_file,
            reload: -> (&block) { block.call @entity },
            persist: -> {},
          )
        end
      end
    end
  end
end
