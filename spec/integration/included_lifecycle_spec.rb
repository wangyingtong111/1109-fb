# frozen_string_literal: true

require 'spec_helper'

RSpec.describe JSONAPI::Serializer, 'included de-duplication lifecycle' do
  # Minimal POROs so the examples stay self-contained.
  class LifecycleOwner
    attr_accessor :id, :name

    def initialize(id, name)
      @id = id
      @name = name
    end
  end

  class LifecyclePlan
    attr_accessor :id, :title, :owner, :auditor

    def initialize(id, title, owner, auditor = nil)
      @id = id
      @title = title
      @owner = owner
      @auditor = auditor
    end
  end

  class LifecycleOwnerSerializer
    include JSONAPI::Serializer

    set_type :owner
    attributes :name
  end

  # While the shared owner is being serialized this re-enters the *same* outer
  # serializer instance exactly once to build another complete document.
  class ReentrantPlanSerializer
    include JSONAPI::Serializer

    set_type :plan
    attributes :title
    has_one :owner, serializer: LifecycleOwnerSerializer, id_method_name: :id

    class << self
      attr_accessor :shared_instance
      attr_accessor :reentry_count

      def reentered?(serializer)
        @reentered_ids ||= Set.new
        @reentered_ids.include?(serializer.object_id)
      end

      def mark_reentered(serializer)
        @reentered_ids ||= Set.new
        @reentered_ids << serializer.object_id
      end

      def reset_reentry!
        @reentered_ids = Set.new
        self.reentry_count = 0
      end
    end

    attribute :nested_document do |_object, _params|
      instance = ReentrantPlanSerializer.shared_instance
      if instance && !ReentrantPlanSerializer.reentered?(instance)
        ReentrantPlanSerializer.mark_reentered(instance)
        ReentrantPlanSerializer.reentry_count = (ReentrantPlanSerializer.reentry_count || 0) + 1
        instance.serializable_hash
      end
    end
  end

  # Raises while rendering the second included object so the first included
  # object has already been written when the export fails.
  class FlakyOwnerSerializer
    include JSONAPI::Serializer

    set_type :owner
    attributes :name

    class << self
      attr_accessor :fail_once
    end

    attribute :boom do
      raise 'boom' if FlakyOwnerSerializer.fail_once
    end
  end

  class FlakyPlanSerializer
    include JSONAPI::Serializer

    set_type :plan
    attributes :title
    has_one :owner, serializer: LifecycleOwnerSerializer, id_method_name: :id
    has_one :auditor, serializer: FlakyOwnerSerializer, id_method_name: :id
  end

  let(:shared_owner) { LifecycleOwner.new(1, 'Ada') }
  let(:plan) { LifecyclePlan.new(10, 'Interface plan', shared_owner) }

  after do
    ReentrantPlanSerializer.shared_instance = nil
    ReentrantPlanSerializer.reset_reentry!
    FlakyOwnerSerializer.fail_once = false
  end

  describe 're-using one serializer instance for several documents' do
    it 'includes the shared owner once in every independently rendered document' do
      serializer = ReentrantPlanSerializer.new(plan, include: [:owner])

      first_document = serializer.serializable_hash
      second_document = serializer.serializable_hash

      expect(first_document[:included].map { |item| item[:id] }).to eq(['1'])
      expect(second_document[:included].map { |item| item[:id] }).to eq(['1'])
    end

    it 'keeps the outer document de-duplicated after a re-entrant document unwinds' do
      serializer = ReentrantPlanSerializer.new(plan, include: [:owner])
      ReentrantPlanSerializer.shared_instance = serializer

      outer_document = serializer.serializable_hash

      inner_document = outer_document[:data][:attributes][:nested_document]
      expect(inner_document).to be_a(Hash)
      expect(inner_document[:included].map { |item| item[:id] }).to eq(['1'])
      expect(outer_document[:included].map { |item| item[:id] }).to eq(['1'])
    end

    it 'only re-enters the same instance once' do
      serializer = ReentrantPlanSerializer.new(plan, include: [:owner])
      ReentrantPlanSerializer.shared_instance = serializer

      expect { serializer.serializable_hash }.not_to raise_error
      expect(ReentrantPlanSerializer.reentry_count).to be(1)
    end
  end

  describe 'a failed export followed by a successful one' do
    it 'does not lose any item that should be included on retry' do
      auditor = LifecycleOwner.new(2, 'Grace')
      flaky_plan = LifecyclePlan.new(30, 'Audit plan', shared_owner, auditor)
      serializer = FlakyPlanSerializer.new(flaky_plan, include: %i[owner auditor])

      FlakyOwnerSerializer.fail_once = true
      expect { serializer.serializable_hash }.to raise_error(RuntimeError, 'boom')

      FlakyOwnerSerializer.fail_once = false
      successful_document = serializer.serializable_hash
      expect(successful_document[:included].map { |item| item[:id] }.sort).to eq(%w[1 2])
    end
  end

  describe 'serial invocations' do
    it 'returns identical structures from serializable_hash and to_hash' do
      serializer = ReentrantPlanSerializer.new(plan, include: [:owner])

      expect(serializer.serializable_hash).to eq(serializer.to_hash)
    end

    it 'de-duplicates included records within a single collection document' do
      other_owner = LifecycleOwner.new(3, 'Linus')
      plans = [
        LifecyclePlan.new(40, 'Plan D', shared_owner),
        LifecyclePlan.new(50, 'Plan E', shared_owner),
        LifecyclePlan.new(60, 'Plan F', other_owner)
      ]
      serializer = ReentrantPlanSerializer.new(plans, include: [:owner], is_collection: true)

      first_document = serializer.serializable_hash
      second_document = serializer.serializable_hash

      expected_ids = %w[1 3]
      expect(first_document[:included].map { |item| item[:id] }.sort).to eq(expected_ids)
      expect(second_document[:included].map { |item| item[:id] }.sort).to eq(expected_ids)
    end
  end
end
