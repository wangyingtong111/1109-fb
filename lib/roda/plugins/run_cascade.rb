# frozen-string-literal: true

#
class Roda
  module RodaPlugins
    # The run_cascade plugin allows a rack application dispatched through
    # +r.run+ to explicitly decline handling the request, so that routing in
    # the current application continues with the rest of the route tree.
    #
    # The signal used to decline a request is independent of the HTTP status
    # code: a rack response is treated as a hand-off only when its headers
    # contain the +x-cascade+ header set to +pass+ (the standard Rack cascade
    # convention).  This keeps an ordinary response, including a real business
    # 404, fully authoritative:
    #
    #   plugin :run_cascade
    #
    #   route do |r|
    #     r.on "report" do
    #       # Continue routing if the new sub-app explicitly declines, but keep
    #       # any normal response (such as a genuine 404) returned by it.
    #       r.run new_report_app
    #
    #       # Reached only when new_report_app declined the request.
    #       r.run archived_report_app
    #     end
    # end
    #
    # A mounted Roda application can decline the request with +r.delegate+:
    #
    #   route do |r|
    #     r.on "report" do |id|
    #       # This report id is handled by an older application.  Decline the
    #       # request without producing an HTTP response of our own.
    #       r.delegate unless handles?(id)
    #
    #       response.status = 404
    #       "unknown report"
    #     end
    #   end
    #
    # +r.delegate+ is an explicit alternative to returning a 404: a 404 means
    # "the record does not exist here", while +r.delegate+ means "this is not
    # mine to handle, keep looking".  Because the distinction is carried in a
    # header rather than the status code, applications run directly (without
    # the plugin) and other callers keep interpreting ordinary status codes
    # exactly as before.
    #
    # As with the base +r.run+, the +SCRIPT_NAME+ and +PATH_INFO+ are adjusted
    # for the mounted application while it runs and restored before routing
    # resumes, so the current application keeps its original view of the path.
    # When a dispatched application declines, the body of its hand-off response
    # is closed if it responds to +close+.
    #
    # You can pass a block to +r.run+, which is yielded the rack response array
    # of any response that is actually returned, allowing it to be modified:
    #
    #   r.run(app) { |response| response[0] = 200 if response[0] == 201 }
    module RunCascade
      # Header carrying the explicit hand-off signal.
      CASCADE_HEADER = "x-cascade".freeze

      # Header value that requests the caller keep routing.
      CASCADE_PASS = "pass".freeze

      module RequestMethods
        # Stop routing in this application and hand the request back to the
        # caller that dispatched to it via +r.run+.  The caller only continues
        # routing when it uses the run_cascade plugin; otherwise this behaves
        # as a regular halted response carrying the cascade header.
        def delegate
          halt [404, {CASCADE_HEADER => CASCADE_PASS}, EMPTY_ARRAY]
        end

        # Dispatch to the given rack application.  If the application returns
        # a response whose headers request a cascade (+x-cascade: pass+), close
        # its body and continue routing normally instead of returning it.
        # Every other response, including a genuine 404, is returned as the
        # response for the request.  When a block is given, it is yielded the
        # rack response array before it is returned.
        def run(app, &block)
          res = catch(:halt) { super(app) }

          if res[1][CASCADE_HEADER] == CASCADE_PASS
            body = res[2]
            body.close if body.respond_to?(:close)
            nil
          else
            block.call(res) if block
            throw(:halt, res)
          end
        end
      end
    end

    register_plugin(:run_cascade, RunCascade)
  end
end
