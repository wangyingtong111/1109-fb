require 'spec_helper'

RSpec.describe JSONAPI::Serializer do
  # A self-referential tree: a directory points to its children and each child
  # points back to its parent (the root in this scenario). Attachments also
  # reference the directory they belong to.
  let(:root) do
    directory = Directory.new(id: '1', name: 'root')
    directory.parent = directory
    directory
  end
  let(:child_a) { Directory.new(id: '2', name: 'child-a') }
  let(:child_b) { Directory.new(id: '3', name: 'child-b') }
  # Deliberately shares the root's id but is a different resource type.
  let(:root_attachment) { Attachment.new(id: '1', label: 'readme', directory: root) }
  let(:child_attachment) { Attachment.new(id: '2', label: 'child-note', directory: child_a) }

  let(:include_params) do
    {
      include: %i[
        children
        children.parent
        children.attachments
        attachments
        attachments.directory
      ]
    }
  end

  before do
    root.children = [child_a, child_b]
    child_a.parent = root
    child_b.parent = root
    root.attachments = [root_attachment]
    child_a.attachments = [child_attachment]
  end

  describe 'single resource (root as the primary resource)' do
    let(:serialized) do
      DirectorySerializer.new(root, include_params).serializable_hash.as_json
    end

    it 'keeps the root as the primary data resource' do
      expect(serialized['data']).to include('id' => '1', 'type' => 'directory')
    end

    it 'includes the children and the back-referencing attachments' do
      expect(serialized['included']).to include(
        have_type('directory').and(have_id('2')),
        have_type('directory').and(have_id('3')),
        have_type('attachment').and(have_id('1')),
        have_type('attachment').and(have_id('2'))
      )
    end

    it 'never duplicates the primary root inside included' do
      root_in_included = serialized['included'].select do |record|
        record['type'] == 'directory' && record['id'] == '1'
      end

      expect(root_in_included).to be_empty
    end

    it 'does not include any (type, id) pair more than once' do
      pairs = serialized['included'].map { |record| record.values_at('type', 'id') }

      expect(pairs.uniq).to eq(pairs)
    end

    it 'keeps the link from a child back to the root' do
      child = serialized['included'].find do |record|
        record['type'] == 'directory' && record['id'] == '2'
      end

      expect(child)
        .to have_relationship('parent')
        .with_data('id' => '1', 'type' => 'directory')
    end

    it 'keeps the back-reference from an attachment to the root' do
      attachment = serialized['included'].find do |record|
        record['type'] == 'attachment' && record['id'] == '1'
      end

      expect(attachment)
        .to have_relationship('directory')
        .with_data('id' => '1', 'type' => 'directory')
    end

    it 'treats resources of different types sharing an id as independent' do
      types_for_id_one = serialized['included']
                          .select { |record| record['id'] == '1' }
                          .map { |record| record['type'] }

      expect(types_for_id_one).to contain_exactly('attachment')
    end
  end

  describe 'collection (each entry is a primary resource)' do
    let(:other_root) do
      directory = Directory.new(id: '9', name: 'other-root')
      directory.parent = directory
      directory.attachments = [Attachment.new(id: '9', label: 'other-readme', directory: directory)]
      directory
    end
    let(:serialized) do
      DirectorySerializer
        .new([root, other_root], include_params.merge(is_collection: true))
        .serializable_hash
        .as_json
    end

    it 'keeps both entries as primary data' do
      expect(serialized['data'].map { |record| record['id'] }).to eq(%w[1 9])
    end

    it 'never duplicates a primary resource inside included' do
      primary_pairs = serialized['data'].map { |record| record.values_at('type', 'id') }
      included_pairs = serialized['included'].map { |record| record.values_at('type', 'id') }

      expect(included_pairs & primary_pairs).to be_empty
    end

    it 'still includes attachments that happen to share a primary id' do
      expect(serialized['included']).to include(
        have_type('attachment').and(have_id('1')),
        have_type('attachment').and(have_id('9'))
      )
    end
  end

  describe 'a direct self reference' do
    let(:serialized) do
      DirectorySerializer.new(root, include: [:parent]).serializable_hash.as_json
    end

    it 'keeps the relationship linkage without re-adding the resource' do
      expect(serialized['included']).to be_empty
      expect(serialized['data'])
        .to have_relationship('parent')
        .with_data('id' => '1', 'type' => 'directory')
    end
  end
end
