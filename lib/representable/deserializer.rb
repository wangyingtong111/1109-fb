module Representable
  # we don't use keyword args, because i didn't want to discriminate 1.9 users, yet.
  # this will soon get introduces and remove constructs like options[:binding][:default].

  # Deprecation strategy:
  # binding.evaluate_option_with_deprecation(:reader, options, :doc)
  #   => binding.evaluate_option(:reader, options) # always pass in options.

  AssignFragment = ->(input, options) { options[:fragment] = input }

  ReadFragment = ->(input, options) do
    value = options[:binding].read(input, options[:as])
    options[:binding].record_selected(options, value) unless Binding::FragmentNotFound == value
    value
  end
  Reader = ->(input, options) do
    value = options[:binding].evaluate_option(:reader, input, options)
    options[:binding].record_selected(options, value) unless Binding::FragmentNotFound == value
    value
  end

  StopOnNotFound = ->(input, _options) do
    Binding::FragmentNotFound == input ? Pipeline::Stop : input
  end

  StopOnNil = ->(input, _options) do # DISCUSS: Not tested/used, yet.
    input.nil? ? Pipeline::Stop : input
  end

  OverwriteOnNil = ->(input, options) do
    next input unless input.nil?
    next Pipeline::Stop if Partial.active?(options[:options] || {}) && !options[:binding].nil_clearable?

    SetValue.(input, options)
    Pipeline::Stop
  end

  Default = ->(input, options) do
    next input unless Binding::FragmentNotFound == input
    next Pipeline::Stop if Partial.active?(options[:options] || {})

    options[:binding][:default]
  end

  SkipParse = ->(input, options) do
    options[:binding].evaluate_option(:skip_parse, input, options) ? Pipeline::Stop : input
  end

  module Function
    class Prepare
      def call(input, options)
        binding = options[:binding]

        binding.evaluate_option(:prepare, input, options)
      end
    end

    class Decorate
      def call(object, options)
        binding = options[:binding]

        return object unless object # object might be nil.

        mod = binding.evaluate_option(:extend, object, options)

        prepare_for(mod, object, binding)
      end

      def prepare_for(mod, object, binding)
        mod.prepare(object)
      end
    end
  end

  module CreateObject
    Instance = ->(input, options) { options[:binding].evaluate_option(:instance, input, options)||
        raise( DeserializeError.new(":instance did not return class constant for `#{options[:binding].name}`.")) }
    Class    = ->(input, options) do
      binding = options[:binding]
      object_class = binding.evaluate_option(:class, input, options) ||
        raise( DeserializeError.new(":class did not return class constant for `#{options[:binding].name}`."))

      existing = existing_object(binding, object_class, options) if Partial.active?(options[:options] || {})
      existing || object_class.new
    end # FIXME: no additional args passed here, yet.

    Populator = ->(*) { raise "Populator: implement me!" }

    def self.existing_object(binding, object_class, options)
      context = binding.send(:exec_context, options)
      value = context.public_send(binding.getter)
      value = value[options[:index]] if binding.array? && value.respond_to?(:[]) && options.key?(:index)

      value if value.is_a?(object_class)
    rescue NoMethodError
      nil
    end
  end

  # CreateObject = Function::CreateObject.new
  Prepare      = Function::Prepare.new
  Decorate     = Function::Decorate.new
  Deserializer = ->(input, options) { options[:binding].evaluate_option(:deserialize, input, options) }

  Deserialize  =  ->(input, args) do
    binding, fragment, options = args[:binding], args[:fragment], args[:options]

    # user_options:
    child_options = OptionsForNested.(options, args[:binding])

    input.send(binding.deserialize_method, fragment, child_options)
  end

  ParseFilter = ->(input, options) do
    options[:binding][:parse_filter].(input, options)
  end

  Setter = ->(input, options) do
    binding = options[:binding]
    binding.set_value(input, options) { binding.evaluate_option(:setter, input, options) }
  end

  SetValue = ->(input, options) do
    binding = options[:binding]
    binding.set_value(input, options) do
      binding.send(:exec_context, options).send(binding.setter, input)
    end
  end


  Stop = ->(*) { Pipeline::Stop }

  If = ->(input, options) { options[:binding].evaluate_option(:if, nil, options) ? input : Pipeline::Stop }

  StopOnExcluded = ->(input, options) do
    return Pipeline::Stop if options[:options] && !Partial.selected?(options[:options], options[:binding].name)
    return input unless options[:options]
    return input unless props = (options[:options][:exclude] || options[:options][:include])

    res = props.include?(options[:binding].name.to_sym) # false with include: Stop. false with exclude: go!

    return input if options[:options][:include]&&res
    return input if options[:options][:exclude]&&!res

    Pipeline::Stop
  end
end
