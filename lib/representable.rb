require "uber/delegates"
require "uber/callable"
require "declarative/schema"

require "representable/option"
require "representable/config"
require "representable/definition"
require "representable/declarative"
require "representable/deserializer"
require "representable/serializer"
require "representable/binding"
require "representable/pipeline"
require "representable/partial"
require "representable/insert" # Pipeline::Insert
require "representable/cached"
require "representable/for_collection"
require "representable/represent"

module Representable
  autoload :Binding, 'representable/binding'
  autoload :HashMethods, 'representable/hash_methods'
  autoload :Decorator, 'representable/decorator'

  autoload :Hash, 'representable/hash'
  autoload :JSON, 'representable/json'
  autoload :Object, 'representable/object'
  autoload :YAML, 'representable/yaml'
  autoload :XML, 'representable/xml'


  attr_writer :representable_attrs

  def self.included(base)
    base.class_eval do
      extend Declarative
      # make Representable horizontally and vertically inheritable.
      extend ModuleExtensions, ::Declarative::Heritage::Inherited, ::Declarative::Heritage::Included
      extend ClassMethods
      extend ForCollection
      extend Represent
    end
  end

private
  # Reads values from +doc+ and sets properties accordingly.
  def update_properties_from(doc, options, format)
    propagated_options = normalize_options(**options)
    Partial.state(propagated_options).begin_parse if Partial.active?(propagated_options)

    representable_map!(doc, propagated_options, format, :uncompile_fragment)
    represented
  end

  # Compiles the document going through all properties.
  def create_representation_with(doc, options, format)
    propagated_options = normalize_options(**options)
    Partial.state(propagated_options).begin_render if Partial.active?(propagated_options)

    representable_map!(doc, propagated_options, format, :compile_fragment)
    Partial.state(propagated_options).commit_render if Partial.active?(propagated_options)
    doc
  end


  def representable_map(options, format)
    Binding::Map.new(representable_bindings_for(format, options))
  end

  def representable_map!(doc, options, format, method)
    options = {doc: doc, options: options, represented: represented, decorator: self}

    representable_map(options, format).(method, options) # .(:uncompile_fragment, options)
  end

  def representable_bindings_for(format, options)
    representable_attrs.collect {|definition| format.build(definition) }
  end

  def normalize_options(user_options: {}, **options)
    Partial.configure!({ user_options: user_options }.merge(options), representable_partial_state)
  end

  # Prepares options for a particular nested representer.
  # This is used in Serializer and Deserializer.
  OptionsForNested = ->(options, binding) do
    child_options = {user_options: options[:user_options], }

    # wrap:
    child_options[:wrap] = binding[:wrap] unless binding[:wrap].nil?

    # nested params:
    child_options.merge!(options[binding.name.to_sym]) if options[binding.name.to_sym]
    Partial.propagate!(child_options, options, binding.name)
    child_options
  end

  public

  def representable_partial_state
    @representable_partial_state ||= Partial::State.new
  end

  alias_method :partial_state, :representable_partial_state

  def representable_receipt
    representable_partial_state.receipt
  end

  alias_method :partial_receipt, :representable_receipt
  alias_method :last_receipt, :representable_receipt
  alias_method :receipt, :representable_receipt

  def selected_fields
    representable_partial_state.selected_fields
  end

  def written_fields
    representable_partial_state.written_fields
  end

  alias_method :pending_fields, :written_fields

  def rendered_fields
    representable_partial_state.rendered_fields
  end

  alias_method :round_trip_fields, :rendered_fields

  def deleted_fields
    representable_partial_state.deleted_fields
  end

  def clear_pending!
    representable_partial_state.clear_pending
  end

  def representable_attrs
    @representable_attrs ||= self.class.definitions
  end

  def representation_wrap(options = {})
    representable_attrs.wrap_for(represented, options)
  end

  def represented
    self
  end

  module ModuleExtensions
    # Copies the representable_attrs reference to the extended object.
    # Note that changing attrs in the instance will affect the class configuration.
    def extended(object)
      super
      object.representable_attrs=(representable_attrs) # yes, we want a hard overwrite here and no inheritance.
    end
  end

  module ClassMethods
    def prepare(represented)
      represented.extend(self)
    end
  end
end
