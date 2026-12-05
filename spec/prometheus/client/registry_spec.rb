# encoding: UTF-8

require 'thread'
require 'prometheus/client/registry'

describe Prometheus::Client::Registry do
  let(:registry) { Prometheus::Client::Registry.new }

  describe '.new' do
    it 'returns a new registry instance' do
      expect(registry).to be_a(Prometheus::Client::Registry)
    end
  end

  describe '#register' do
    it 'registers a new metric container and returns it' do
      metric = double(name: :test)

      expect(registry.register(metric)).to eql(metric)
    end

    it 'raises an exception if a metric name gets registered twice' do
      metric = double(name: :test)

      registry.register(metric)

      expect do
        registry.register(metric)
      end.to raise_exception described_class::AlreadyRegisteredError
    end

    it 'is thread safe' do
      mutex = Mutex.new
      containers = []

      Array.new(5) do
        Thread.new do
          result = begin
            registry.register(double(name: :test))
          rescue Prometheus::Client::Registry::AlreadyRegisteredError
            nil
          end
          mutex.synchronize { containers << result }
        end
      end.each(&:join)

      expect(containers.compact.size).to eql(1)
    end
  end

  describe '#unregister' do
    it 'unregister a registered metric' do
      registry.register(double(name: :test))
      registry.unregister(:test)
      expect(registry.exist?(:test)).to eql(false)
    end

    it "doesn't raise when unregistering a not registered metrics" do
      expect do
        registry.unregister(:test)
      end.not_to raise_error
    end
  end

  describe '#counter' do
    it 'registers a new counter metric container and returns the counter' do
      metric = registry.counter(:test, docstring: 'test docstring')

      expect(metric).to be_a(Prometheus::Client::Counter)
    end
  end

  describe '#gauge' do
    it 'registers a new gauge metric container and returns the gauge' do
      metric = registry.gauge(:test, docstring: 'test docstring')

      expect(metric).to be_a(Prometheus::Client::Gauge)
    end
  end

  describe '#summary' do
    it 'registers a new summary metric container and returns the summary' do
      metric = registry.summary(:test, docstring: 'test docstring')

      expect(metric).to be_a(Prometheus::Client::Summary)
    end
  end

  describe '#histogram' do
    it 'registers a new histogram metric container and returns the histogram' do
      metric = registry.histogram(:test, docstring: 'test docstring')

      expect(metric).to be_a(Prometheus::Client::Histogram)
    end
  end

  describe '#exist?' do
    it 'returns true if a metric name has been registered' do
      registry.register(double(name: :test))

      expect(registry.exist?(:test)).to eql(true)
    end

    it 'returns false if a metric name has not been registered yet' do
      expect(registry.exist?(:test)).to eql(false)
    end
  end

  describe '#get' do
    it 'returns a previously registered metric container' do
      registry.register(double(name: :test))

      expect(registry.get(:test)).to be
    end

    it 'returns nil if the metric has not been registered yet' do
      expect(registry.get(:test)).to eql(nil)
    end
  end

  describe '#snapshot' do
    it 'returns a fixed view of the metric list and values' do
      a = registry.counter(:a, docstring: 'a')
      b = registry.counter(:b, docstring: 'b')
      a.increment(by: 1)
      b.increment(by: 2)

      snapshot = registry.snapshot

      b.increment(by: 3)
      registry.counter(:c, docstring: 'c')

      expect(snapshot.scrape_id).to eql(registry.snapshot.scrape_id - 1)
      expect(snapshot.metric_names).to eql([:a, :b])
      expect(snapshot.metric(:a).values).to eql({} => 1.0)
      expect(snapshot.metric(:b).values).to eql({} => 2.0)
      expect(snapshot.metric(:c)).to eql(nil)
    end

    it 'includes updates and registrations in a later snapshot' do
      registry.counter(:a, docstring: 'a')
      registry.counter(:b, docstring: 'b').increment(by: 2)

      registry.snapshot

      registry.get(:b).increment(by: 3)
      registry.counter(:c, docstring: 'c').increment(by: 4)

      snapshot = registry.snapshot

      expect(snapshot.metric_names).to eql([:a, :b, :c])
      expect(snapshot.metric(:b).values).to eql({} => 5.0)
      expect(snapshot.metric(:c).values).to eql({} => 4.0)
    end

    it 'returns the same fixed view when asked for a snapshot again' do
      registry.counter(:a, docstring: 'a').increment(by: 1)

      snapshot = registry.snapshot
      registry.get(:a).increment(by: 1)

      expect(snapshot.snapshot).to eql(snapshot)
      expect(snapshot.scrape_id).to be_a(Integer)
      expect(snapshot.metrics).to be_frozen
    end
  end
end
