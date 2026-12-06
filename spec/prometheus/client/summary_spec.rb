# encoding: UTF-8

require 'prometheus/client'
require 'prometheus/client/summary'
require 'examples/metric_example'

describe Prometheus::Client::Summary do
  # Reset the data store
  before do
    Prometheus::Client.config.data_store = Prometheus::Client::DataStores::Synchronized.new
  end

  let(:expected_labels) { [] }

  let(:summary) do
    Prometheus::Client::Summary.new(:bar,
                                    docstring: 'bar description',
                                    labels: expected_labels)
  end

  it_behaves_like Prometheus::Client::Metric

  describe '#initialization' do
    it 'raise error for `quantile` label' do
      expect do
        described_class.new(:bar, docstring: 'bar description', labels: [:quantile])
      end.to raise_error Prometheus::Client::LabelSetValidator::ReservedLabelError
    end
  end

  describe '#observe' do
    it 'records the given value' do
      expect do
        summary.observe(5)
      end.to change { summary.get }.
        from({ "count" => 0.0, "sum" => 0.0 }).
        to({ "count" => 1.0, "sum" => 5.0 })
    end

    it 'raise error for quantile labels' do
      expect do
        summary.observe(5, labels: { quantile: 1 })
      end.to raise_error Prometheus::Client::LabelSetValidator::InvalidLabelSetError
    end

    context "with a an expected label set" do
      let(:expected_labels) { [:test] }

      it 'observes a value for a given label set' do
        expect do
          expect do
            summary.observe(5, labels: { test: 'value' })
          end.to change { summary.get(labels: { test: 'value' })["count"] }
        end.to_not change { summary.get(labels: { test: 'other' })["count"] }
      end
    end
  end

  describe '#get' do
    let(:expected_labels) { [:foo] }

    before do
      summary.observe(3, labels: { foo: 'bar' })
      summary.observe(5.2, labels: { foo: 'bar' })
      summary.observe(13, labels: { foo: 'bar' })
      summary.observe(4, labels: { foo: 'bar' })
    end

    it 'returns a value which responds to #sum and #total' do
      expect(summary.get(labels: { foo: 'bar' })).
        to eql({ "count" => 4.0, "sum" => 25.2 })
    end
  end

  describe '#values' do
    let(:expected_labels) { [:status] }

    it 'returns a hash of all recorded summaries' do
      summary.observe(3, labels: { status: 'bar' })
      summary.observe(5, labels: { status: 'foo' })

      expect(summary.values).to eql(
        { status: 'bar' } => { "count" => 1.0, "sum" => 3.0 },
        { status: 'foo' } => { "count" => 1.0, "sum" => 5.0 },
      )
    end
  end

  describe '#init_label_set' do
    context "with labels" do
      let(:expected_labels) { [:status] }

      it 'initializes the metric for a given label set' do
        expect(summary.values).to eql({})

        summary.init_label_set(status: 'bar')
        summary.init_label_set(status: 'foo')

        expect(summary.values).to eql(
          { status: 'bar' } => { "count" => 0.0, "sum" => 0.0 },
          { status: 'foo' } => { "count" => 0.0, "sum" => 0.0 },
        )
      end

      it 'resets values that were already recorded' do
        summary.observe(5, labels: { status: 'bar' })

        summary.init_label_set(status: 'bar')

        expect(summary.get(labels: { status: 'bar' })).to eql(
          "count" => 0.0, "sum" => 0.0
        )
      end
    end

    context "without labels" do
      it 'automatically initializes the metric' do
        expect(summary.values).to eql(
          {} => { "count" => 0.0, "sum" => 0.0 },
        )
      end
    end
  end

  describe '#init_label_set_if_needed' do
    let(:expected_labels) { [:status] }

    it 'initializes unseen label sets to a consistent zero state' do
      expect(summary.init_label_set_if_needed(status: 'dry')).to eql({ status: 'dry' })

      expect(summary.values).to eql(
        { status: 'dry' } => { "count" => 0.0, "sum" => 0.0 },
      )
    end

    it 'keeps observed data when re-initialized by another program sharing the store' do
      summary.init_label_set_if_needed(status: 'run')
      summary.observe(3, labels: { status: 'run' })
      summary.observe(5, labels: { status: 'run' })

      expect(summary.init_label_set_if_needed(status: 'run')).to be_nil
      expect(summary.init_label_set_if_needed(status: 'dry')).to eql({ status: 'dry' })

      expect(summary.values).to eql(
        { status: 'run' } => { "count" => 2.0, "sum" => 8.0 },
        { status: 'dry' } => { "count" => 0.0, "sum" => 0.0 },
      )
    end

    it 'distinguishes fully initialized label sets from partially recorded ones' do
      # Observations without initialization only record the count and sum
      summary.observe(4, labels: { status: 'run' })

      expect(summary.init_label_set_if_needed(status: 'run')).to be_nil
      expect(summary.get(labels: { status: 'run' })).to eql(
        "count" => 1.0, "sum" => 4.0
      )
    end
  end
end
