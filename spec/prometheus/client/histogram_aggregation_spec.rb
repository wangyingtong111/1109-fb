# encoding: UTF-8

require 'prometheus/client'
require 'prometheus/client/histogram'
require 'prometheus/client/histogram_aggregation'

describe Prometheus::Client::HistogramAggregation do
  before do
    Prometheus::Client.config.data_store = Prometheus::Client::DataStores::Synchronized.new
  end

  let(:process_a) do
    Prometheus::Client::Histogram.new(
      :latency,
      docstring: 'latency',
      buckets: [1, 5],
      aggregation_member_id: 'process-a',
      aggregation_version: 'v1'
    )
  end

  let(:process_b) do
    Prometheus::Client::Histogram.new(
      :latency,
      docstring: 'latency',
      buckets: [2, 5],
      aggregation_member_id: 'process-b',
      aggregation_version: 'v2'
    )
  end

  # A records one small observation (0.5), B records one small observation
  # (1.5): each lands in its own lowest finite bucket.
  let(:aggregation) do
    process_a.observe(0.5)
    process_b.observe(1.5)

    described_class.from_histograms([process_a, process_b])
  end

  describe 'the mixed-layout fleet' do
    it 'only treats the shared upper bound as a common boundary' do
      expect(aggregation.common_buckets).to eql([5.0])
    end

    it 'keeps the two exclusive boundaries attributed to their owners' do
      expect(aggregation.exclusive_buckets).to eql(
        1.0 => ['process-a'],
        2.0 => ['process-b']
      )
    end

    it 'reports a real cumulative total on the shared boundary and +Inf' do
      expect(aggregation.get).to eql(
        '5' => 2.0,
        '+Inf' => 2.0,
        'sum' => 2.0
      )
    end

    it 'never presents exclusive boundaries as fleet-wide results' do
      merged = aggregation.get

      expect(merged).not_to have_key('1')
      expect(merged).not_to have_key('2')
    end

    it 'keeps each process bucket view available as it was recorded' do
      expect(aggregation.member_view('process-a')).to eql(
        '1' => 1.0, '5' => 1.0, '+Inf' => 1.0, 'sum' => 0.5
      )
      expect(aggregation.member_view('process-b')).to eql(
        '2' => 1.0, '5' => 1.0, '+Inf' => 1.0, 'sum' => 1.5
      )
    end

    it 'exposes every view with the actual layout and version behind it' do
      expect(aggregation.member_schemas).to eql(
        'process-a' => { buckets: [1.0, 5.0], version: 'v1' },
        'process-b' => { buckets: [2.0, 5.0], version: 'v2' }
      )
      expect(aggregation.member_view.keys).to contain_exactly('process-a', 'process-b')
    end

    it 'marks in the rollout which boundaries are not yet comparable' do
      expect(aggregation.rollout).to eql(
        1.0 => { members: ['process-a'], common: false },
        2.0 => { members: ['process-b'], common: false },
        5.0 => { members: ['process-a', 'process-b'], common: true }
      )
    end
  end

  describe '#get parity with Histogram#get' do
    it 'returns the original buckets, counts and sum when all members match' do
      first = Prometheus::Client::Histogram.new(:h, docstring: 'h', buckets: [2.5, 5, 10])
      second = Prometheus::Client::Histogram.new(:h, docstring: 'h', buckets: [2.5, 5, 10])
      first.observe(3)
      second.observe(5.2)

      merged = described_class.new
      merged.register(id: 'a', buckets: first.buckets, snapshot: first.get)
      merged.register(id: 'b', buckets: second.buckets, snapshot: second.get)

      reference = Prometheus::Client::Histogram.new(:h, docstring: 'h', buckets: [2.5, 5, 10])
      reference.observe(3)
      reference.observe(5.2)

      expect(merged.get).to eql(reference.get)
      expect(merged.get).to eql(
        '2.5' => 0.0, '5' => 1.0, '10' => 2.0, '+Inf' => 2.0, 'sum' => 8.2
      )
    end
  end

  describe '#unrecognized_members' do
    it 'points unknown layouts at the active version instead of guessing buckets' do
      aggregation = described_class.new(known_buckets: [2.0, 5.0])
      aggregation.register(id: 'old', buckets: [1, 5], version: 'v1',
                           snapshot: { '1' => 1, '5' => 1, '+Inf' => 1, 'sum' => 0.5 })
      aggregation.register(id: 'new', buckets: [2, 5], version: 'v2',
                           snapshot: { '2' => 1, '5' => 1, '+Inf' => 1, 'sum' => 1.5 })

      expect(aggregation.unrecognized_members).to eql(
        [{ id: 'old', version: 'v1', buckets: [1.0, 5.0] }]
      )
    end

    it 'accepts every declared layout when no known layout is configured' do
      expect(aggregation.unrecognized_members).to eql([])
    end
  end

  describe 'rollout progress' do
    it 're-gains a common upper bound once every active member records it' do
      rollout = described_class.new

      rollout.register(id: 'a', buckets: [1, 5], version: 'v1',
                       snapshot: { '1' => 1, '5' => 1, '+Inf' => 1, 'sum' => 0.5 })
      expect(rollout.common_buckets).to eql([1.0, 5.0])

      rollout.register(id: 'b', buckets: [2, 5], version: 'v2',
                       snapshot: { '2' => 1, '5' => 1, '+Inf' => 1, 'sum' => 1.5 })
      expect(rollout.common_buckets).to eql([5.0])

      rollout.register(id: 'c', buckets: [2, 5], version: 'v2',
                       snapshot: { '2' => 0, '5' => 0, '+Inf' => 0, 'sum' => 0 })
      expect(rollout.common_buckets).to eql([5.0])

      # Old process migrates to the new layout; the 2 boundary becomes common.
      rollout.register(id: 'a', buckets: [2, 5], version: 'v2',
                       snapshot: { '2' => 1, '5' => 1, '+Inf' => 1, 'sum' => 0.5 })
      expect(rollout.common_buckets).to eql([2.0, 5.0])
      expect(rollout.rollout[2.0]).to eql(members: ['a', 'b', 'c'], common: true)
    end

    it 'keeps the registered real sum after the member migrates layouts' do
      rollout = described_class.new
      rollout.register(id: 'a', buckets: [1, 5], version: 'v1',
                       snapshot: { '1' => 1, '5' => 1, '+Inf' => 1, 'sum' => 0.5 })
      rollout.register(id: 'b', buckets: [2, 5], version: 'v2',
                       snapshot: { '2' => 1, '5' => 1, '+Inf' => 1, 'sum' => 1.5 })

      expect(rollout.get['sum']).to eql(2.0)

      rollout.register(id: 'a', buckets: [2, 5], version: 'v2',
                       snapshot: { '2' => 1, '5' => 1, '+Inf' => 1, 'sum' => 0.5 })

      expect(rollout.get['sum']).to eql(2.0)
      expect(rollout.common_buckets).to eql([2.0, 5.0])
    end
  end

  describe '#remove' do
    it 'drops a member and recomputes the comparable boundaries' do
      expect { aggregation.remove('process-a') }
        .to change(aggregation, :member_ids).to(['process-b'])

      expect(aggregation.common_buckets).to eql([2.0, 5.0])
    end

    it 'raises for an unknown member id' do
      expect { aggregation.remove('nope') }
        .to raise_error(Prometheus::Client::HistogramAggregation::UnknownMemberError)
      expect { aggregation.member_view('nope') }
        .to raise_error(Prometheus::Client::HistogramAggregation::UnknownMemberError)
    end
  end

  describe '#to_text' do
    it 'exports merged common lines plus attributed exclusive lines' do
      lines = aggregation.to_text(
        :latency,
        base_labels: { service: 'api' }
      )

      expect(lines).to include(
        'latency_bucket{service="api",le="5"} 2.0',
        'latency_bucket{service="api",le="+Inf"} 2.0',
        'latency_sum{service="api"} 2.0',
        'latency_count{service="api"} 2.0',
        'latency_bucket{service="api",le="1",source_member="process-a",schema_version="v1"} 1.0',
        'latency_bucket{service="api",le="2",source_member="process-b",schema_version="v2"} 1.0'
      )
    end

    it 'omits labels when no base labels and no versions are given' do
      plain = described_class.new
      plain.register(id: 'a', buckets: [5],
                     snapshot: { '5' => 1, '+Inf' => 1, 'sum' => 1 })

      expect(plain.to_text(:latency)).to include(
        'latency_bucket{le="5"} 1.0',
        'latency_sum 1.0',
        'latency_count 1.0'
      )
    end
  end

  describe '.from_histograms' do
    it 'uses the histogram member id, version and current get snapshot' do
      expect(aggregation.member_ids).to contain_exactly('process-a', 'process-b')
      expect(aggregation.member_schemas['process-a'][:version]).to eql('v1')
      expect(aggregation.member_view('process-b')['sum']).to eql(1.5)
    end
  end
end
