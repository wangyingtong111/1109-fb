# frozen_string_literal: true

RSpec.describe 'filter sub-path patching' do
  let(:source) do
    Class.new(ActiveInteraction::Base) do
      hash :groups do
        integer :count, default: 0, desc: 'Industry count'
        string :memo, desc: 'Review memo'
      end

      array :lines, index_errors: true, default: [] do
        hash do
          integer :count, default: 1
          string :label
        end
      end

      def execute
        { groups: groups, lines: lines }
      end
    end
  end

  describe 'inheritance via .patch_filter' do
    it 'tightens only the addressed leaf and keeps sibling rules' do
      tight = Class.new(source) do
        patch_filter 'groups.count', required: true
      end

      outcome = tight.run(groups: { memo: 'x' })

      expect(outcome).to be_invalid
      expect(outcome.errors.attribute_names.map(&:to_s)).to eq ['groups.count']
      expect(outcome.errors.details[:'groups.count']).to eq [{ error: :missing }]

      result = tight.run!(groups: { memo: 'x', count: 2 })
      expect(result[:groups][:count]).to eq 2
      expect(result[:groups][:memo]).to eq 'x'
    end

    it 'keeps the source action on its old default' do
      Class.new(source) { patch_filter 'groups.count', required: true }

      result = source.run!(groups: { memo: 'x' })

      expect(result[:groups][:count]).to eq 0
      expect(result[:groups][:memo]).to eq 'x'
    end

    it 'supports block redeclaration and preserves descriptions' do
      tight = Class.new(source) do
        patch_filter 'groups.count' do
          integer :count
        end
      end

      groups = tight.filters[:groups]
      expect(groups.filters[:memo].desc).to eq 'Review memo'
      expect(groups.filters[:count].desc).to eq 'Industry count'
      expect(groups.filters[:count]).to_not be_default

      outcome = tight.run(groups: { memo: 'y' })
      expect(outcome.errors.attribute_names.map(&:to_s)).to eq ['groups.count']
      expect(tight.run!(groups: { memo: 'y', count: 5 })[:groups][:count]).to eq 5
    end

    it 'deep-copies the tree so the source and earlier classes are isolated' do
      before = source.run!(groups: { memo: 'm' }, lines: [{ label: 'a' }])

      tight = Class.new(source) { patch_filter 'groups.count', required: true }

      expect(tight.filters[:groups]).to_not equal source.filters[:groups]
      expect(tight.filters[:groups].filters[:count]).to_not equal source.filters[:groups].filters[:count]
      expect(source.filters[:groups].filters[:count]).to be_default
      expect(before[:groups][:count]).to eq 0
      expect(source.run!(groups: { memo: 'm' })[:groups][:count]).to eq 0
    end
  end

  describe '.patch_filters' do
    it 'applies several path patches in one call' do
      tight = Class.new(source) do
        patch_filters(
          'groups.count' => { required: true },
          'groups.memo' => { desc: 'Tightened memo' }
        )
      end

      expect(tight.filters[:groups].filters[:memo].desc).to eq 'Tightened memo'
      expect(tight.filters[:groups].filters[:count]).to_not be_default
      expect(tight.run(groups: { memo: 'z' }).errors.attribute_names.map(&:to_s))
        .to eq ['groups.count']
    end

    it 'reports every missing sub-path before any instance is configured' do
      expect do
        Class.new(source) do
          patch_filters(
            'groups.nope' => { required: true },
            'missing.top' => { required: true }
          )
        end
      end.to raise_error(ActiveInteraction::FilterPatchError) do |error|
        expect(error.missing_paths).to contain_exactly('groups.nope', 'missing.top')
        expect(error.message).to include('groups.nope', 'missing.top')
      end
    end

    it 'diagnoses the segment and available children' do
      expect do
        Class.new(source) { patch_filter 'groups.count.extra', required: true }
      end.to raise_error(ActiveInteraction::FilterPatchError, /count\.extra|available child filters/)
    end
  end

  describe '.import_filters with :patches' do
    it 'imports a patched copy without polluting the source' do
      source_class = source
      importer = Class.new(ActiveInteraction::Base) do
        import_filters source_class, patches: { 'groups.count' => { required: true } }

        def execute
          groups
        end
      end

      outcome = importer.run(groups: { memo: 'x' })
      expect(outcome.errors.attribute_names.map(&:to_s)).to eq ['groups.count']

      result = importer.run!(groups: { memo: 'x', count: 2 })
      expect(result[:count]).to eq 2
      expect(result[:memo]).to eq 'x'

      expect(importer.filters[:groups]).to_not equal source.filters[:groups]
      expect(source.run!(groups: { memo: 'x' })[:groups][:count]).to eq 0
    end

    it 'works with :only' do
      source_class = source
      importer = Class.new(ActiveInteraction::Base) do
        import_filters source_class, only: [:groups], patches: { 'groups.count' => { required: true } }
      end

      expect(importer.filters.keys).to eq [:groups]
      expect(importer.filters[:groups].filters.keys).to contain_exactly(:count, :memo)
    end

    it 'keeps the original shared-object import behaviour without :patches' do
      source_class = source
      importer = Class.new(ActiveInteraction::Base) { import_filters source_class }

      expect(importer.filters).to eql source.filters
    end
  end

  describe 'nested arrays with same-named fields' do
    %w[lines.*.count lines.0.count lines[].count].each do |path|
      it "patches #{path} only on the new definition" do
        tight = Class.new(source) { patch_filter path, required: true }

        invalid = tight.run(groups: { memo: 'm' }, lines: [{ label: 'a' }])
        expect(invalid.errors.attribute_names.map(&:to_s)).to include('lines[0].count')

        valid = tight.run!(groups: { memo: 'm' }, lines: [{ count: 7, label: 'a' }])
        expect(valid[:lines].first[:count]).to eq 7

        source_result = source.run!(groups: { memo: 'm' }, lines: [{ label: 'a' }])
        expect(source_result[:lines].first[:count]).to eq 1
      end
    end
  end

  describe 'callable defaults' do
    it 'does not evaluate dynamic defaults while copying or patching' do
      calls = 0
      dynamic_default = lambda {
        calls += 1
        'lazy-memo'
      }

      base = Class.new(ActiveInteraction::Base) do
        hash :groups, default: -> { {} } do
          integer :count, default: 0
          string :memo, default: dynamic_default
        end
      end

      expect(calls).to eq 0

      Class.new(base) { patch_filter 'groups.count', required: true }

      expect(calls).to eq 0

      outcome = Class.new(base) do
        patch_filter 'groups.count', required: true

        def execute
          groups
        end
      end.run(groups: { count: 3 })

      expect(outcome).to be_valid
      expect(outcome.result[:memo]).to eq 'lazy-memo'
      expect(calls).to eq 1
    end
  end
end
