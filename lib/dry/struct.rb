# frozen_string_literal: true

require "weakref"

require "dry/core"
require "dry/types"

require "dry/struct/class_interface"
require "dry/struct/errors"
require "dry/struct/version"

module Dry
  # Constructor method for easily creating a {Dry::Struct}.
  # @return [Dry::Struct]
  # @example
  #   require 'dry-struct'
  #
  #   module Types
  #     include Dry.Types()
  #   end
  #
  #   Person = Dry.Struct(name: Types::String, age: Types::Integer)
  #   matz = Person.new(name: "Matz", age: 52)
  #   matz.name #=> "Matz"
  #   matz.age #=> 52
  #
  #   Test = Dry.Struct(expected: Types::String) { schema(schema.strict) }
  #   Test[expected: "foo", unexpected: "bar"]
  #   #=> Dry::Struct::Error: [Test.new] unexpected keys [:unexpected] in Hash input
  def self.Struct(attributes = Dry::Core::Constants::EMPTY_HASH, &block)
    Class.new(Dry::Struct) do
      attributes.each { |a, type| attribute a, type }
      module_eval(&block) if block_given?
    end
  end

  # Typed {Struct} with virtus-like DSL for defining schema.
  #
  # ### Differences between dry-struct and virtus
  #
  # {Struct} look somewhat similar to [Virtus][] but there are few significant differences:
  #
  # * {Struct}s don't provide attribute writers and are meant to be used
  #   as "data objects" exclusively.
  # * Handling of attribute values is provided by standalone type objects from
  #   [`dry-types`][].
  # * Handling of attribute hashes is provided by standalone hash schemas from
  #   [`dry-types`][].
  # * Struct classes quack like [`dry-types`][], which means you can use them
  #   in hash schemas, as array members or sum them
  #
  # {Struct} class can specify a constructor type, which uses [hash schemas][]
  # to handle attributes in `.new` method.
  #
  # [`dry-types`]: https://github.com/dry-rb/dry-types
  # [Virtus]: https://github.com/solnic/virtus
  # [hash schemas]: http://dry-rb.org/gems/dry-types/hash-schemas
  #
  # @example
  #   require 'dry-struct'
  #
  #   module Types
  #     include Dry.Types()
  #   end
  #
  #   class Book < Dry::Struct
  #     attribute :title, Types::String
  #     attribute :subtitle, Types::String.optional
  #   end
  #
  #   rom_n_roda = Book.new(
  #     title: 'Web Development with ROM and Roda',
  #     subtitle: nil
  #   )
  #   rom_n_roda.title #=> 'Web Development with ROM and Roda'
  #   rom_n_roda.subtitle #=> nil
  #
  #   refactoring = Book.new(
  #     title: 'Refactoring',
  #     subtitle: 'Improving the Design of Existing Code'
  #   )
  #   refactoring.title #=> 'Refactoring'
  #   refactoring.subtitle #=> 'Improving the Design of Existing Code'
  class Struct
    extend Core::Extensions
    include Core::Constants
    extend ClassInterface
    extend Core::Deprecations[:"dry-struct"]

    class << self
      # override `Dry::Types::Builder#prepend`
      define_method(:prepend, ::Module.method(:prepend))

      def loader
        @loader ||= ::Zeitwerk::Loader.new.tap do |loader|
          root = ::File.expand_path("..", __dir__)
          loader.tag = "dry-struct"
          loader.inflector = ::Zeitwerk::GemInflector.new("#{root}/dry-struct.rb")
          loader.push_dir(root)
          loader.ignore(
            "#{root}/dry-struct.rb",
            "#{root}/dry/struct/{class_interface,errors,extensions,printer,value,version}.rb",
            "#{root}/dry/struct/extensions"
          )
        end
      end
    end

    loader.setup

    include ::Dry::Equalizer(:__attributes__, inspect: false, immutable: true)

    # {Dry::Types::Hash::Schema} subclass with specific behaviour defined for
    # @return [Dry::Types::Hash::Schema]
    defines :schema
    schema Types["coercible.hash"].schema(EMPTY_HASH)

    defines :abstract_class
    abstract

    # Groups of attributes linked as aliases of the same identity.
    # See ClassInterface#link_attributes
    #
    # @return [Array<Array<Symbol>>]
    defines :linked_attributes
    linked_attributes EMPTY_ARRAY

    # @!attribute [Hash{Symbol => Object}] attributes
    attr_reader :attributes
    alias_method :__attributes__, :attributes

    # @param [Hash, #each] attributes
    def initialize(attributes)
      @attributes = attributes
    end

    # Retrieves value of previously defined attribute by its' `name`
    #
    # @param [String] name
    # @return [Object]
    #
    # @example
    #   class Book < Dry::Struct
    #     attribute :title, Types::String
    #     attribute :subtitle, Types::String.optional
    #   end
    #
    #   rom_n_roda = Book.new(
    #     title: 'Web Development with ROM and Roda',
    #     subtitle: nil
    #   )
    #   rom_n_roda[:title] #=> 'Web Development with ROM and Roda'
    #   rom_n_roda[:subtitle] #=> nil
    def [](name)
      @attributes.fetch(name) do
        if self.class.attribute_names.include?(name)
          nil
        else
          raise MissingAttributeError.new(attribute: name, klass: self.class)
        end
      end
    end

    # Converts the {Dry::Struct} to a hash with keys representing
    # each attribute (as symbols) and their corresponding values
    #
    # @return [Hash{Symbol => Object}]
    #
    # @example
    #   class Book < Dry::Struct
    #     attribute :title, Types::String
    #     attribute :subtitle, Types::String.optional
    #   end
    #
    #   rom_n_roda = Book.new(
    #     title: 'Web Development with ROM and Roda',
    #     subtitle: nil
    #   )
    #   rom_n_roda.to_hash
    #     #=> {title: 'Web Development with ROM and Roda', subtitle: nil}
    def to_h
      self.class.schema.each_with_object({}) do |key, result|
        result[key.name] = Hashify[self[key.name]] if attributes.key?(key.name)
      end
    end
    # TODO: remove in 2.0
    alias_method :to_hash, :to_h

    # Create a copy of {Dry::Struct} with overriden attributes
    #
    # Nested structs are updated in place: a hash value patches the current
    # nested struct attribute by attribute, so untouched nested structs keep
    # their identity and only actually changed structs are rebuilt. Passing a
    # struct instance (or a full hash of attributes) still replaces the value
    # as a whole. Missing keys keep their current values, `nil` clears the
    # attribute if its type allows it.
    #
    # @param [Hash{Symbol => Object}] changeset
    #
    # @return [Struct]
    #
    # @example
    #   class Book < Dry::Struct
    #     attribute :title, Types::String
    #     attribute :subtitle, Types::String.optional
    #   end
    #
    #   rom_n_roda = Book.new(
    #     title: 'Web Development with ROM and Roda',
    #     subtitle: '2nd edition'
    #   )
    #     #=> #<Book title="Web Development with ROM and Roda" subtitle="2nd edition">
    #
    #   rom_n_roda.new(subtitle: '3rd edition')
    #     #=> #<Book title="Web Development with ROM and Roda" subtitle="3rd edition">
    def new(changeset)
      __patch__(changeset)
    end
    alias_method :__new__, :new

    # Applies a partial changeset to the struct, rebuilding only the nested
    # structs whose attributes actually change
    #
    # @param [Hash{Symbol => Object}] changeset
    # @param [Array<Symbol>] path path from the root struct, used in error messages
    #
    # @return [Struct]
    #
    # @api private
    def __patch__(changeset, path = EMPTY_ARRAY)
      deep = {}
      shallow = {}

      changeset.each do |key, value|
        if value.is_a?(::Hash) && __attributes__[key].is_a?(Struct)
          deep[key] = value
        else
          shallow[key] = value
        end
      end

      patched = __attributes__.dup

      unless shallow.empty?
        patched.merge!(
          self.class.schema.apply(shallow, skip_missing: true, resolve_defaults: false)
        )
      end

      __deep_patch__(deep, shallow, path).each { |key, value| patched[key] = value }

      self.class.load(patched)
    rescue Types::SchemaError, Types::MissingKeyError, Types::UnknownKeysError => exception
      raise Error, "[#{self}.new] #{path.empty? ? "" : "#{path.join(".")}: "}#{exception}"
    end

    # Builds updated nested structs for a hash of attribute patches
    #
    # Attributes linked via ClassInterface#link_attributes that are confirmed
    # to reference the same object are updated together with a single new
    # instance. Attributes without a linked group are patched independently.
    #
    # @param [Hash{Symbol => Hash}] deep attribute patches
    # @param [Hash{Symbol => Object}] shallow explicit replacements and clears
    # @param [Array<Symbol>] path path from the root struct
    #
    # @return [Hash{Symbol => Struct}]
    #
    # @api private
    def __deep_patch__(deep, shallow, path)
      results = {}

      deep.each do |key, patch|
        next if results.key?(key)

        current = __attributes__[key]
        group = self.class.linked_attributes.find { |members| members.include?(key) }

        if group
          # Explicit replacements and clears detach an attribute from the
          # identity shared with its aliases, so they are never confirmed
          confirmed = group.select do |member|
            member != key && !shallow.key?(member) && __attributes__[member].equal?(current)
          end

          patches = {key => patch}
          confirmed.each { |member| patches[member] = deep[member] if deep.key?(member) }

          updated = current.__patch__(__merge_aliased_patches__(patches, path), path + [key])

          confirmed.each { |member| results[member] = updated }
          results[key] = updated
        else
          results[key] = current.__patch__(patch, path + [key])
        end
      end

      results
    end

    # Merges patches targeting aliased attributes into a single patch
    #
    # @param [Hash{Symbol => Hash}] patches patches by attribute name
    # @param [Array<Symbol>] path path from the root struct
    #
    # @return [Hash{Symbol => Object}]
    #
    # @raise [ConflictingAliasesError] when aliases receive incompatible values
    #
    # @api private
    def __merge_aliased_patches__(patches, path)
      assignments = {}

      patches.each do |member, patch|
        __flatten_patch__(patch).each do |trail, value|
          (assignments[trail] ||= []) << [member, value]
        end
      end

      conflicts = []
      merged = {}

      assignments.each do |trail, sources|
        values = sources.map(&:last)

        if values.uniq.size > 1
          conflicts << sources.map { |member, _| path + [member] + trail }
        else
          branch = trail[0..-2].reduce(merged) { |hash, key| hash[key] ||= {} }
          branch[trail[-1]] = values.first
        end
      end

      raise ConflictingAliasesError.new(self.class, conflicts) unless conflicts.empty?

      merged
    end

    # Flattens a nested patch into a hash of leaf trails to their values
    #
    # @param [Hash{Symbol => Object}] patch
    # @param [Array<Symbol>] trail
    #
    # @return [Hash{Array<Symbol> => Object}]
    #
    # @api private
    def __flatten_patch__(patch, trail = EMPTY_ARRAY)
      patch.each_with_object({}) do |(key, value), leaves|
        if value.is_a?(::Hash)
          leaves.merge!(__flatten_patch__(value, trail + [key]))
        else
          leaves[trail + [key]] = value
        end
      end
    end

    # @return [String]
    def inspect
      klass = self.class
      attrs = klass.attribute_names.map { |key| " #{key}=#{@attributes[key].inspect}" }.join
      "#<#{klass.name || klass.inspect}#{attrs}>"
    end

    # Pattern matching support
    #
    # @api private
    def deconstruct_keys(_keys) = attributes
  end
end

require "dry/struct/extensions"
require "dry/struct/printer"
require "dry/struct/value"
