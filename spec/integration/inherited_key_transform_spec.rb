require 'spec_helper'
require 'active_support/cache'

InheritedTransformReviewStep = Struct.new(:id, :label)
InheritedTransformTicket = Struct.new(:id, :due_date, :trace_name, :review_steps, :payload)

class InheritedTransformReviewStepSerializer
  include JSONAPI::Serializer

  set_type :review_step
  attributes :label
end

class InheritedTransformTicketSerializer
  include JSONAPI::Serializer

  set_type :ticket
  attribute :due_date, if: ->(_record, params) { params[:hide_due] != true }
  attribute :payload
  has_many(
    :review_steps,
    serializer: InheritedTransformReviewStepSerializer,
    if: ->(_record, params) { params[:hide_steps] != true }
  ) { |ticket| ticket.review_steps }
end

class InheritedTransformTicketV2Serializer < InheritedTransformTicketSerializer
  attributes :trace_name
  set_key_transform :dash
  set_type :ticket
end

class InheritedTransformTicketCamelSerializer < InheritedTransformTicketSerializer
  set_key_transform :camel_lower
  set_type :ticket
end

class InheritedTransformExplicitTicketSerializer
  include JSONAPI::Serializer

  set_type :ticket
  attribute :due_date, key: :deadline
end

class InheritedTransformExplicitTicketV2Serializer < InheritedTransformExplicitTicketSerializer
  attributes :trace_name
  set_key_transform :dash
  set_type :ticket
end

class CachedInheritedTransformTicketSerializer < InheritedTransformTicketSerializer
  cache_options(
    store: ActiveSupport::Cache::MemoryStore.new,
    namespace: 'inherited-transform'
  )
end

class CachedInheritedTransformTicketV2Serializer < CachedInheritedTransformTicketSerializer
  attributes :trace_name
  set_key_transform :dash
  set_type :ticket
end

RSpec.describe JSONAPI::Serializer do
  let(:review_step) { InheritedTransformReviewStep.new('step-1', 'review') }
  let(:ticket) do
    InheritedTransformTicket.new(
      'ticket-1',
      'tomorrow',
      'trace',
      [review_step],
      { 'user_key' => 'untouched' }
    )
  end

  def attributes_for(serializer, record, options = {})
    serializer.new(record, options).serializable_hash.as_json['data']['attributes']
  end

  it 'remaps inherited attributes and relationships without changing the parent' do
    expect(attributes_for(InheritedTransformTicketV2Serializer, ticket)).to eq(
      'due-date' => 'tomorrow',
      'payload' => { 'user_key' => 'untouched' },
      'trace-name' => 'trace'
    )
    expect(attributes_for(InheritedTransformTicketSerializer, ticket)).to eq(
      'due_date' => 'tomorrow',
      'payload' => { 'user_key' => 'untouched' }
    )
  end

  it 'keeps explicit public names when a subclass changes transform' do
    expect(attributes_for(InheritedTransformExplicitTicketV2Serializer, ticket)).to eq(
      'deadline' => 'tomorrow',
      'trace-name' => 'trace'
    )
  end

  it 'resolves fields and includes with each version public names' do
    old_serialized = InheritedTransformTicketSerializer.new(
      ticket,
      fields: { ticket: [:due_date, :review_steps] },
      include: ['review_steps']
    ).serializable_hash.as_json
    new_serialized = InheritedTransformTicketV2Serializer.new(
      ticket,
      fields: { ticket: [:'due-date', :'review-steps'] },
      include: ['review-steps']
    ).serializable_hash.as_json

    expect(old_serialized['data']['attributes'].keys).to eq(['due_date'])
    expect(old_serialized['data']['relationships'].keys).to eq(['review_steps'])
    expect(new_serialized['data']['attributes'].keys).to eq(['due-date'])
    expect(new_serialized['data']['relationships'].keys).to eq(['review-steps'])
    expect(old_serialized['included'].first['attributes'].keys).to eq(['label'])
    expect(new_serialized['included'].first['attributes'].keys).to eq(['label'])
  end

  it 'keeps inherited conditional logic after remapping' do
    attributes = attributes_for(
      InheritedTransformTicketV2Serializer,
      ticket,
      params: { hide_due: true, hide_steps: true }
    )

    expect(attributes.keys).to eq(['payload', 'trace-name'])
  end

  it 'raises a locatable error when transformed public keys collide' do
    expect do
      Class.new(InheritedTransformTicketSerializer) do
        set_key_transform :dash
        attribute :'due-date'
      end
    end.to raise_error(
      JSONAPI::Serializer::KeyCollisionError,
      /due-date.*due_date/
    )
  end

  it 'allows sibling serializers to keep independent transforms' do
    expect(attributes_for(InheritedTransformTicketCamelSerializer, ticket).keys).to eq(%w[dueDate payload])
    expect(attributes_for(InheritedTransformTicketSerializer, ticket).keys).to eq(%w[due_date payload])
  end

  it 'keeps cached and uncached versions isolated across interleaved rendering' do
    2.times do
      expect(attributes_for(CachedInheritedTransformTicketSerializer, ticket).keys).to eq(%w[due_date payload])
      expect(attributes_for(CachedInheritedTransformTicketV2Serializer, ticket).keys).to eq(
        %w[due-date payload trace-name]
      )
    end

    expect(attributes_for(InheritedTransformTicketSerializer, ticket).keys).to eq(%w[due_date payload])
    expect(attributes_for(InheritedTransformTicketV2Serializer, ticket).keys).to eq(
      %w[due-date payload trace-name]
    )
  end
end
