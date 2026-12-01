require 'spec_helper'

RSpec.describe ActiveInteraction::CandidateSet do
  let(:integer_rule) { ActiveInteraction::Candidate.new(:integer, filter: ActiveInteraction::IntegerFilter.new(:ref)) }
  let(:string_rule) { ActiveInteraction::Candidate.new(:string, filter: ActiveInteraction::StringFilter.new(:ref)) }
  let(:set) { ActiveInteraction::CandidateSet.new([integer_rule, string_rule]) }

  describe 'canonical three-row dispatch' do
    def interpret(candidate_set, value, marker)
      decision = candidate_set.resolve(value, marker: marker)
      decision.ambiguous? ? 'ambiguous' : decision.value
    end

    it 'returns integer 7 for an explicit numeric row' do
      decision = set.resolve(7, marker: 'integer')

      expect(decision.status).to be :selected
      expect(decision.role).to be :integer
      expect(decision.source).to be :explicit
      expect(decision.value).to eql 7
      expect(decision.value).to be_a Integer
    end

    it 'reports both interpretations for an unmarked leading-zero string' do
      decision = set.resolve('007')

      expect(decision.status).to be :ambiguous
      expect(decision.source).to be :shape
      expect(decision.candidate_roles).to eql %i[integer string]
      expect(decision.trials.map(&:accepted?)).to eql [true, true]
    end

    it 'keeps an explicitly textual row as the original string' do
      decision = set.resolve('007', marker: 'string')

      expect(decision.status).to be :selected
      expect(decision.role).to be :string
      expect(decision.value).to eql '007'
      expect(decision.value).to be_a String
    end

    it 'produces the decisive [7, ambiguous, 007] observation' do
      result = [
        interpret(set, 7, 'integer'),
        interpret(set, '007', nil),
        interpret(set, '007', 'string')
      ]

      expect(result).to eql [7, 'ambiguous', '007']
    end
  end

  describe 'resolution rules' do
    it 'attributes an explicit failing row to its declared rule without fallback' do
      decision = set.resolve('abc', marker: 'integer')

      expect(decision.status).to be :invalid
      expect(decision.role).to be :integer
      expect(decision.source).to be :explicit
      expect(decision.source_error.type).to be :invalid_type
      expect(decision.source_error.filter.class.slug).to be :integer
      # The string rule would accept 'abc'; it must not rescue the explicit choice.
      expect(decision.trials.size).to be 1
    end

    it 'reports a conflict when the marker names a role the set does not have' do
      decision = set.resolve(7, marker: 'old-code')

      expect(decision.status).to be :conflict
      expect(decision.issue_type).to be :candidate_role_conflict
      expect(decision.issue_options[:candidate_roles]).to eql %i[integer string]
    end

    it 'auto-selects the only rule that accepts an unmarked value' do
      decision = set.resolve(7)

      expect(decision.status).to be :selected
      expect(decision.role).to be :integer
      expect(decision.source).to be :shape
      expect(decision.value).to eql 7
    end

    it 'uses a group default for unmarked rows and lets a row marker override it' do
      grouped = described_class.new(
        [
          ActiveInteraction::Candidate.new(:numeric) { integer },
          ActiveInteraction::Candidate.new(:text) { string }
        ],
        default_role: :text
      )

      defaulted = grouped.resolve('007')
      expect(defaulted.status).to be :selected
      expect(defaulted.role).to be :text
      expect(defaulted.source).to be :group_default
      expect(defaulted.value).to eql '007'

      overridden = grouped.resolve('007', marker: :numeric)
      expect(overridden.role).to be :numeric
      expect(overridden.source).to be :explicit
      expect(overridden.value).to eql 7
    end

    it 'supports arbitrary custom filter instances and ordered definition' do
      custom = Class.new(ActiveInteraction::Filter) do
        register :custom_code

        private

        def matches?(value)
          value.is_a?(String) && value.start_with?('OLD-')
        end
      end
      custom_filter = custom.new(:code)
      custom_set = described_class.new([
        ActiveInteraction::Candidate.new(:custom, filter: custom_filter, tags: [:old])
      ])

      decision = custom_set.resolve('OLD-7')
      expect(decision.role).to be :custom
      expect(decision.value).to eql 'OLD-7'
      expect(decision.status).to be :selected
      expect(custom_set.role_names).to eql [:custom]

      tagged = custom_set.resolve('OLD-7', marker: :old)
      expect(tagged.role).to be :custom
      expect(tagged.source).to be :explicit
    end
  end

  describe ActiveInteraction::BatchReview do
    let(:review) { set.review([{ role: 'integer', value: 7 }, '007', { role: 'string', value: '007' }]) }

    it 'records the selected rule and selection source per item' do
      expect(review.decisions.map(&:status)).to eql %i[selected ambiguous selected]
      expect(review.decisions.map(&:role)).to eql [:integer, nil, :string]
      expect(review.decisions.map(&:source)).to eql %i[explicit shape explicit]
      expect(review.values).to eql [7, '007', '007']
    end

    it 'reports confirmable indexes and adjacent runs' do
      expect(review.confirmable_indexes).to eql [0, 2]
      expect(review.confirmable_runs).to eql [
        { start: 0, end: 0, indexes: [0] },
        { start: 2, end: 2, indexes: [2] }
      ]
      expect(review.adjacent_status(1)).to eql(previous: :selected, next: :selected)
    end

    it 'keeps definition order and error positions across re-trials' do
      first = set.review(['007', 7, '007'])
      second = set.review(['007', 7, '007'])

      expect(first.decisions.map(&:index)).to eql [0, 1, 2]
      expect(first.decisions.map(&:status)).to eql(second.decisions.map(&:status))
      expect(first.as_json[:items].size).to be 3
    end

    it 'does not mutate the input array while trialing candidates' do
      input = ['007', 7]
      frozen_copy = input.dup

      set.review(input)

      expect(input).to eql frozen_copy
    end
  end
end

RSpec.describe 'candidate array filter end to end' do
  let(:order_class) do
    Class.new(TestInteraction) do
      array :refs, marker: :kind, value: :code do
        candidate :numeric, tags: %w[integer new] do
          integer
        end
        candidate :text, tags: %w[string old] do
          string
        end
      end

      def execute
        refs
      end
    end
  end

  it 'dispatches the three business rows and locates the ambiguous row' do
    outcome = order_class.run(refs: [
      { kind: 'numeric', code: 7 },
      { code: '007' },
      { kind: 'text', code: '007' }
    ])

    expect(outcome.valid?).to be false
    expect(outcome.errors.attribute_names).to eql [:'refs[1]']

    detail = outcome.errors.details[:'refs[1]'].first
    expect(detail[:error]).to be :ambiguous_candidates
    expect(detail[:source]).to be :shape
    expect(detail[:index]).to be 1
    expect(detail[:candidate_roles]).to eql [:numeric, :text]
    expect(outcome.errors.full_messages).to eql ['Refs[1] is ambiguous between numeric, text']

    expect(outcome.refs).to be_a ActiveInteraction::CandidateArray
    expect(outcome.refs.to_a).to eql [7, '007', '007']
    expect(outcome.refs.map(&:class)).to eql [Integer, String, String]
    expect(outcome.refs.review.decisions.map(&:status)).to eql %i[selected ambiguous selected]
  end

  it 'returns converted business values when every row is explicitly marked' do
    outcome = order_class.run(refs: [
      { kind: 'numeric', code: 7 },
      { kind: 'text', code: '007' },
      { kind: 'text', code: '007' }
    ])

    expect(outcome.valid?).to be true
    expect(outcome.result).to eql [7, '007', '007']
    expect(outcome.result.map(&:class)).to eql [Integer, String, String]
    expect(outcome.refs.review.decisions.map(&:source)).to all be :explicit
  end

  it 'reports an explicit wrong value against its declared rule and position' do
    outcome = order_class.run(refs: [
      { kind: 'numeric', code: 'not-a-number' },
      { kind: 'text', code: 'ok' }
    ])

    expect(outcome.valid?).to be false
    expect(outcome.errors.attribute_names).to eql [:'refs[0]']

    detail = outcome.errors.details[:'refs[0]'].first
    expect(detail[:error]).to be :invalid_type
    expect(detail[:role]).to be :numeric
    expect(detail[:source]).to be :explicit
    expect(detail[:index]).to be 0
    expect(outcome.errors.full_messages.first).to eql 'Refs[0] is not a valid integer'
  end

  it 'supports multiple bare block filters with candidates: true using slugs as roles' do
    klass = Class.new(TestInteraction) do
      array :refs, candidates: true do
        integer
        string
      end

      def execute
        refs
      end
    end

    outcome = klass.run(refs: [7, '007', ActiveInteraction::CandidateTagged.new('007', :string)])

    expect(outcome.refs.review.decisions.map(&:status)).to eql %i[selected ambiguous selected]
    expect(outcome.refs.review.decisions[0].role).to be :integer
    expect(outcome.refs.review.decisions[2].source).to be :explicit
  end

  it 'keeps the historical single-filter array behavior strict' do
    expect do
      Class.new(TestInteraction) do
        array :refs do
          integer
          string
        end
      end
    end.to raise_error ActiveInteraction::InvalidFilterError, 'multiple filters in array block'
  end

  it 'scopes a default type to each nested group and lets row markers win' do
    klass = Class.new(TestInteraction) do
      hash :document do
        array :new_codes, default_role: :numeric, marker: :kind, value: :code do
          candidate :numeric do
            integer
          end
          candidate :text do
            string
          end
        end

        array :old_codes, default_role: :text, marker: :kind, value: :code do
          candidate :numeric do
            integer
          end
          candidate :text do
            string
          end
        end
      end

      def execute
        document
      end
    end

    outcome = klass.run(document: {
      new_codes: [{ code: '7' }, { kind: 'text', code: '007' }],
      old_codes: [{ code: '007' }, { kind: 'numeric', code: 9 }]
    })

    expect(outcome.valid?).to be true
    expect(outcome.result[:new_codes]).to eql [7, '007']
    expect(outcome.result[:old_codes]).to eql ['007', 9]

    new_review = outcome.document[:new_codes].review
    old_review = outcome.document[:old_codes].review
    expect(new_review.decisions.map(&:source)).to eql %i[group_default explicit]
    expect(old_review.decisions.map(&:source)).to eql %i[group_default explicit]
    expect(new_review.decisions.map(&:role)).to eql [:numeric, :text]
    expect(old_review.decisions.map(&:role)).to eql [:text, :numeric]
  end

  it 'traces nested candidate errors to the business sub-row path' do
    klass = Class.new(TestInteraction) do
      hash :document do
        array :lines, marker: :kind, value: :code do
          candidate :numeric do
            integer
          end
          candidate :text do
            string
          end
        end
      end

      def execute
        document
      end
    end

    outcome = klass.run(document: { lines: [{ kind: 'numeric', code: 'bad' }] })

    expect(outcome.valid?).to be false
    expect(outcome.errors.attribute_names).to include(:'document.lines[0]')
    detail = outcome.errors.details[:'document.lines[0]'].first
    expect(detail[:role]).to be :numeric
    expect(detail[:index]).to be 0
  end
end

RSpec.describe 'candidate role propagation to child actions' do
  let(:parent) do
    Class.new(TestInteraction) do
      array :refs, marker: :kind, value: :code do
        candidate :numeric do
          integer
        end
        candidate :text do
          string
        end
      end

      def execute
        refs.review.decisions.map(&:tagged)
      end
    end
  end

  let(:text_only_child) do
    Class.new(TestInteraction) do
      array :refs, marker: :kind, value: :code do
        candidate :text do
          string
        end
      end

      def execute
        refs
      end
    end
  end

  it 'preserves and re-validates the selected role in a matching child' do
    parent_outcome = parent.run(refs: [
      { kind: 'numeric', code: 7 },
      { kind: 'text', code: '007' }
    ])
    expect(parent_outcome.valid?).to be true

    tagged = parent_outcome.result
    expect(tagged.map(&:role)).to eql %i[numeric text]

    child = text_only_child.run(refs: tagged)
    expect(child.valid?).to be false
    detail = child.errors.details[:'refs[0]'].first
    expect(detail[:error]).to be :candidate_role_conflict
    expect(detail[:role]).to be :numeric
    expect(child.refs[0]).to eql 7
    expect(child.refs[0]).to be_a Integer
  end

  it 'gives a plain integer an explicit text-group conflict without stringifying' do
    child = text_only_child.run(refs: [7, '007'])

    expect(child.valid?).to be false
    detail = child.errors.details[:'refs[0]'].first
    expect(detail[:error]).to be :invalid_type
    expect(child.errors.full_messages.first).to eql 'Refs[0] is not a valid string'
    expect(child.refs[0]).to eql 7
    expect(child.refs[0]).to be_a Integer
  end
end

RSpec.describe ActiveInteraction::Filter::Error do
  it 'keeps the historical positional fields and gains source metadata' do
    filter = ActiveInteraction::IntegerFilter.new(:ref)
    error = described_class.new(filter, :invalid_type)

    expect(error.filter).to be filter
    expect(error.name).to be :ref
    expect(error.type).to be :invalid_type
    expect(error.options[:type]).to eql 'integer'
    expect(error.source).to be_nil

    sourced = described_class.new(filter, :invalid_type, name: :'refs[1]', source: :explicit, role: :numeric)
    expect(sourced.name).to be :'refs[1]'
    expect(sourced.type).to be :invalid_type
    expect(sourced.source).to be :explicit
    expect(sourced.options[:role]).to be :numeric
  end
end
