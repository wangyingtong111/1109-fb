require 'spec_helper'

RSpec.describe JSONAPI::Serializer do
  # Resource identity must be compared through the exact public
  # representation emitted in the document: the pair of `type` and the
  # stringified `id`, never a string built by joining them with "_".
  describe 'included resource identity deduplication' do
    let(:identity_model) do
      Class.new do
        attr_accessor :id, :label

        def initialize(id, label)
          @id = id
          @label = label
        end
      end
    end

    it 'keeps type_x/y and type/x_y as distinct identities and dedupes repeats' do
      model = identity_model

      type_x_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :type_x
        set_id :id
        attribute(:label)
      end
      type_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :type
        set_id :id
        attribute(:label)
      end

      first = model.new('y', 'first-shape')
      second = model.new('x_y', 'second-shape')
      duplicate_a = model.new('y', 'duplicate-a')
      duplicate_b = model.new('y', 'duplicate-b')

      parent_model = Struct.new(:first_target, :second_target, :dup_a, :dup_b) do
        def id = 'parent-1'
        def first_target_id = first_target.id
        def second_target_id = second_target.id
        def dup_a_id = dup_a.id
        def dup_b_id = dup_b.id
      end

      parent_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :parent
        set_id :id
        has_one :first_target, serializer: type_x_serializer
        has_one :second_target, serializer: type_serializer
        has_one :dup_a, serializer: type_x_serializer
        has_one :dup_b, serializer: type_x_serializer
      end

      parent = parent_model.new(first, second, duplicate_a, duplicate_b)
      serialized = parent_serializer.new(
        parent, include: %i[first_target second_target dup_a dup_b]
      ).serializable_hash

      expect(serialized[:included].map { |r| [r[:type], r[:id]] }).to eq(
        [[:type_x, 'y'], [:type, 'x_y']]
      )

      repeated = serialized[:included].find { |r| r[:type] == :type_x }
      expect(repeated[:attributes][:label]).to eq('first-shape')

      relationships = serialized[:data][:relationships]
      expect(relationships[:first_target][:data]).to eq(id: 'y', type: :type_x)
      expect(relationships[:second_target][:data]).to eq(id: 'x_y', type: :type)
      expect(relationships[:dup_a][:data]).to eq(id: 'y', type: :type_x)
      expect(relationships[:dup_b][:data]).to eq(id: 'y', type: :type_x)
    end

    it 'dedupes numeric and string ids using the emitted public representation' do
      model = identity_model

      widget_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :widget
        set_id :id
        attribute(:label)
      end

      parent_model = Struct.new(:numeric_child, :string_child) do
        def id = 'parent-1'
        def numeric_child_id = numeric_child.id
        def string_child_id = string_child.id
      end

      parent_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :numeric_parent
        set_id :id
        has_one :numeric_child, serializer: widget_serializer
        has_one :string_child, serializer: widget_serializer
      end

      parent = parent_model.new(model.new(42, 'numeric-shape'), model.new('42', 'string-shape'))
      serialized = parent_serializer.new(
        parent, include: %i[numeric_child string_child]
      ).serializable_hash

      expect(serialized[:included].size).to eq(1)
      expect(serialized[:included].first[:type]).to eq(:widget)
      expect(serialized[:included].first[:id]).to eq('42')
      expect(serialized[:included].first[:attributes][:label]).to eq('numeric-shape')
    end

    it 'keeps separator identities separate under sparse fieldsets and caching across traversal orders' do
      model = identity_model

      node_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :node
        set_id :id
        attribute :name
        cache_options(store: ActiveSupport::Cache::MemoryStore.new, namespace: 'node-test')
      end
      node_a_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :node_a
        set_id :id
        attribute :name
        cache_options(store: ActiveSupport::Cache::MemoryStore.new, namespace: 'node-a-test')
      end

      parent_model = Struct.new(:alpha, :beta, :gamma) do
        def id = 'parent-1'
        def alpha_id = alpha.id
        def beta_id = beta.id
        def gamma_id = gamma.id
      end

      parent_serializer = Class.new do
        include JSONAPI::Serializer
        set_type :container
        set_id :id
        has_one :alpha, serializer: node_serializer
        has_one :beta, serializer: node_a_serializer
        has_one :gamma, serializer: node_serializer
      end

      node_model = Class.new do
        attr_accessor :id, :name

        def initialize(id, name)
          @id = id
          @name = name
        end
      end

      alpha = node_model.new('a_b', 'alpha-name')
      beta = node_model.new('b', 'beta-name')
      gamma = node_model.new('a_b', 'gamma-name')
      parent = parent_model.new(alpha, beta, gamma)

      first_order = parent_serializer.new(
        parent,
        include: %i[alpha beta gamma],
        fields: { node: [:name], node_a: [:name] }
      ).serializable_hash

      expect(first_order[:included].map { |r| [r[:type], r[:id]] }).to eq(
        [[:node, 'a_b'], [:node_a, 'b']]
      )
      expect(first_order[:included].map { |r| r[:attributes] }).to eq(
        [{ name: 'alpha-name' }, { name: 'beta-name' }]
      )

      second_order = parent_serializer.new(
        parent,
        include: %i[gamma beta alpha],
        fields: { node: [:name], node_a: [:name] }
      ).serializable_hash

      expect(second_order[:included].map { |r| [r[:type], r[:id]] }).to eq(
        [[:node, 'a_b'], [:node_a, 'b']]
      )
      expect(second_order[:included].map { |r| r[:attributes] }).to eq(
        [{ name: 'gamma-name' }, { name: 'beta-name' }]
      )
    end
  end
end
