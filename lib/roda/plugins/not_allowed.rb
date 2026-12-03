# frozen-string-literal: true

#
class Roda
  module RodaPlugins
    # The not_allowed plugin makes Roda attempt to automatically
    # support the 405 Method Not Allowed response status. The plugin
    # changes the verb methods (e.g. +r.get+, +r.post+) to automatically
    # return a 405 status if they are called with any arguments, and
    # the arguments match but the request method does not match. So
    # this code:
    #
    #   r.get '' do
    #     "a"
    #   end
    #
    # will return a 200 response for <tt>GET /</tt> and a 405
    # response for <tt>POST /</tt>.
    #
    # This plugin changes the +r.root+ method to return a 405 status
    # for non-GET requests to +/+.
    #
    # This plugin also changes the +r.is+ method so that if you use
    # a verb method inside +r.is+, it returns a 405 status if none
    # of the verb methods match.  So this code:
    #
    #   r.is '' do
    #     r.get do
    #       "a"
    #     end
    #
    #     r.post do
    #       "b"
    #     end
    #   end
    #
    # will return a 200 response for <tt>GET /</tt> and <tt>POST /</tt>,
    # but a 405 response for <tt>PUT /</tt>.
    #
    # Declarations for the same path can be spread across separate parts
    # of the route block, including separate application modules.  When a
    # verb's path arguments match but the request method does not, the
    # plugin records that method and continues evaluating later route
    # declarations.  The first declaration whose method and path both
    # match still executes its block in declaration order.  For example:
    #
    #   r.get 'bundle' do
    #     "read"
    #   end
    #
    #   r.post 'bundle' do
    #     "rebuild"
    #   end
    #
    # returns the rebuild response for <tt>POST /bundle</tt>, while a
    # <tt>PUT /bundle</tt> response has an Allow header containing
    # <tt>GET, POST</tt>.  Path arguments are checked before a method is
    # added to Allow, so parameterized routes only contribute when the
    # actual request path matches.  Declarations inside one +r.is+ block
    # continue to be aggregated as well.
    #
    # In all cases where it uses a 405 response, it also sets the +Allow+
    # header in the response to contain the request methods supported.
    #
    # This plugin depends on the all_verbs plugin.
    module NotAllowed
      REQUEST_INSTANCE_VARIABLES = [:@_is_verbs, :@_not_allowed_allowance_groups].freeze

      # Depend on the all_verbs plugin, as this plugin overrides methods
      # defined by it and calls super.
      def self.load_dependencies(app)
        app.plugin :all_verbs
      end

      module InstanceMethods
        def _roda_run_main_route(r)
          result = super
          r.not_allowed_finalize_allowances
          result
        end
      end

      module RequestMethods
        def initialize(scope, env)
          super
          @_not_allowed_allowance_groups = []
        end

        def on(*args, &block)
          previous_depth = @_not_allowed_branch_depth || 0
          @_not_allowed_branch_depth = previous_depth + 1
          super
        ensure
          @_not_allowed_branch_depth = previous_depth
        end

        # Keep track of verb calls inside the block.  If there are any
        # verb calls inside the block, but the block returned, assume
        # that the verb calls inside the block did not match, and
        # since there was already a successful terminal match, the
        # request method must not be allowed, so return a 405
        # response in that case.
        def is(*args)
          @_not_allowed_allowance_groups ||= []
          top_level_route = (@_not_allowed_branch_depth || 0).zero?

          path_checkpoint = @remaining_path
          captures_checkpoint = @captures.dup
          response_checkpoint = not_allowed_response_checkpoint
          group_count = @_not_allowed_allowance_groups.length
          block_completed = false

          halt_payload = catch(:halt) do
            super(*args) do
              prev = @_is_verbs
              begin
                is_verbs = @_is_verbs = []

                ret = if args.empty?
                  yield
                else
                  yield(*captures)
                end

                block_completed = true
                unless is_verbs.empty?
                  if top_level_route
                    not_allowed_add_allowance(is_verbs)
                  else
                    method_not_allowed(is_verbs.join(', '))
                  end
                end

                ret
              ensure
                @_is_verbs = prev
              end
            end
          end

          if top_level_route && block_completed && @_not_allowed_allowance_groups.length > group_count
            @remaining_path = path_checkpoint
            @captures.replace(captures_checkpoint)
            not_allowed_restore_response_checkpoint(response_checkpoint)
            nil
          elsif halt_payload.is_a?(Array)
            throw :halt, halt_payload
          else
            halt_payload
          end
        end

        # Treat +r.root+ similar to <tt>r.get ''</tt>, using a 405
        # response for non-GET requests.
        def root
          super
          if @remaining_path == "/"  && !is_get?
            always{method_not_allowed("GET")}
          end
        end

        # Setup methods for all verbs.  If inside an is block and not given
        # arguments, record the verb used.  If given arguments, record the
        # declaration only when the path arguments actually match, allowing
        # later declarations at the same path to participate in adjudication.
        %w'get post delete head options link patch put trace unlink query'.each do |verb|
          if ::Rack::Request.method_defined?("#{verb}?")
            class_eval(<<-END, __FILE__, __LINE__+1)
              def #{verb}(*args, &block)
                if args.empty? && @_is_verbs
                  @_is_verbs << "#{verb.to_s.upcase}"
                end
                super
                unless args.empty?
                  not_allowed_record_declared_method("#{verb.to_s.upcase}", args)
                end
              end
            END
          end
        end

        def not_allowed_finalize_allowances
          groups = @_not_allowed_allowance_groups
          return if groups.nil? || groups.empty?

          method_not_allowed(groups.flatten.join(', '))
        end

        private

        def not_allowed_add_allowance(verbs)
          @_not_allowed_allowance_groups ||= []
          @_not_allowed_allowance_groups << Array(verbs).map { |verb| verb.to_s.upcase }
          nil
        end

        def not_allowed_record_declared_method(verb, args)
          return unless _roda_match_terminal_args?(args)

          not_allowed_add_allowance([verb])
          nil
        end

        def not_allowed_response_checkpoint
          [
            response.status,
            response.headers.dup,
            response.body.dup,
            response.instance_variable_get(:@length)
          ]
        end

        def not_allowed_restore_response_checkpoint(checkpoint)
          status, headers, body, length = checkpoint
          response.status = status
          response.instance_variable_set(:@headers, headers)
          response.instance_variable_set(:@body, body)
          response.instance_variable_set(:@length, length)
        end

        # Set the response status to 405 (Method Not Allowed), and set the Allow header
        # to the given string of allowed request methods.
        def method_not_allowed(verbs)
          res = response
          res.status = 405
          res[RodaResponseHeaders::ALLOW] = verbs
          nil
        end
      end
    end

    register_plugin(:not_allowed, NotAllowed)
  end
end
