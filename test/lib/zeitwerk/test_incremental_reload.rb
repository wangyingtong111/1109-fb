# frozen_string_literal: true

require 'test_helper'

class TestIncrementalReload < LoaderTest
  module Namespace; end

  test 'reloads the changed constant and the constants that depend on it, leaving the rest untouched' do
    files = [
      ['schema.rb', 'class Schema; def self.version; 1; end; end'],
      ['reader.rb', 'class Reader; SCHEMA = Schema; end'],
      ['meter.rb',  'class Meter; end']
    ]
    with_setup(files) do
      assert Schema
      assert Reader
      assert Meter

      schema_oid = Schema.object_id
      reader_oid = Reader.object_id
      meter_oid  = Meter.object_id

      File.write('schema.rb', 'class Schema; def self.version; 2; end; end')

      loader.reload('schema.rb', dependencies: { 'Reader' => ['Schema'] })

      assert Schema.object_id != schema_oid
      assert Reader.object_id != reader_oid
      assert_equal meter_oid, Meter.object_id

      assert_equal 2, Schema.version
      assert Reader::SCHEMA.equal?(Schema)
    end
  end

  test 'only the affected constants fire on_unload callbacks' do
    files = [
      ['schema.rb', 'class Schema; end'],
      ['reader.rb', 'class Reader; def self.dep; Schema; end; end'],
      ['meter.rb',  'class Meter; end']
    ]
    with_setup(files) do
      unloaded = []
      loader.on_unload { |cpath, _value, _file| unloaded << cpath }

      assert Schema
      assert Reader
      assert Meter

      File.write('schema.rb', 'class Schema; def self.tag; :new; end; end')
      loader.reload('schema.rb', dependencies: { 'Reader' => ['Schema'] })

      assert_equal %w[Reader Schema], unloaded.sort
      assert Schema.respond_to?(:tag)
    end
  end

  test 'only the affected constants fire on_load callbacks again' do
    files = [
      ['schema.rb', 'class Schema; end'],
      ['reader.rb', 'class Reader; def self.dep; Schema; end; end'],
      ['meter.rb',  'class Meter; end']
    ]
    with_setup(files) do
      loaded = Hash.new(0)
      loader.on_load { |cpath, _value, _file| loaded[cpath] += 1 }

      assert Schema
      assert Reader
      assert Meter

      File.write('schema.rb', 'class Schema; end')
      loader.reload('schema.rb', dependencies: { 'Reader' => ['Schema'] })

      # Re-autoloading does not load eagerly; force them again.
      assert Schema
      assert Reader

      assert_equal 2, loaded['Schema']
      assert_equal 2, loaded['Reader']
      assert_equal 1, loaded['Meter']
    end
  end

  test 'accepts the constant path of the changed file instead of its file path' do
    files = [
      ['schema.rb', 'class Schema; end'],
      ['reader.rb', 'class Reader; def self.dep; Schema; end; end']
    ]
    with_setup(files) do
      assert Schema
      assert Reader
      schema_oid = Schema.object_id
      reader_oid = Reader.object_id

      File.write('schema.rb', 'class Schema; def self.tag; :ok; end; end')
      loader.reload('Schema', dependencies: { 'Reader' => ['Schema'] })

      assert Schema.object_id != schema_oid
      assert Reader.object_id != reader_oid
      assert Schema.respond_to?(:tag)
    end
  end

  test 'supports transitive dependencies' do
    files = [
      ['a.rb', 'class A; end'],
      ['b.rb', 'class B; def self.dep; A; end; end'],
      ['c.rb', 'class C; def self.dep; B; end; end'],
      ['d.rb', 'class D; end']
    ]
    with_setup(files) do
      assert A
      assert B
      assert C
      assert D
      oids = { A: A.object_id, B: B.object_id, C: C.object_id, D: D.object_id }

      File.write('a.rb', 'class A; def self.tag; :a; end; end')
      loader.reload('a.rb', dependencies: { 'B' => ['A'], 'C' => ['B'] })

      assert A.object_id != oids[:A]
      assert B.object_id != oids[:B]
      assert C.object_id != oids[:C]
      assert_equal oids[:D], D.object_id
      assert A.respond_to?(:tag)
    end
  end

  test 'reloads every constant in a dependency cycle together' do
    files = [
      ['a.rb', 'class A; def self.dep; B; end; end'],
      ['b.rb', 'class B; def self.dep; A; end; end'],
      ['c.rb', 'class C; end']
    ]
    with_setup(files) do
      assert A
      assert B
      assert C
      a_oid = A.object_id
      b_oid = B.object_id
      c_oid = C.object_id

      File.write('a.rb', 'class A; def self.dep; B; end; def self.tag; :cycled; end; end')
      loader.reload('a.rb', dependencies: { 'A' => ['B'], 'B' => ['A'] })

      assert A.object_id != a_oid
      assert B.object_id != b_oid
      assert_equal c_oid, C.object_id
      assert_equal :cycled, A.tag
    end
  end

  test 'dependencies can span different root directories' do
    files = [
      ['rd1/schema.rb', 'class Schema; end'],
      ['rd2/reader.rb', 'class Reader; def self.dep; Schema; end; end'],
      ['rd2/meter.rb',  'class Meter; end']
    ]
    with_setup(files) do
      assert Schema
      assert Reader
      assert Meter
      schema_oid = Schema.object_id
      reader_oid = Reader.object_id
      meter_oid  = Meter.object_id

      File.write('rd1/schema.rb', 'class Schema; def self.tag; :cross; end; end')
      loader.reload('rd1/schema.rb', dependencies: { 'Reader' => ['Schema'] })

      assert Schema.object_id != schema_oid
      assert Reader.object_id != reader_oid
      assert_equal meter_oid, Meter.object_id
      assert Schema.respond_to?(:tag)
    end
  end

  test 'a changed constant that has not been loaded yet does not require unloading' do
    files = [
      ['schema.rb', 'class Schema; end'],
      ['reader.rb', 'class Reader; def self.dep; Schema; end; end'],
      ['meter.rb',  'class Meter; end']
    ]
    with_setup(files) do
      assert Meter
      meter_oid = Meter.object_id

      File.write('schema.rb', 'class Schema; def self.tag; :lazy; end; end')
      loader.reload('schema.rb', dependencies: { 'Reader' => ['Schema'] })

      # Autoloads are still in place and pick the new contents up.
      assert Schema.respond_to?(:tag)
      assert Reader
      assert_equal meter_oid, Meter.object_id
    end
  end

  test 'without a dependency manifest a full reload is performed' do
    files = [
      ['x.rb', 'class X; end'],
      ['y.rb', 'class Y; end']
    ]
    with_setup(files) do
      assert X
      assert Y
      y_oid = Y.object_id

      File.write('x.rb', 'class X; def self.tag; :full; end; end')
      loader.reload

      assert X.respond_to?(:tag)
      assert Y.object_id != y_oid
    end
  end

  test 'passing changed paths without a manifest still performs a full reload' do
    files = [
      ['x.rb', 'class X; end'],
      ['y.rb', 'class Y; end']
    ]
    with_setup(files) do
      assert X
      assert Y
      y_oid = Y.object_id

      File.write('x.rb', 'class X; def self.tag; :full; end; end')
      loader.reload('x.rb', dependencies: nil)

      assert X.respond_to?(:tag)
      assert Y.object_id != y_oid
    end
  end

  test 'raises if reloading is disabled' do
    files = [['x.rb', 'X = 1']]
    with_files(files) do
      loader = new_loader(dirs: '.', enable_reloading: false)
      assert_raises(Zeitwerk::ReloadingDisabledError) do
        loader.reload('x.rb', dependencies: {})
      end
    end
  end

  test 'raises if called before setup' do
    loader = Zeitwerk::Loader.new
    loader.enable_reloading
    assert_raises(Zeitwerk::SetupRequired) do
      loader.reload('x.rb', dependencies: {})
    end
  end

  test 'raises for a path the loader does not manage' do
    files = [['x.rb', 'X = 1']]
    with_setup(files) do
      assert X
      outside = File.expand_path('../outside.rb')
      begin
        File.write(outside, 'Outside = 1')
        assert_raises(Zeitwerk::Error) do
          loader.reload(outside, dependencies: {})
        end
      ensure
        File.delete(outside) if File.exist?(outside)
      end
    end
  end

  test 'raises for an invalid constant path in the manifest' do
    files = [['x.rb', 'X = 1']]
    with_setup(files) do
      assert X
      assert_raises(NameError) do
        loader.reload('x.rb', dependencies: { 'invalid' => [] })
      end
    end
  end

  test 'raises for a non-string manifest entry' do
    files = [['x.rb', 'X = 1']]
    with_setup(files) do
      assert X
      assert_raises(TypeError) do
        loader.reload('x.rb', dependencies: { :X => [] })
      end
    end
  end

  test 'raises instead of attempting an incremental reload of a namespace directory' do
    files = [
      ['hotel/room.rb', 'Hotel::Room = 1']
    ]
    with_setup(files) do
      assert Hotel
      assert Hotel::Room
      room_oid = Hotel::Room.object_id

      assert_raises(Zeitwerk::Error) do
        loader.reload(File.expand_path('hotel'), dependencies: {})
      end

      # The refusal happens before any constant is removed.
      assert Hotel
      assert_equal room_oid, Hotel::Room.object_id
    end
  end

  test 'keeps the loader consistent after several incremental reloads' do
    files = [
      ['schema.rb', 'class Schema; end'],
      ['reader.rb', 'class Reader; def self.dep; Schema; end; end']
    ]
    with_setup(files) do
      assert Schema
      assert Reader

      3.times do |index|
        File.write('schema.rb', "class Schema; def self.version; #{index}; end; end")
        loader.reload('schema.rb', dependencies: { 'Reader' => ['Schema'] })
        assert_equal index, Schema.version
        assert Reader
      end

      # A full reload still works afterwards.
      loader.reload
      assert Schema
      assert Reader
    end
  end

  test 'works with qualified constant paths in a custom root namespace' do
    files = [
      ['schema.rb', "#{Namespace}::Schema = 1"],
      ['reader.rb', "#{Namespace}::Reader = #{Namespace}::Schema"]
    ]
    with_setup(files, namespace: Namespace) do
      assert Namespace::Schema
      assert Namespace::Reader
      schema_oid = Namespace::Schema.object_id
      reader_oid = Namespace::Reader.object_id

      File.write('schema.rb', "#{Namespace}::Schema = 2")
      loader.reload(
        'schema.rb',
        dependencies: { "#{Namespace}::Reader" => ["#{Namespace}::Schema"] }
      )

      assert Namespace::Schema.object_id != schema_oid
      assert Namespace::Reader.object_id != reader_oid
      assert_equal 2, Namespace::Schema
    end
  end

  test 'reloading a child of an explicit file-defined namespace keeps the namespace object' do
    files = [
      ['hotel.rb', 'module Hotel; end'],
      ['hotel/room.rb', 'module Hotel; module Room; end; end'],
      ['lobby.rb', 'class Lobby; end']
    ]
    with_setup(files) do
      assert Hotel
      assert Hotel::Room
      assert Lobby

      hotel_oid = Hotel.object_id
      room_oid = Hotel::Room.object_id
      lobby_oid = Lobby.object_id

      File.write('hotel/room.rb', 'module Hotel; module Room; def self.tag; :renovated; end; end; end')
      loader.reload('hotel/room.rb', dependencies: {})

      assert_equal hotel_oid, Hotel.object_id
      assert Hotel::Room.object_id != room_oid
      assert_equal lobby_oid, Lobby.object_id
      assert Hotel::Room.respond_to?(:tag)

      loader.reload
      assert Hotel::Room.respond_to?(:tag)
    end
  end
end
