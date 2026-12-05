# encoding: UTF-8

require 'prometheus/client'

module Prometheus
  module Middleware
    # Collector is a Rack middleware that provides a sample implementation of a
    # HTTP tracer.
    #
    # By default metrics are registered on the global registry. Set the
    # `:registry` option to use a custom registry.
    #
    # By default metrics all have the prefix "http_server". Set
    # `:metrics_prefix` to something else if you like.
    #
    # The request counter metric is broken down by code, method and path.
    # The request duration metric is broken down by method and path.
    #
    # By default, request duration is measured only until the Rack application
    # returns its response headers. Set `:streaming` to `true` to record the
    # successful request metrics after the response body is fully enumerated.
    # Early closes and enumeration errors are recorded as unsuccessful outcomes
    # on additional streaming metrics instead.
    class Collector
      attr_reader :app, :registry

      def initialize(app, options = {})
        @app = app
        @registry = options[:registry] || Client.registry
        @metrics_prefix = options[:metrics_prefix] || 'http_server'
        @streaming = options[:streaming] || false

        init_request_metrics
        init_exception_metrics
        init_streaming_metrics if @streaming
      end

      def call(env) # :nodoc:
        started_at = monotonic_time
        trace(env, started_at) { @app.call(env) }
      end

      protected

      def realtime
        start_time = monotonic_time
        yield
        monotonic_time - start_time
      end

      def monotonic_time
        Process.clock_gettime(Process::CLOCK_MONOTONIC)
      end

      def init_request_metrics
        @requests = @registry.counter(
          :"#{@metrics_prefix}_requests_total",
          docstring:
            'The total number of HTTP requests handled by the Rack application.',
          labels: %i[code method path]
        )
        @durations = @registry.histogram(
          :"#{@metrics_prefix}_request_duration_seconds",
          docstring: 'The HTTP response duration of the Rack application.',
          labels: %i[method path]
        )
      end

      def init_exception_metrics
        @exceptions = @registry.counter(
          :"#{@metrics_prefix}_exceptions_total",
          docstring: 'The total number of exceptions raised by the Rack application.',
          labels: [:exception]
        )
      end

      def init_streaming_metrics
        @stream_requests = @registry.counter(
          :"#{@metrics_prefix}_streaming_requests_total",
          docstring: 'The total number of streaming Rack response bodies that reached a terminal state.',
          labels: %i[code method path outcome]
        )
        @stream_durations = @registry.histogram(
          :"#{@metrics_prefix}_streaming_request_duration_seconds",
          docstring: 'The duration of a streaming Rack response, until its body reached a terminal state.',
          labels: %i[method path outcome]
        )
        @stream_failures = @registry.counter(
          :"#{@metrics_prefix}_streaming_failures_total",
          docstring: 'The total number of exceptions raised while enumerating a Rack response body.',
          labels: [:exception]
        )
      end

      def trace(env, started_at = monotonic_time)
        response = nil

        if @streaming
          response = yield
          response = response.dup
          response[2] = StreamingBody.new(
            response[2],
            self,
            env,
            response.first.to_s,
            started_at
          )
        else
          duration = realtime { response = yield }
          record(env, response.first.to_s, duration)
        end

        return response
      rescue => exception
        @exceptions.increment(labels: { exception: exception.class.name })
        raise
      end

      def record(env, code, duration)
        path = generate_path(env)

        counter_labels = {
          code:   code,
          method: env['REQUEST_METHOD'].downcase,
          path:   path,
        }

        duration_labels = {
          method: env['REQUEST_METHOD'].downcase,
          path:   path,
        }

        @requests.increment(labels: counter_labels)
        @durations.observe(duration, labels: duration_labels)
      rescue
        # TODO: log unexpected exception during request recording
        nil
      end

      def record_stream(env, code, outcome, duration, exception = nil)
        record(env, code, duration) if outcome == :success

        path = generate_path(env)
        method = env['REQUEST_METHOD'].downcase

        @stream_requests.increment(
          labels: {
            code:      code,
            method:    method,
            path:      path,
            outcome:   outcome,
          }
        )
        @stream_durations.observe(
          duration,
          labels: {
            method:  method,
            path:    path,
            outcome: outcome,
          }
        )

        if outcome == :exception && exception
          exception_name = exception.class.name
          @stream_failures.increment(labels: { exception: exception_name })
          @exceptions.increment(labels: { exception: exception_name })
        end
      rescue
        # TODO: log unexpected exception during request recording
        nil
      end

      def generate_path(env)
        full_path = [env['SCRIPT_NAME'], env['PATH_INFO']].join

        strip_ids_from_path(full_path)
      end

      def strip_ids_from_path(path)
        path
          .gsub(%r{/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?=/|$)}, '/:uuid\\1')
          .gsub(%r{/\d+(?=/|$)}, '/:id\\1')
      end

      class StreamingBody
        def initialize(body, collector, env, code, started_at)
          @body = body
          @collector = collector
          @env = env
          @code = code
          @started_at = started_at
          @mutex = Mutex.new
          @closed = false
          @finished = false
        end

        def each
          reader_raised = false

          @body.each do |chunk|
            begin
              yield chunk
            rescue Exception
              reader_raised = true
              raise
            end
          end

          finish(:success)
        rescue Exception => exception
          if reader_raised
            finish(:closed)
          else
            finish(:exception, exception)
          end
          raise
        end

        def close
          @mutex.synchronize do
            return if @closed

            @closed = true
          end

          begin
            @body.close if @body.respond_to?(:close)
          rescue Exception => exception
            finish(:exception, exception)
            raise
          end

          finish(:closed)
        end

        def closed?
          @closed
        end

        def respond_to_missing?(method_name, include_private = false)
          @body.respond_to?(method_name, include_private) || super
        end

        def method_missing(method_name, *args, **kwargs, &block)
          return super unless @body.respond_to?(method_name)

          @body.public_send(method_name, *args, **kwargs, &block)
        end

        private

        def finish(outcome, exception = nil)
          @mutex.synchronize do
            return if @finished

            @finished = true
          end

          @collector.__send__(
            :record_stream,
            @env,
            @code,
            outcome,
            @collector.__send__(:monotonic_time) - @started_at,
            exception
          )
        end
      end
    end
  end
end
