require 'spec_helper'

RSpec.describe JSONAPI::Serializer, 'document-local identifiers' do
  # An unsaved ticket carrying local identifier "t7" and a persisted ticket
  # whose public id is also "t7". They reference each other.
  let(:unsaved_ticket) { Ticket.new(subject: 'Unsaved preview') }
  let(:persisted_ticket) { Ticket.new(id: 't7', subject: 'Persisted ticket') }

  before do
    unsaved_ticket.duplicate_of = persisted_ticket
    unsaved_ticket.related_ticket_ids = [persisted_ticket, unsaved_ticket]
    persisted_ticket.duplicate_of = unsaved_ticket
  end

  def find_resource(collection, identity)
    collection.find do |resource|
      identity.all? { |key, value| resource[key.to_s] == value }
    end
  end

  describe 'identity inside one document' do
    let(:serialized) do
      TicketSerializer.new(
        [unsaved_ticket, persisted_ticket],
        include: [:duplicate_of, :related_tickets],
        lid: { unsaved_ticket => 't7' }
      ).serializable_hash.as_json
    end

    it 'keeps the local number and the persisted id as distinct identities' do
      local_resource = find_resource(serialized['data'], 'lid' => 't7')
      saved_resource = find_resource(serialized['data'], 'id' => 't7')

      expect(local_resource).to include('lid' => 't7', 'type' => 'ticket')
      expect(local_resource).not_to have_key('id')
      expect(saved_resource).to include('id' => 't7', 'type' => 'ticket')
      expect(saved_resource).not_to have_key('lid')
      expect(local_resource).not_to eq(saved_resource)
    end

    it 'links the unsaved record by lid and the persisted record by id' do
      local_resource = find_resource(serialized['data'], 'lid' => 't7')
      saved_resource = find_resource(serialized['data'], 'id' => 't7')

      expect(local_resource.dig('relationships', 'duplicate_of', 'data'))
        .to eq('id' => 't7', 'type' => 'ticket')
      expect(saved_resource.dig('relationships', 'duplicate_of', 'data'))
        .to eq('lid' => 't7', 'type' => 'ticket')
    end

    it 'reuses the same local identity when the object is referenced twice' do
      local_resource = find_resource(serialized['data'], 'lid' => 't7')

      expect(local_resource.dig('relationships', 'related_tickets', 'data'))
        .to include(
          { 'id' => 't7', 'type' => 'ticket' },
          { 'lid' => 't7', 'type' => 'ticket' }
        )
    end

    it 'renders each referenced resource once in included' do
      included_lids = serialized['included'].map { |resource| resource['lid'] }.compact
      included_ids = serialized['included'].map { |resource| resource['id'] }.compact

      expect(included_lids).to eq(%w[t7])
      expect(included_ids).to eq(%w[t7])
    end
  end

  describe 'conflicting local identifiers' do
    it 'raises a locatable error instead of silently repointing a relationship' do
      other_unsaved = Ticket.new(subject: 'Another preview')
      other_unsaved.duplicate_of = unsaved_ticket

      expect do
        TicketSerializer.new(
          [unsaved_ticket, other_unsaved],
          include: [:duplicate_of],
          lid: { unsaved_ticket => 't7', other_unsaved => 't7' }
        ).serializable_hash
      end.to raise_error(JSONAPI::Serializer::LidConflictError) do |error|
        expect(error.lid).to eq('t7')
        expect(error.record_type.to_s).to eq('ticket')
        expect(error.message).to include('t7')
      end
    end
  end

  describe 'document scoping' do
    let(:options) do
      { include: [:duplicate_of], lid: { unsaved_ticket => 't7' } }
    end

    it 'keeps local identity and included state confined to each document' do
      first_document = TicketSerializer.new([unsaved_ticket, persisted_ticket], options).serializable_hash.as_json
      second_document = TicketSerializer.new([unsaved_ticket, persisted_ticket], options).serializable_hash.as_json

      [first_document, second_document].each do |document|
        local_resource = find_resource(document['data'], 'lid' => 't7')
        saved_resource = find_resource(document['data'], 'id' => 't7')

        expect(local_resource).to include('lid' => 't7')
        expect(saved_resource.dig('relationships', 'duplicate_of', 'data'))
          .to eq('lid' => 't7', 'type' => 'ticket')
        expect(document['included'].map { |resource| resource['lid'] }.compact).to eq(%w[t7])
      end
    end
  end

  describe 'backward compatibility' do
    it 'serializes by persisted id without a local identifier declaration' do
      parent = Ticket.new(id: 'p1', subject: 'Legacy parent')
      child = Ticket.new(id: 'c1', subject: 'Legacy child')
      parent.duplicate_of = child

      serialized = TicketSerializer.new(
        [parent],
        include: [:duplicate_of]
      ).serializable_hash.as_json

      expect(serialized['data'].first).to include('id' => 'p1', 'type' => 'ticket')
      expect(serialized['data'].first).not_to have_key('lid')
      expect(serialized['data'].first.dig('relationships', 'duplicate_of', 'data'))
        .to eq('id' => 'c1', 'type' => 'ticket')
    end

    it 'rejects a non-hash lid option' do
      expect do
        TicketSerializer.new(persisted_ticket, lid: 't7').serializable_hash
      end.to raise_error(ArgumentError)
    end
  end
end
