module Representable
  # Partial representations describe an operation, not a property. They are
  # deliberately kept outside Definition so two views of the same object can
  # have their own round-trip boundaries.
  module Partial
    SELECTION_KEYS = [
      :partial,
      :partial_fields,
      :only,
      :only_fields,
      :fields,
      :sync,
      :sync_fields,
      :selected,
      :selected_fields,
      :write_fields
    ].freeze

    class Receipt
      attr_reader :selected, :written, :rendered, :deleted

      def initialize
        @selected = []
        @written  = []
        @rendered = []
        @deleted  = []
      end

      def select(name)
        add(@selected, name)
        self
      end

      def write(name, value=nil)
        add(@written, name)
        if cleared?(value)
          add(@deleted, name)
        else
          @deleted.delete(name.to_sym)
        end
        self
      end

      def render(name)
        add(@rendered, name)
        self
      end

      def selected_fields
        selected.dup
      end

      def written_fields
        written.dup
      end

      def rendered_fields
        rendered.dup
      end

      def deleted_fields
        deleted.dup
      end

      def to_h
        {
          selected: selected_fields,
          written:  written_fields,
          rendered: rendered_fields,
          deleted:  deleted_fields
        }
      end

      def [](name)
        to_h[name.to_sym]
      end

      def empty?
        to_h.values.all?(&:empty?)
      end

      def selected?(name)
        selected.include?(name.to_sym)
      end

      def written?(name)
        written.include?(name.to_sym)
      end

      def rendered?(name)
        rendered.include?(name.to_sym)
      end

      def deleted?(name)
        deleted.include?(name.to_sym)
      end

    private

      def add(collection, name)
        name = name.to_sym
        collection << name unless collection.include?(name)
      end

      def cleared?(value)
        value.nil? || (value.respond_to?(:empty?) && value.empty?)
      end
    end

    class State
      attr_reader :receipt, :pending

      def initialize
        @receipt = Receipt.new
        @pending = Receipt.new
        @rendered_fields = []
      end

      def begin_parse
        @receipt = Receipt.new
        @rendered_fields.each { |name| @receipt.render(name) }
      end

      def begin_render
        @receipt = Receipt.new
      end

      def commit_render
        @rendered_fields = receipt.rendered_fields
      end

      def record_selected(name)
        receipt.select(name)
      end

      def record_written(name, value)
        receipt.write(name, value)
        pending.write(name, value)
      end

      def record_rendered(name)
        receipt.render(name)
      end

      def selected_fields
        receipt.selected_fields
      end

      def written_fields
        pending.written_fields
      end
      alias_method :pending_fields, :written_fields

      def rendered_fields
        @rendered_fields.dup
      end
      alias_method :round_trip_fields, :rendered_fields

      def deleted_fields
        pending.deleted_fields
      end

      def clear_pending
        @pending = Receipt.new
        self
      end
    end

    module_function

    def configure!(options, state)
      active, selection = selection_for(options)

      options[:_representable_partial] = active
      options[:_representable_partial_selection] = selection
      options[:_representable_partial_state] = state

      options
    end

    def selection_for(options)
      key = SELECTION_KEYS.find { |name| options.key?(name) }
      return [false, nil] unless key

      value = options[key]
      return [false, nil] if value == false || value.nil?

      return [true, nil] if value == true
      return [true, fields_from(value.selected_fields.empty? ? value.rendered_fields : value.selected_fields)] if value.is_a?(Receipt)

      [true, normalize_selection(value)]
    end

    def active?(options)
      options[:_representable_partial] == true
    end

    def selected?(options, name)
      return true unless active?(options)

      selection = options[:_representable_partial_selection]
      return true if selection.nil?
      return !!selection[name.to_sym] if selection.is_a?(::Hash)

      selection.include?(name.to_sym)
    end

    def propagate!(child_options, parent_options, name)
      return child_options unless active?(parent_options)
      return child_options if SELECTION_KEYS.any? { |key| child_options.key?(key) }

      nested = nested_selection(parent_options, name)
      child_options[:partial] = nested.nil? ? true : nested
      child_options
    end

    def state(options)
      options[:_representable_partial_state]
    end

    def record_selected(options, name, value=nil)
      state(options).record_selected(name) if state(options)
      record_option_target(options, :selected, name, value)
    end

    def record_written(options, name, value)
      state(options).record_written(name, value) if state(options)
      record_option_target(options, :written, name, value)
    end

    def record_rendered(options, name, value=nil)
      state(options).record_rendered(name) if state(options)
      record_option_target(options, :rendered, name, value)
    end

    def fields_from(value)
      case value
      when ::Hash
        value.each_with_object([]) do |(name, selected), fields|
          fields << name.to_sym if selected
        end
      else
        Array(value).collect(&:to_sym)
      end
    end

    def normalize_selection(value)
      case value
      when ::Hash
        value.each_with_object({}) do |(name, selected), selection|
          selection[name.to_sym] = selected == true ? true : normalize_selection(selected)
        end
      else
        fields_from(value)
      end
    end

    def nested_selection(options, name)
      selection = options[:_representable_partial_selection]
      return unless selection.is_a?(::Hash)

      value = selection[name.to_sym] || selection[name.to_s]
      return if value.nil? || value == false
      return true if value == true

      normalize_selection(value)
    end

    def record_option_target(options, kind, name, value)
      target = options[:receipt]
      record_in_target(target, kind, name, value) if target

      callback = options[:on_write]
      if callback && kind == :written
        case callback.arity
        when 1 then callback.call(name)
        when 2 then callback.call(name, value)
        else callback.call(kind, name, value)
        end
      end
    end

    def record_in_target(target, kind, name, value)
      if target.is_a?(Receipt)
        case kind
        when :selected then target.select(name)
        when :written  then target.write(name, value)
        when :rendered then target.render(name)
        end
        return
      end

      if target.is_a?(::Hash)
        key = target.key?(kind) ? kind : kind.to_s
        if target.key?(kind) || target.key?(kind.to_s)
          target[key] ||= []
          target[key] << name unless target[key].include?(name)
        else
          target[name] = kind == :written ? value : true
        end
        return
      end

      target << name if target.respond_to?(:<<) && (!target.respond_to?(:include?) || !target.include?(name))
    end
  end
end
