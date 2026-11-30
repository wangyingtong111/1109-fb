# frozen_string_literal: true

require "active_support/core_ext/enumerable"

module ActiveModel
  # Active \Model \Serialization
  # ============================
  #
  # Provides a basic serialization to a serializable_hash for your objects.
  #
  # A minimal implementation could be:
  #
  # ```
  # class Person
  #   include ActiveModel::Serialization
  #
  #   attr_accessor :name
  #
  #   def attributes
  #     {'name' => nil}
  #   end
  # end
  # ```
  #
  # Which would provide you with:
  #
  # ```
  # person = Person.new
  # person.serializable_hash   # => {"name"=>nil}
  # person.name = "Bob"
  # person.serializable_hash   # => {"name"=>"Bob"}
  # ```
  #
  # An `attributes` hash must be defined and should contain any attributes you
  # need to be serialized. Attributes must be strings, not symbols.
  # When called, serializable hash will use instance methods that match the name
  # of the attributes hash's keys. In order to override this behavior, override
  # the `read_attribute_for_serialization` method.
  #
  # ActiveModel::Serializers::JSON module automatically includes
  # the `ActiveModel::Serialization` module, so there is no need to
  # explicitly include `ActiveModel::Serialization`.
  #
  # A minimal implementation including JSON would be:
  #
  # ```
  # class Person
  #   include ActiveModel::Serializers::JSON
  #
  #   attr_accessor :name
  #
  #   def attributes
  #     {'name' => nil}
  #   end
  # end
  # ```
  #
  # Which would provide you with:
  #
  # ```
  # person = Person.new
  # person.serializable_hash   # => {"name"=>nil}
  # person.as_json             # => {"name"=>nil}
  # person.to_json             # => "{\"name\":null}"
  #
  # person.name = "Bob"
  # person.serializable_hash   # => {"name"=>"Bob"}
  # person.as_json             # => {"name"=>"Bob"}
  # person.to_json             # => "{\"name\":\"Bob\"}"
  # ```
  #
  # Valid options are `:only`, `:except`, `:methods`, `:include` and
  # `:back_edges`. The following are all valid examples:
  #
  # ```
  # person.serializable_hash(only: 'name')
  # person.serializable_hash(include: :address)
  # person.serializable_hash(include: { address: { only: 'city' }})
  # ```
  #
  # When an association points back to an object already present on the
  # current serialization path, the recursion would never terminate. Pass
  # `back_edges: :reference` to emit a back reference to that object instead
  # of traversing it again:
  #
  # ```
  # person.serializable_hash(include: { company: { include: :employees } },
  #                          back_edges: :reference)
  # # => { "name" => "Dimitri",
  # #      "company" => { "name" => "Acme",
  # #                     "employees" => [{ "id" => 1 }] } }
  # ```
  #
  # Only objects on the path currently being serialized produce back
  # references. The same object reached through a different path is still
  # serialized in full, and collections keep their original order and keys.
  # A Proc may be passed instead of `:reference` to customize the back
  # reference; it receives the object that closed the cycle.
  module Serialization
    # Carries the back-edge strategy and the objects on the serialization
    # path currently being traversed. Each branch derives its own state, so
    # an object reached through a different path is serialized in full.
    class SerializationState # :nodoc:
      attr_reader :back_edges, :path

      def initialize(back_edges, path)
        @back_edges = back_edges
        @path = path
      end

      def including(record)
        SerializationState.new(back_edges, path + [record])
      end

      def include?(record)
        path.any? { |ancestor| ancestor.equal?(record) }
      end
    end

    # Returns a serialized hash of your object.
    #
    # ```
    # class Person
    #   include ActiveModel::Serialization
    #
    #   attr_accessor :name, :age
    #
    #   def attributes
    #     {'name' => nil, 'age' => nil}
    #   end
    #
    #   def capitalized_name
    #     name.capitalize
    #   end
    # end
    #
    # person = Person.new
    # person.name = 'bob'
    # person.age  = 22
    # person.serializable_hash                # => {"name"=>"bob", "age"=>22}
    # person.serializable_hash(only: :name)   # => {"name"=>"bob"}
    # person.serializable_hash(except: :name) # => {"age"=>22}
    # person.serializable_hash(methods: :capitalized_name)
    # # => {"name"=>"bob", "age"=>22, "capitalized_name"=>"Bob"}
    # ```
    #
    # Example with `:include` option
    #
    # ```
    # class User
    #   include ActiveModel::Serializers::JSON
    #   attr_accessor :name, :notes # Emulate has_many :notes
    #   def attributes
    #     {'name' => nil}
    #   end
    # end
    #
    # class Note
    #   include ActiveModel::Serializers::JSON
    #   attr_accessor :title, :text
    #   def attributes
    #     {'title' => nil, 'text' => nil}
    #   end
    # end
    #
    # note = Note.new
    # note.title = 'Battle of Austerlitz'
    # note.text = 'Some text here'
    #
    # user = User.new
    # user.name = 'Napoleon'
    # user.notes = [note]
    #
    # user.serializable_hash
    # # => {"name" => "Napoleon"}
    # user.serializable_hash(include: { notes: { only: 'title' }})
    # # => {"name" => "Napoleon", "notes" => [{"title"=>"Battle of Austerlitz"}]}
    # ```
    def serializable_hash(options = nil)
      attribute_names = attribute_names_for_serialization

      return serializable_attributes(attribute_names) if options.blank?

      if only = options[:only]
        attribute_names = Array(only).map(&:to_s) & attribute_names
      elsif except = options[:except]
        attribute_names -= Array(except).map(&:to_s)
      end

      hash = serializable_attributes(attribute_names)

      Array(options[:methods]).each { |m| hash[m.to_s] = send(m) }

      state = serializable_state_for(options)
      state = state.including(self) if state

      serializable_add_includes(options) do |association, records, opts|
        hash[association.to_s] = serializable_records_for_association(records, opts, state)
      end

      hash
    end

    # Hook method defining how an attribute value should be retrieved for
    # serialization. By default this is assumed to be an instance named after
    # the attribute. Override this method in subclasses should you need to
    # retrieve the value for a given attribute differently:
    #
    # ```
    # class MyClass
    #   include ActiveModel::Serialization
    #
    #   def initialize(data = {})
    #     @data = data
    #   end
    #
    #   def read_attribute_for_serialization(key)
    #     @data[key]
    #   end
    # end
    # ```
    def read_attribute_for_serialization(key)
      send(key)
    end

    # Returns the value emitted in place of an association that points back
    # to an object already present on the current serialization path when
    # `back_edges: :reference` is used.
    #
    # Override this method to change how back references are represented.
    # The default implementation references the object's `id` when it
    # responds to it, and otherwise emits an empty hash.
    def serializable_back_reference
      respond_to?(:id) ? { "id" => id } : {}
    end

    private
      def attribute_names_for_serialization
        attributes.keys
      end

      def serializable_attributes(attribute_names)
        attribute_names.index_with { |n| read_attribute_for_serialization(n) }
      end

      # Serializes the records of an association while tracking the current
      # serialization path. Records that are already part of the path are
      # treated as back edges when `:back_edges` is enabled.
      def serializable_records_for_association(records, options, state)
        return serializable_records(records, options) unless state

        if records.respond_to?(:to_ary)
          records.to_ary.map do |record|
            serializable_record_for_path(record, options, state)
          end
        else
          serializable_record_for_path(records, options, state)
        end
      end

      def serializable_records(records, options)
        if records.respond_to?(:to_ary)
          records.to_ary.map { |record| record.serializable_hash(options) }
        else
          records.serializable_hash(options)
        end
      end

      def serializable_record_for_path(record, options, state)
        if state.include?(record)
          return build_serializable_back_reference(record, state.back_edges)
        end

        record.serializable_hash(options.merge(_serialization_state: state))
      end

      def build_serializable_back_reference(record, back_edges)
        if back_edges.is_a?(Proc)
          back_edges.call(record)
        else
          record.serializable_back_reference
        end
      end

      def validate_back_edges_option(back_edges)
        unless back_edges == :reference || back_edges.is_a?(Proc) || !back_edges
          raise ArgumentError, "Unknown :back_edges option #{back_edges.inspect}; expected :reference or a Proc"
        end
      end

      def serializable_state_for(options)
        if options.key?(:back_edges)
          back_edges = options[:back_edges]
          validate_back_edges_option(back_edges)
          SerializationState.new(back_edges, []) if back_edges
        else
          options[:_serialization_state]
        end
      end

      # Add associations specified via the `:include` option.
      #
      # Expects a block that takes as arguments:
      #
      # ```
      # +association+ - name of the association
      # +records+     - the association record(s) to be serialized
      # +opts+        - options for the association records
      # ```
      def serializable_add_includes(options = {}) # :nodoc:
        return unless includes = options[:include]

        unless includes.is_a?(Hash)
          includes = Hash[Array(includes).flat_map { |n| n.is_a?(Hash) ? n.to_a : [[n, {}]] }]
        end

        includes.each do |association, opts|
          if records = send(association)
            yield association, records, opts
          end
        end
      end
  end
end
