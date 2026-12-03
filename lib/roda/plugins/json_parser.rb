# frozen-string-literal: true

class Roda
  module RodaPlugins
    # The json_parser plugin parses request bodies in JSON format
    # if the request's content type specifies json. This is mostly
    # designed for use with JSON API sites.
    #
    # This only parses the request body as JSON if the Content-Type
    # header for the request indicates it is json, as determined by
    # the +content_type_regexp+ plugin keyword argument.
    #
    # The parsed JSON body will be available in +r.POST+, just as a
    # parsed HTML form body would be. It will also be available in
    # +r.params+ (which merges +r.GET+ with +r.POST+).
    #
    # In addition to the parameter view exposed by +r.POST+ and
    # +r.params+, the parsed JSON body is available in its original,
    # unwrapped form via +r.json_body+.  This returns the actual parsed
    # JSON value (which can be an array, hash, string, number, +true+,
    # +false+, or even an explicit +nil+), regardless of whether the
    # +:wrap+ option wrapped it for use as request parameters.
    # +r.json_body?+ returns whether the request contained a JSON body
    # that was parsed, which distinguishes an explicit JSON +null+ from
    # a request with no body.  +r.json_body_wrapped?+ returns whether the
    # plugin wrapped the parsed value (using the +:wrap+ option) when
    # building the request parameters, so a +_json+ key present in the
    # uploaded data itself is not mistaken for a wrapper.
    module JsonParser
      DEFAULT_ERROR_HANDLER = proc{|r| r.halt [400, {}, []]}

      # simplecov:disable
      MATCH_METHOD = RUBY_VERSION >= '2.4' ? :match? : :match
      # simplecov:enable
      private_constant :MATCH_METHOD

      def self.load_dependencies(app, opts=OPTS)
        app.plugin :_json
      end

      # Handle keyword arguments for the json_parser plugin:
      # +content_type_regexp+ :: A regexp used to determine if the request's
      #                          content type is JSON. For backwards compatibility,
      #                          uses the insecure /json/ if not provided. Warns
      #                          if this option is not provided. The recommended
      #                          value to use is /\Aapplication\/json\b/i or
      #                          /\Aapplication\/(?:vnd\.api\+)?json\b/i. Roda 4
      #                          will default to the latter.
      # +error_handler+ :: A proc to call if an exception is raised when
      #                    parsing a JSON request body.  The proc is called
      #                    with the request object, and should probably call
      #                    halt on the request or raise an exception.
      # +parser+ :: The parser to use for parsing incoming json.  Should be
      #             an object that responds to +call(str)+ and returns the
      #             parsed data.  The default is to call JSON.parse.
      # +include_request+ :: If true, the parser will be called with the request
      #                      object as the second argument, so the parser needs
      #                      to respond to +call(str, request)+.
      # +wrap+ :: Whether to wrap uploaded JSON data in a hash with a "_json"
      #           key.  Without this, calls to +r.params+ will fail if a non-Hash
      #           (such as an array) is uploaded in JSON format.  A value of
      #           :always will wrap all values, and a value of :unless_hash will
      #           only wrap values that are not already hashes.
      def self.configure(app, opts=(no_positional_opts = true; OPTS),
          content_type_regexp: opts[:content_type_regexp],
          error_handler: opts[:error_handler],
          parser: opts[:parser],
          include_request: opts[:include_request],
          wrap: opts[:wrap],
          **kw)
        RodaPlugins.check_keywords("the json_parser plugin", no_positional_opts, opts, kw)

        app.opts[:json_parser_error_handler] = error_handler || app.json_parser_error_handler || DEFAULT_ERROR_HANDLER
        app.opts[:json_parser_parser] = parser || app.json_parser_parser || app.json_parser
        app.opts[:json_parser_include_request] = include_request unless include_request.nil?
        app.opts[:json_parser_content_type_regexp] = content_type_regexp || app.json_parser_content_type_regexp

        unless app.json_parser_content_type_regexp
          # RODA4: Switch to /\Aapplication\/(?:vnd\.api\+)?json\b/i by default
          RodaPlugins.warn(':content_type_regexp option not provided to json_parser plugin, using /json/ for backwards compatibility, which may be insecure, using /\Aapplication\/json\b/i or /\Aapplication\/(?:vnd\.api\+)?json\b/i is recommended')
          app.opts[:json_parser_content_type_regexp] = /json/
        end

        case wrap
        when :unless_hash, :always
          app.opts[:json_parser_wrap] = wrap
        when nil
          # Nothing
        else
          raise RodaError, "unsupported option value for json_parser plugin wrap argument: #{wrap.inspect} (should be :unless_hash or :always)"
        end
      end

      module ClassMethods
        RodaPlugins.opt_attr_reader(self, :json_parser_error_handler)
        RodaPlugins.opt_attr_reader(self, :json_parser_parser)
        RodaPlugins.opt_attr_reader(self, :json_parser_include_request, name: :json_parser_include_request?)
        RodaPlugins.opt_attr_reader(self, :json_parser_content_type_regexp)
        RodaPlugins.opt_attr_reader(self, :json_parser_wrap)
      end

      module RequestMethods
        # The parsed JSON request body in its original, unwrapped form, or
        # +nil+ if the request did not contain a JSON body.  Note that an
        # explicit JSON +null+ also returns +nil+, so use #json_body? to
        # distinguish that from a request with no JSON body.
        def json_body
          _json_parse
          @env["roda.json_body_raw"]
        end

        # Whether the request contained a JSON body that was parsed.  This
        # returns +true+ even for an explicit JSON +null+, allowing an
        # explicit +nil+ body to be distinguished from a request without a
        # body.
        def json_body?
          _json_parse
          @env.key?("roda.json_body_raw")
        end

        # Whether the parsed JSON body was wrapped in a hash with a +_json+
        # key (per the +:wrap+ plugin option) when building the request
        # parameters.  A +_json+ key that was part of the uploaded JSON data
        # itself is not considered a wrapper.
        def json_body_wrapped?
          _json_parse
          return false unless @env.key?("roda.json_body_raw")

          wrap = roda_class.json_parser_wrap
          wrap == :always || (wrap == :unless_hash && !@env["roda.json_body_raw"].is_a?(Hash))
        end

        # If the Content-Type header in the request indicates the body is JSON,
        # parse the request body as JSON.  Ignore an empty request body.
        def POST
          env = @env
          if post_params = env["roda.json_params"]
            return post_params
          end

          unless (input = env["rack.input"]) &&
                 roda_class.json_parser_content_type_regexp.send(MATCH_METHOD, content_type) &&
                 _json_parse
            return super
          end

          json_params = env["roda.json_body_raw"]
          wrap = roda_class.json_parser_wrap
          if wrap == :always || (wrap == :unless_hash && !json_params.is_a?(Hash))
            json_params = {"_json"=>json_params}
          end
          env["roda.json_params"] = json_params
          json_params
        end

        private

        # Parse the JSON request body once, caching the parsed value and any
        # parse exception in the environment so the input is never read more
        # than once.  Returns +nil+ when the request does not contain a JSON
        # body (including an empty body), and +true+ when a JSON body was
        # parsed.  A parse exception is only passed to the configured error
        # handler on the first read; later reads re-raise the cached
        # exception instead of silently replacing it with an empty object.
        def _json_parse
          env = @env
          return true if env.key?("roda.json_body_raw")
          raise env["roda.json_parse_error"] if env.key?("roda.json_parse_error")

          input = env["rack.input"]
          return unless input &&
            roda_class.json_parser_content_type_regexp.send(MATCH_METHOD, content_type)

          str = _read_json_input(input)
          return if str.empty?

          begin
            env["roda.json_body_raw"] = parse_json(str)
          rescue => e
            env["roda.json_parse_error"] = e
            roda_class.json_parser_error_handler.call(self)
            raise e
          end

          true
        end

        def parse_json(str)
          parser = roda_class.json_parser_parser

          if roda_class.json_parser_include_request?
            parser.call(str, self)
          else
            parser.call(str)
          end
        end
        
        # Rack 3 dropped requirement that input be rewindable
        if Rack.release >= '3'
          def _read_json_input(input)
            input.read
          end
        else
          def _read_json_input(input)
            input.rewind
            str = input.read
            input.rewind
            str
          end
        end
      end
    end

    register_plugin(:json_parser, JsonParser)
  end
end
