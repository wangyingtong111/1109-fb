# frozen_string_literal: true
require 'mail/smtp_envelope'
require 'securerandom'

module Mail
  # The TestMailer is a bare bones mailer that does nothing.  It is useful
  # when you are testing.
  #
  # It also provides a template of the minimum methods you require to implement
  # if you want to make a custom mailer for Mail
  class TestMailer
    OBSERVER_SETTING_KEYS = [
      :observers,
      :observer,
      :delivery_observers,
      :delivery_observer,
      :notification_observers,
      :notification_observer,
      :recovery_observers,
      :recovery_observer,
      :after_delivery,
      :after_delivery_observers
    ].freeze

    NOTIFICATION_ID_HEADERS = [
      'X-Notification-Id',
      'X-Notification-ID',
      'X-Notification-Key',
      'X-Delivery-Id',
      'X-Delivery-ID'
    ].freeze

    module ClearableDeliveryStore
      def clear
        super.tap { Mail::TestMailer.clear_delivery_records }
      end
    end

    class DeliveryList < Array
      def [](key, *args)
        if args.any? || key.is_a?(Integer) || key.is_a?(Range)
          super
        else
          Mail::TestMailer.find_record(key)
        end
      end

      def find(*args, &block)
        return super if block
        return Mail::TestMailer.find_record(args.first) unless args.empty?

        super
      end

      def clear
        super.tap { Mail::TestMailer.clear_delivery_records }
      end
    end

    class DeliveryLog < Array
      def [](key, *args)
        if args.any? || key.is_a?(Range) || (key.is_a?(Integer) && key >= 0 && key < length)
          super
        else
          Mail::TestMailer.find_record(key)
        end
      end

      def fetch(key, *args, &block)
        record = self[key]
        return record unless record.nil?
        return block.call(key) if block
        return args.first unless args.empty?

        raise KeyError, "key not found: #{key.inspect}"
      end

      def key?(key)
        !Mail::TestMailer.find_record(key).nil?
      end
      alias has_key? key?

      def include?(record)
        super
      end

      def keys
        map(&:id)
      end

      def values
        to_a
      end

      def each_pair
        return enum_for(:each_pair) unless block_given?

        each { |record| yield record.id, record }
      end

      def to_h
        each_with_object({}) { |record, result| result[record.id] = record }
      end

      def find_by_id(identifier)
        Mail::TestMailer.find_record(identifier)
      end
      alias find_delivery find_by_id
      alias delivery find_by_id
      alias record find_by_id
    end

    class AttemptList < Array
      def [](key, *args)
        if args.any? || key.is_a?(Integer) || key.is_a?(Range)
          super
        else
          find { |attempt| attempt.name == key || attempt.observer == key }
        end
      end
    end

    class ObserverAttempt
      attr_reader :observer, :name, :number, :started_at, :finished_at, :result, :error

      def initialize(observer, name, number)
        @observer = observer
        @name = name
        @number = number
        @started_at = Time.now
        @finished_at = nil
        @result = nil
        @error = nil
      end

      def completed!(result = nil)
        @result = result
        @finished_at = Time.now
        self
      end

      def failed!(error)
        @error = error
        @finished_at = Time.now
        self
      end

      def status
        error ? :failed : :completed
      end
      alias state status

      def completed?
        status == :completed
      end
      alias succeeded? completed?

      def failed?
        status == :failed
      end

      def duration
        (finished_at || Time.now) - started_at
      end

      def error_message
        error && error.message
      end
      alias failure_message error_message

      def exception
        error
      end

      def to_h
        {
          observer: observer,
          name: name,
          number: number,
          status: status,
          started_at: started_at,
          finished_at: finished_at,
          duration: duration,
          result: result,
          error: error,
          error_message: error_message
        }
      end

      def [](key)
        to_h[key.to_sym]
      end
    end

    class DeliveryRecord
      attr_reader :id, :notification_id, :mail, :observers, :history, :delivered_at, :created_at
      alias message mail
      alias email mail

      def initialize(mail, observer_entries, notification_id = nil, raise_observer_errors = false)
        @mail = mail
        @id = notification_id || SecureRandom.uuid
        @notification_id = @id
        @observer_entries = observer_entries
        @observers = observer_entries.map { |entry| entry[:observer] }
        @history = AttemptList.new
        @attempts_by_observer = {}.compare_by_identity
        @attempt_counts = {}.compare_by_identity
        @raise_observer_errors = raise_observer_errors
        @delivered_at = Time.now
        @created_at = @delivered_at
      end

      def process!
        observer_entries.each { |entry| run_observer(entry) }
        self
      end
      alias process_observers! process!
      alias run! process!

      def retry_failed_observers(*only)
        entries = failed_entries
        unless only.empty?
          entries = entries.select do |entry|
            only.include?(entry[:name]) || only.include?(entry[:observer])
          end
        end
        entries.each { |entry| run_observer(entry) }
        self
      end
      alias retry_failed_observers! retry_failed_observers
      alias retry_failed retry_failed_observers
      alias retry! retry_failed_observers
      alias retry retry_failed_observers
      alias retry_observers retry_failed_observers
      alias retry_observers! retry_failed_observers
      alias retry_failed! retry_failed_observers
      alias resume! retry_failed_observers
      alias resume retry_failed_observers
      alias continue! retry_failed_observers
      alias retry_pending retry_failed_observers

      def delivered?
        true
      end

      def status
        :delivered
      end
      alias delivery_status status

      def complete?
        observers.all? { |observer| last_attempt_for(observer)&.completed? }
      end
      alias completed? complete?
      alias success? complete?
      alias successful? complete?
      alias done? complete?
      alias finished? complete?

      def failed?
        !failed_observers.empty?
      end

      def pending?
        observers.any? { |observer| last_attempt_for(observer).nil? }
      end

      def completed_observers
        observers.select { |observer| last_attempt_for(observer)&.completed? }
      end
      alias complete_observers completed_observers
      alias succeeded_observers completed_observers

      def failed_observers
        observers.select { |observer| last_attempt_for(observer)&.failed? }
      end

      def pending_observers
        observers.select { |observer| last_attempt_for(observer).nil? }
      end

      def failures
        history.select(&:failed?)
      end
      alias failed_attempts failures

      def errors
        failures.map(&:error)
      end

      def failure_messages
        failures.map(&:error_message)
      end

      def last_failure
        failures.last
      end
      alias failure last_failure

      def error
        last_failure&.error
      end
      alias last_error error

      def error_message
        last_failure&.error_message
      end
      alias last_error_message error_message

      def attempts_for(observer)
        history.select do |attempt|
          attempt.observer.equal?(observer) || attempt.name == observer
        end
      end

      def last_attempt_for(observer)
        @attempts_by_observer[observer] || history.reverse.find { |attempt| attempt.name == observer }
      end

      def status_for(observer)
        attempt = last_attempt_for(observer)
        attempt && attempt.status
      end

      def statuses
        observer_entries.each_with_object({}) do |entry, result|
          result[entry[:name]] = last_attempt_for(entry[:observer])&.status
        end
      end
      alias observer_statuses statuses

      def results
        latest_attempts
      end

      def observer_results
        observer_entries.each_with_object({}) do |entry, result|
          result[entry[:name]] = last_attempt_for(entry[:observer])
        end
      end

      def observer_errors
        observer_entries.each_with_object({}) do |entry, result|
          attempts = failures.select { |failure| failure.observer.equal?(entry[:observer]) }
          result[entry[:name]] = attempts.map(&:error)
        end
      end

      def latest_attempts
        AttemptList.new(observer_entries.map { |entry| last_attempt_for(entry[:observer]) }.compact)
      end

      def attempts
        history
      end
      alias runs attempts
      alias events attempts

      def retry_count
        observer_entries.sum do |entry|
          [(@attempt_counts[entry[:observer]] || 0) - 1, 0].max
        end
      end

      def to_h
        {
          id: id,
          notification_id: notification_id,
          mail: mail,
          status: status,
          delivered: delivered?,
          complete: complete?,
          failed: failed?,
          observers: observers,
          statuses: statuses,
          history: history
        }
      end

      def inspect
        "#<#{self.class} id=#{id.inspect} delivered=true observers=#{observers.length} failures=#{failures.length}>"
      end

      private

      attr_reader :observer_entries

      def failed_entries
        observer_entries.select { |entry| last_attempt_for(entry[:observer])&.failed? }
      end

      def run_observer(entry)
        observer = entry[:observer]
        number = (@attempt_counts[observer] || 0) + 1
        @attempt_counts[observer] = number
        attempt = ObserverAttempt.new(observer, entry[:name], number)
        history << attempt

        begin
          result = invoke(observer)
          attempt.completed!(result)
        rescue StandardError => error
          attempt.failed!(error)
          raise if @raise_observer_errors
        ensure
          @attempts_by_observer[observer] = attempt
        end
      end

      def invoke(observer)
        if observer.respond_to?(:delivered_email)
          invoke_method(observer.method(:delivered_email), observer)
        elsif observer.respond_to?(:call)
          invoke_method(observer.method(:call), observer)
        elsif observer.respond_to?(:deliver)
          invoke_method(observer.method(:deliver), observer)
        elsif observer.respond_to?(:process)
          invoke_method(observer.method(:process), observer)
        else
          raise ArgumentError, "observer must respond to delivered_email, call, deliver, or process"
        end
      end

      def invoke_method(method, observer)
        case method.arity
        when 0
          method.call
        when 1, -1
          method.call(mail)
        else
          method.call(mail, self)
        end
      end
    end

    # Provides a store of all the emails sent with the TestMailer so you can check them.
    def self.deliveries
      store = @@deliveries ||= DeliveryList.new
      if store.is_a?(Array) && !store.is_a?(DeliveryList) && !store.frozen?
        store.extend(ClearableDeliveryStore)
      end
      store
    end

    # Allows you to over write the default deliveries store from an array to some
    # other object.  If you just want to clear the store,
    # call TestMailer.deliveries.clear.
    #
    # If you place another object here, please make sure it responds to:
    #
    # * << (message)
    # * clear
    # * length
    # * size
    # * and other common Array methods
    def self.deliveries=(val)
      @@deliveries = val
      clear_delivery_records
    end

    class << self
      def delivery_records
        @@delivery_records ||= DeliveryLog.new
      end
      def delivery_records=(value)
        @@delivery_records = if value.is_a?(DeliveryLog)
                               value
                             else
                               DeliveryLog.new.concat(Array(value))
                             end
      end
      alias records delivery_records
      alias records= delivery_records=
      alias notification_records delivery_records
      alias notification_records= delivery_records=
      alias recoverable_deliveries delivery_records
      alias recoverable_deliveries= delivery_records=
      alias delivery_history delivery_records
      alias delivery_history= delivery_records=
      alias notifications delivery_records
      alias notifications= delivery_records=
      alias deliveries_by_id delivery_records
      alias delivery_records_by_id delivery_records
      alias records_by_id delivery_records

      def clear_delivery_records
        delivery_records.clear
      end
      alias clear_records clear_delivery_records

      def clear
        deliveries.clear
        observers.clear
        clear_delivery_records
      end
      alias reset clear
      alias reset! clear

      def observers
        @observers ||= []
      end
      alias delivery_observers observers
      alias recovery_observers observers

      def observers=(value)
        @observers = value.respond_to?(:each_pair) ? value.dup : Array(value).dup
      end
      alias delivery_observers= observers=
      alias recovery_observers= observers=

      def register_observer(observer)
        if observers.respond_to?(:each_pair)
          observers[observers.length] = observer unless observers.value?(observer)
        else
          observers << observer unless observers.include?(observer)
        end
      end
      alias register_delivery_observer register_observer
      alias register_recovery_observer register_observer

      def unregister_observer(observer)
        if observers.respond_to?(:each_pair)
          observers.delete_if { |_name, value| value.equal?(observer) }
        else
          observers.delete(observer)
        end
      end
      alias unregister_delivery_observer unregister_observer
      alias unregister_recovery_observer unregister_observer

      def clear_observers
        observers.clear
      end
      alias reset_observers clear_observers

      def find_record(identifier)
        return identifier if identifier.is_a?(DeliveryRecord)
        return nil if identifier.nil?

        delivery_records.find do |record|
          record.id == identifier ||
            record.notification_id == identifier ||
            record.id.to_s == identifier.to_s ||
            record.notification_id.to_s == identifier.to_s
        end
      end
      alias find_delivery find_record
      alias find_by_id find_record
      alias delivery find_record
      alias delivery_record find_record
      alias delivery_for find_record
      alias record find_record
      alias notification find_record
      alias lookup find_record

      def find(identifier)
        find_record(identifier)
      end

      def [](identifier)
        find_record(identifier)
      end

      def fetch(identifier, *args, &block)
        record = find_record(identifier)
        return record unless record.nil?
        return block.call(identifier) if block
        return args.first unless args.empty?

        raise KeyError, "delivery record not found: #{identifier.inspect}"
      end

      def record_for(mail)
        delivery_records.reverse.find { |record| record.mail.equal?(mail) }
      end
      alias record_for_mail record_for

      def records_for(mail)
        delivery_records.select { |record| record.mail.equal?(mail) }
      end

      def retry(identifier, *observers)
        record = find_record(identifier)
        record && record.retry_failed_observers(*observers)
      end
      alias retry_delivery retry
      alias retry_observers retry
      alias retry_failed_observers retry
      alias resume retry

      def deliver(mail, options = {})
        new(options).deliver_recoverable!(mail)
      end
      alias deliver! deliver
      alias deliver_recoverable deliver
      alias deliver_recoverable! deliver
      alias deliver_with_observers deliver
      alias deliver_with_observers! deliver

      def record_delivery(mail, options = {})
        new(options).deliver_recoverable!(mail)
      end
    end

    Delivery = DeliveryRecord
    Record = DeliveryRecord
    RecoverableDelivery = DeliveryRecord
    DeliveryAttempt = ObserverAttempt
    Attempt = ObserverAttempt

    attr_accessor :settings

    def initialize(values = {})
      @settings = (values || {}).dup
    end

    def deliver!(mail, options = {})
      # Create the envelope to validate it
      Mail::SmtpEnvelope.new(mail)

      result = Mail::TestMailer.deliveries << mail
      record_delivery(mail, options) if recovery_requested?(options)
      result
    end

    def deliver_recoverable!(mail, options = {})
      deliver!(mail, options.merge(recoverable: true))
      Mail::TestMailer.record_for(mail)
    end
    alias deliver_with_recovery! deliver_recoverable!
    alias deliver_with_observers! deliver_recoverable!

    def record_delivery(mail, options = {})
      notification_id = resolve_notification_id(mail, options)
      entries = observer_entries(options)
      record = DeliveryRecord.new(
        mail,
        entries,
        notification_id,
        resolve_option(options, :raise_observer_errors, false)
      )

      Mail::TestMailer.delivery_records << record
      mail.delivery_record = record if mail.respond_to?(:delivery_record=)
      record.process!
    end

    private

    def recovery_requested?(options)
      explicit = option_present?(options, :recoverable) ? options[:recoverable] : setting(:recoverable)
      return true if explicit

      !observer_entries(options).empty?
    end

    def observer_entries(options)
      result = []
      result.concat(normalize_observers(Mail::TestMailer.observers))

      OBSERVER_SETTING_KEYS.each do |key|
        result.concat(normalize_observers(setting(key))) if setting_present?(key)
      end

      if option_present?(options, :observers)
        result.concat(normalize_observers(options[:observers]))
      else
        OBSERVER_SETTING_KEYS.drop(1).each do |key|
          result.concat(normalize_observers(options[key])) if option_present?(options, key)
        end
      end

      seen = {}.compare_by_identity
      result.select do |entry|
        observer = entry[:observer]
        next false if seen[observer]

        seen[observer] = true
      end
    end

    def normalize_observers(value)
      return [] if value.nil?

      if value.respond_to?(:each_pair)
        value.each_pair.map do |name, observer|
          { name: name, observer: observer }
        end
      else
        Array(value).map do |observer|
          { name: observer, observer: observer }
        end
      end
    end

    def resolve_notification_id(mail, options)
      candidate =
        if option_present?(options, :notification_id)
          options[:notification_id]
        elsif setting_present?(:notification_id)
          setting(:notification_id)
        elsif setting_present?(:notification_key)
          setting(:notification_key)
        end

      candidate = candidate.call(mail) if candidate.respond_to?(:call)
      return candidate if candidate

      header_value(mail, NOTIFICATION_ID_HEADERS) ||
        (mail.respond_to?(:notification_id) && mail.notification_id) ||
        mail.message_id
    end

    def header_value(mail, names)
      return nil unless mail.respond_to?(:[])

      names.each do |name|
        field = mail[name]
        next if field.nil?

        value = field.respond_to?(:value) ? field.value : field.to_s
        value = value.to_s.strip
        return value unless value.empty?
      end

      nil
    end

    def resolve_option(options, key, default)
      option_present?(options, key) ? options[key] : setting_with_default(key, default)
    end

    def setting_with_default(key, default)
      setting_present?(key) ? setting(key) : default
    end

    def setting(key)
      @settings.key?(key) ? @settings[key] : @settings[key.to_s]
    end

    def setting_present?(key)
      @settings.key?(key) || @settings.key?(key.to_s)
    end

    def option_present?(options, key)
      options.key?(key) || options.key?(key.to_s)
    end
  end
end
