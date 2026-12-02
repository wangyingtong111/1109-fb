# frozen_string_literal: true

require 'json'

module Sinatra
  # Explicit rendering contracts for array-shaped business results.
  #
  # Legacy routes continue to use Sinatra's positional
  # <tt>[status, body]</tt> / <tt>[status, headers, body]</tt> protocol.
  # A business array is only interpreted as data when a route or helper
  # result explicitly selects a registered result type.
  module ResultTypes
    HANDLED = Object.new.freeze

    class ResultTypeError < Sinatra::Error
      attr_reader :type_name, :cause_error

      def initialize(message = nil, type_name: nil, cause: nil)
        super(message || "Invalid result type #{type_name.inspect}")
        @type_name = type_name
        @cause_error = cause
      end

      def http_status
        422
      end
    end

    class UnknownResultType < ResultTypeError
      def initialize(name)
        super("Unknown result type: #{name.inspect}", type_name: name)
      end
    end

    class ResultRenderError < ResultTypeError
      def initialize(name, cause)
        super("Could not render result type #{name.inspect}: #{cause.message}",
              type_name: name, cause: cause)
      end
    end

    class CompositionError < ResultTypeError
      attr_reader :section, :error_key

      def initialize(section, cause, key: nil)
        @section = section
        @error_key = key || "section_#{section}"
        super("Result composition failed at section #{section}: #{cause.message}",
              cause: cause)
      end
    end

    class Builder
      def initialize(type)
        @type = type
      end

      def status(value)
        @type.status = value
      end

      def content_type(value)
        @type.content_type = value
      end

      def headers(values = nil)
        @type.headers.merge!(stringify_headers(values || {}))
      end

      def header(name, value)
        @type.headers[name.to_s] = value.to_s
      end

      def render(&block)
        @type.renderer = block
      end

      def preview(data)
        @type.preview_data = data
      end

      def on_error(key = nil, status: 422, content_type: 'application/json',
                   headers: {}, &block)
        error_key = key.is_a?(Class) ? key : (key || :any).to_s
        @type.error_handlers[error_key] = {
          status: status,
          content_type: content_type,
          headers: stringify_headers(headers),
          block: block
        }
      end

      private

      def stringify_headers(values)
        values.each_with_object({}) { |(key, value), hash| hash[key.to_s] = value }
      end
    end

    class ResultType
      attr_accessor :name, :status, :content_type, :headers, :renderer,
                    :preview_data, :error_handlers, :description

      def initialize(name, status: 200, content_type: 'application/json',
                     headers: {}, renderer: nil, preview: nil, errors: {},
                     description: nil, &block)
        @name = name.to_sym
        @status = status
        @content_type = content_type
        @headers = stringify_headers(headers)
        @preview_data = preview
        @error_handlers = normalize_error_handlers(errors)
        @description = description
        @renderer = renderer

        if block
          if block.arity.zero?
            Builder.new(self).instance_eval(&block)
          else
            @renderer = block
          end
        end

        @renderer ||= default_json_renderer
      end

      def media_type
        return @content_type.to_s unless @content_type.is_a?(Symbol)
        Sinatra::Base.mime_type(@content_type) || "application/#{@content_type}"
      end

      def render(data, context = nil)
        payload = prepare_payload(data, context)
        output =
          if @renderer.respond_to?(:call)
            @renderer.call(payload, context)
          else
            JSON.generate(payload)
          end

        output.nil? ? '' : output.to_s
      rescue ResultTypeError
        raise
      rescue StandardError => e
        raise ResultRenderError.new(@name, e)
      end

      def preview(data = nil, context = nil)
        sample = data.nil? ? @preview_data : data
        sample ||= default_preview
        [Rack::Utils.status_code(@status), preview_headers, render(sample, context)]
      end

      def error_handler_for(error)
        candidates = []
        candidates << error.error_key if error.respond_to?(:error_key)
        candidates << "section_#{error.section}" if error.respond_to?(:section)
        candidates.concat([
          error.class,
          error.class.name,
          :composition,
          'composition',
          :any,
          'any'
        ])

        candidates.each do |key|
          return @error_handlers[key] if @error_handlers.key?(key)
        end
        nil
      end

      private

      def prepare_payload(data, context)
        if data.respond_to?(:prepare_result_payload)
          data.prepare_result_payload(context)
        else
          data
        end
      end

      def preview_headers
        @headers.merge('content-type' => media_type)
      end

      def default_json_renderer
        ->(data, _context) { JSON.generate(data) }
      end

      def default_preview
        [@name, 'preview value']
      end

      def normalize_error_handlers(errors)
        errors.each_with_object({}) do |(key, spec), hash|
          hash[key.is_a?(Class) ? key : key.to_s] = spec
        end
      end

      def stringify_headers(values)
        values.each_with_object({}) { |(key, value), hash| hash[key.to_s] = value }
      end
    end

    class Registry
      attr_reader :types, :parent

      def initialize(parent = nil)
        @types = { json: ResultType.new(:json, content_type: 'application/json') }
        @parent = parent
      end

      def define(name, **options, &block)
        type = ResultType.new(name, **options, &block)
        @types[type.name] = type
        type
      end

      def fetch(name)
        return name if name.is_a?(ResultType)

        key = name&.to_sym
        @types[key] || @parent&.fetch(key) || raise(UnknownResultType.new(name))
      end

      def registered?(name)
        return true if name.is_a?(ResultType)

        key = name&.to_sym
        @types.key?(key) || @parent&.registered?(key) || false
      end

      def names
        (@types.keys + Array(@parent&.names)).uniq
      end
    end

    class RouteMetadata
      attr_reader :name, :scope, :owner, :preview_data, :status, :declared_type

      def initialize(name = nil, scope: nil, owner: nil, preview: nil, status: nil)
        @name = name.is_a?(ResultType) ? name.name : name&.to_sym
        @declared_type = name.is_a?(ResultType) ? name : nil
        @scope = scope
        @owner = owner
        @preview_data = preview
        @status = status
      end

      def registry(app)
        if @scope.respond_to?(:result_type_registry)
          @scope.result_type_registry
        elsif @owner.respond_to?(:result_type_registry)
          @owner.result_type_registry
        else
          owner = app.is_a?(Class) ? app : app.class
          owner.result_type_registry
        end
      end

      def resolve_type(app)
        return @declared_type if @declared_type
        registry(app).fetch(@name)
      end
    end

    # Explicit marker for a business value. Unlike a bare Ruby Array, this
    # object never participates in Sinatra's legacy positional Array protocol.
    class BusinessResult
      attr_reader :type, :data, :status, :headers, :metadata

      def initialize(data = nil, type: nil, status: nil, headers: {}, body: nil,
                     **metadata)
        @data = data.nil? ? body : data
        @type = type
        @status = status
        @headers = headers
        @metadata = metadata
      end

      def sinatra_business_result?
        true
      end

      def result_type_name
        @type
      end

      def result_business_data
        @data
      end

      def result_status
        @status
      end

      def result_headers
        @headers
      end

      def prepare_result_payload(_context = nil)
        @data
      end
    end

    ResultEnvelope = BusinessResult
    ResultResponse = BusinessResult
    JsonResult = BusinessResult

    # Self-contained JSON business response. It carries its own data, normal
    # HTTP status and extra headers, but is not a legacy positional Array.
    class JsonResponse < BusinessResult
      attr_reader :body

      def initialize(body, status: 200, headers: {}, type: :json, **options)
        super(body, type: type, status: status, headers: headers, **options)
        @body = body
      end
    end

    # A plugin-style partial-success envelope. Sections are generated in
    # memory before the response is committed; a failing section raises
    # CompositionError and lets the registered error contract choose status.
    class PartialSuccess < BusinessResult
      attr_reader :sections, :synthesized

      def initialize(type, sections = [], status: 207, headers: {}, data: nil,
                     body: nil, **metadata)
        super(data.nil? ? body : data, type: type, status: status,
              headers: headers, **metadata)
        @sections = sections
        @synthesized = false
      end

      def prepare_result_payload(context = nil)
        synthesize!(context)
      end

      def synthesize!(context = nil)
        return @data if @synthesized

        values = sections.each_with_index.map do |section, index|
          if section.respond_to?(:call)
            section.arity.zero? ? section.call : section.call(context)
          else
            section
          end
        rescue StandardError => e
          raise CompositionError.new(index, e, key: metadata[:error_key])
        end

        @data ||= values
        @synthesized = true
        @data
      end
    end

    module Dispatcher
      module_function

      def business_result?(app, result, metadata = nil)
        return true if result.respond_to?(:sinatra_business_result?)
        return true if metadata&.name
        return true if metadata&.declared_type
        return true if app.instance_variable_get(:@declared_result_type)
        false
      end

      def apply!(app, result, metadata = nil)
        metadata ||= app.instance_variable_get(:@active_result_metadata)
        type, _name = resolve_type(app, result, metadata)

        payload = if result.respond_to?(:prepare_result_payload)
                    result.prepare_result_payload(app)
                  else
                    extract_data(result)
                  end
        rendered = type.render(payload, app)
        status = explicit_status(result) || metadata&.status || type.status

        app.response.status = Rack::Utils.status_code(status)
        merge_headers(app, type.headers)
        merge_headers(app, result.respond_to?(:result_headers) ? result.result_headers : {})

        if type.content_type && !app.response['content-type']
          app.content_type(type.media_type)
        end

        app.response.body = rendered
        true
      rescue ResultTypeError => e
        handled = handle_type_error!(app, e, type)
        raise unless handled
        true
      end

      def resolve_type(app, result, metadata)
        marker_name = result.respond_to?(:result_type_name) ? result.result_type_name : nil
        name = marker_name || metadata&.name || app.instance_variable_get(:@declared_result_type)

        if name.is_a?(ResultType)
          return name, name.name
        end

        registry = metadata ? metadata.registry(app) : app.class.result_type_registry
        [registry.fetch(name), name]
      end

      def explicit_status(result)
        result.respond_to?(:result_status) ? result.result_status : nil
      end

      def extract_data(result)
        if result.respond_to?(:result_business_data)
          result.result_business_data
        else
          result
        end
      end

      def merge_headers(app, headers)
        headers.each do |key, value|
          app.headers[key.to_s] = value.to_s
        end
      end

      def handle_type_error!(app, error, type)
        handler = type&.error_handler_for(error)
        return false unless handler

        spec = handler.is_a?(Hash) ? handler : { block: handler }
        body = if spec[:block]
                 app.instance_exec(error, app, &spec[:block])
               else
                 spec[:body]
               end

        app.response.status = Rack::Utils.status_code(spec[:status] || error.http_status)
        merge_headers(app, spec[:headers] || {})
        content_type = spec[:content_type]
        if content_type && !app.response['content-type']
          app.content_type(content_type.respond_to?(:to_sym) ? content_type.to_sym : content_type)
        end
        app.response.body = body
        true
      end
    end
  end

  JsonResponse = ResultTypes::JsonResponse
  JsonResult = ResultTypes::JsonResult
  BusinessResult = ResultTypes::BusinessResult
  ResultEnvelope = ResultTypes::ResultEnvelope
  ResultResponse = ResultTypes::ResultResponse

  class Base
    class << self
      def result_type_registry
        @result_type_registry ||= ResultTypes::Registry.new(
          superclass.respond_to?(:result_type_registry) ? superclass.result_type_registry : nil
        )
      end

      def result_type(name = nil, **options, &block)
        registry = result_type_registry
        return registry if name.nil? && options.empty? && !block

        if options.empty? && !block && registry.registered?(name)
          return registry.fetch(name)
        end

        registry.define(name, **options, &block)
      end
      alias register_result_type result_type
      alias define_result_type result_type
      alias declare_result_type result_type
      alias result_format result_type
      alias register_result_format result_type

      def result_types
        result_type_registry.types
      end

      def result_type_preview(name, data = nil, scope = nil)
        registry = scope.respond_to?(:result_type_registry) ? scope.result_type_registry : result_type_registry
        registry.fetch(name).preview(data)
      end
      alias preview_result_type result_type_preview

      def result_route_catalog
        routes.each_with_object([]) do |(verb, signatures), catalog|
          signatures.each do |signature|
            metadata = signature.respond_to?(:sinatra_result_metadata) ?
                       signature.sinatra_result_metadata : nil
            type = begin
                     metadata&.resolve_type(self)
                   rescue ResultTypes::ResultTypeError
                     nil
                   end
            preview = begin
                        type&.preview(metadata&.preview_data)
                      rescue ResultTypes::ResultTypeError
                        nil
                      end
            catalog << {
              method: verb,
              path: signature.first.to_s,
              result_type: metadata&.name,
              result_scope: metadata&.scope,
              declared: !metadata.nil?,
              type: type,
              preview: preview
            }
          end
        end
      end
      alias result_routes result_route_catalog
      alias route_result_documentation result_route_catalog
    end

    def result_type(name = nil, **options, &block)
      if block || !options.empty?
        self.class.result_type(name, **options, &block)
      elsif name
        @declared_result_type = name.to_sym
        self.class.result_type_registry.fetch(name)
      else
        @declared_result_type
      end
    end

    def business_result(data = nil, type: nil, status: nil, headers: {}, body: nil,
                        **options)
      ResultTypes::BusinessResult.new(
        data, type: type || @declared_result_type, status: status, body: body,
        headers: headers, **options
      )
    end
    alias result_envelope business_result
    alias result_response business_result

    def partial_success(type, sections = [], status: 207, headers: {}, data: nil,
                        body: nil, **options)
      ResultTypes::PartialSuccess.new(
        type, sections, status: status, headers: headers, data: data,
        body: body, **options
      )
    end

    def json_response(data, status: 200, headers: {})
      ResultTypes::JsonResponse.new(data, status: status, headers: headers)
    end

    def preview_result_type(name, data = nil)
      self.class.result_type_preview(name, data, @active_result_metadata&.scope)
    end
  end
end
