# frozen_string_literal: true

RSpec.describe Dry::Monitor::SQL::Logger, "switching notification sources" do
  subject(:logger) do
    described_class.new(Dry::Monitor::Logger.new(log_file_path))
  end

  let(:log_file_path) { SPEC_ROOT.join("test_logs/sql_bindings.log") }
  let(:log_file_content) { File.read(log_file_path) }

  let(:source_a) { LocalNotifications.new(:source_a) }
  let(:source_b) { LocalNotifications.new(:source_b) }

  let(:query) { "SELECT id, name FROM users" }

  def notify(source, name: "users", time: 12, query: self.query)
    source.instrument(:sql, time: time, name: name, query: query)
  end

  before { File.open(log_file_path, "w").close }

  describe "double attachment to the same source" do
    it "registers a single listener and writes a single log line" do
      first_binding = logger.subscribe(source_a)
      second_binding = logger.subscribe(source_a)

      expect(second_binding).to be(first_binding)
      expect(source_a.listener_count(:sql)).to be(1)

      notify(source_a)

      expect(logger.records.size).to be(1)
      expect(log_file_content.lines.size).to be(1)
      expect(logger.records.first.binding).to be(first_binding)
    end
  end

  describe "a registration attempt that fails" do
    it "keeps the previous source active and ignores the notification delivered during the attempt" do
      active_binding = logger.subscribe(source_a)

      source_b.fail_next_registration(:sql) do |callback|
        callback.call(time: 34, name: "users", query: query)
      end

      expect { logger.subscribe(source_b) }.to raise_error(LocalNotifications::RegistrationError)

      failed_binding = logger.bindings.last
      expect(failed_binding.state).to be(:failed)
      expect(logger.current_binding).to be(active_binding)
      expect(logger.subscribed?(source_a)).to be(true)
      expect(logger.subscribed?(source_b)).to be(false)

      expect(logger.records).to be_empty
      expect(log_file_content).to be_empty

      notify(source_a, time: 56)

      expect(logger.records.map(&:time)).to eql([56])
      expect(logger.records.first.binding).to be(active_binding)
    end
  end

  describe "switching to a new source" do
    it "attributes a delayed callback from the old binding to nothing and logs only the active binding" do
      binding_a = logger.subscribe(source_a)
      binding_b = logger.subscribe(source_b)

      expect(binding_b).not_to be(binding_a)
      expect(logger.current_binding).to be(binding_b)
      expect(logger.subscribed?(source_b)).to be(true)

      source_a.enqueue(:sql, time: 78, name: "users", query: query)
      notify(source_b, time: 90)
      source_a.deliver_pending(:sql)

      expect(logger.records.size).to be(1)
      record = logger.records.first
      expect(record.time).to be(90)
      expect(record.binding).to be(binding_b)
      expect(record.source).to be(:source_b)
      expect(record.binding_label).to eql(binding_b.label)
      expect(log_file_content).to include('Loaded "users" in 90ms')
      expect(log_file_content).not_to include("78ms")
    end
  end

  describe "closing the current binding and reattaching" do
    it "ignores a stale callback from the old binding and keeps the new one even for identical SQL text" do
      old_binding = logger.subscribe(source_a)
      logger.unsubscribe

      expect(logger.current_binding).to be_nil
      expect(source_a.listener_count(:sql)).to be(0)

      new_binding = logger.subscribe(source_a)

      expect(new_binding).not_to be(old_binding)
      expect(new_binding.number).to be > old_binding.number
      expect(logger.current_binding).to be(new_binding)

      old_binding.callback.call(time: 11, name: "users", query: query)
      notify(source_a, time: 11, name: "users", query: query)

      expect(logger.records.size).to be(1)
      expect(logger.records.first.binding).to be(new_binding)
      expect(log_file_content.lines.size).to be(1)
    end
  end

  describe "independent subscribers on the same sources" do
    it "preserves their lifecycle across logger switches and detachments" do
      control = ControlLogger.new
      control.attach(source_a)
      control.attach(source_b)

      logger.subscribe(source_a)
      notify(source_a, time: 1)
      logger.subscribe(source_b)

      notify(source_b, time: 2)

      logger.unsubscribe
      notify(source_b, time: 3)

      expect(control.events).to eql(
        [
          [:source_a, 1],
          [:source_b, 2],
          [:source_b, 3]
        ]
      )

      expect(source_b.listener_count(:sql)).to be(1)
      expect(logger.records.map(&:time)).to eql([1, 2])
      expect(logger.records.map(&:source)).to eql(%i[source_a source_b])
    end
  end

  # A local stand-in for Dry::Monitor::Notifications that gives the spec full
  # control over registration, detachment and the order of callback delivery.
  class LocalNotifications
    RegistrationError = Class.new(StandardError)

    attr_reader :id

    def initialize(id)
      @id = id
      @listeners = Hash.new { |hash, key| hash[key] = [] }
      @pending = Hash.new { |hash, key| hash[key] = [] }
      @failure = nil
    end

    def subscribe(event_id, &callback)
      if @failure && @failure.event_id == event_id
        failure = @failure
        @failure = nil
        failure.before_raise.call(callback)
        raise RegistrationError, "subscription to #{event_id.inspect} on #{@id.inspect} failed"
      end

      @listeners[event_id] << callback
      self
    end

    def unsubscribe(callback)
      @listeners.each_key { |event_id| @listeners[event_id].delete(callback) }
      self
    end

    def instrument(event_id, payload = {})
      @listeners[event_id].each do |callback|
        callback.call(payload)
      end
      payload
    end

    # Holds a notification back so the spec can deliver it later.
    def enqueue(event_id, payload)
      @pending[event_id] << payload
      self
    end

    def deliver_pending(event_id)
      @pending.delete(event_id).each do |payload|
        instrument(event_id, payload)
      end
      self
    end

    # Schedules a synchronous notification during the next registration, after
    # which the registration is reported as failed.
    def fail_next_registration(event_id, &block)
      @failure = Failure.new(event_id, block)
      self
    end

    def listener_count(event_id)
      @listeners[event_id].size
    end

    Failure = Struct.new(:event_id, :before_raise)
  end

  # Subscribes to both sources directly, the way an external component would,
  # and keeps receiving events regardless of the SQL logger's own bindings.
  class ControlLogger
    attr_reader :events

    def initialize
      @events = []
    end

    def attach(notifications)
      notifications.subscribe(:sql) do |payload|
        @events << [notifications.id, payload.fetch(:time)]
      end
      self
    end
  end
end
