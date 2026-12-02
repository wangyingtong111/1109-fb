# frozen-string-literal: true

#
class Roda
  module RodaPlugins
    # The status_handler plugin adds a +status_handler+ method which sets a
    # block that is called whenever a response with the relevant response code
    # with an empty body would be returned.
    #
    # This plugin does not support providing the blocks with the plugin call;
    # you must provide them to status_handler calls afterwards:
    #
    #   plugin :status_handler
    #
    #   status_handler(403) do
    #     "You are forbidden from seeing that!"
    #   end
    #
    #   status_handler(404) do
    #     "Where did it go?"
    #   end
    #
    #   status_handler(405, keep_headers: ['Accept']) do
    #     "Use a different method!"
    #   end
    #
    # Before a block is called, any existing headers on the response will be
    # cleared, unless the +:keep_headers+ option is used.  If the +:keep_headers+
    # option is used, the value should be an array, and only the headers listed
    # in the array will be kept.
    #
    # Content-Type, Content-Length, and Content-Encoding headers are not kept,
    # even if listed in the +:keep_headers+ option.  These headers describe the
    # original empty response body, and the status handler is responsible for
    # setting any representation headers appropriate for the new body.
    #
    # If the status handler raises an exception or produces an empty body, a
    # plain text fallback body is used, with the original response status and
    # any kept headers.
    module StatusHandler
      CLEAR_HEADERS = :clear.to_proc
      REPRESENTATION_HEADERS = %w'content-type content-length content-encoding'.freeze
      private_constant :CLEAR_HEADERS
      private_constant :REPRESENTATION_HEADERS

      def self.configure(app)
        app.opts[:status_handler] ||= {}
      end

      module ClassMethods
        RodaPlugins.opt_attr_reader(self, :status_handler, name: :status_handlers)

        # Install the given block as a status handler for the given HTTP response code.
        def status_handler(code, opts=OPTS, &block)
          # For backwards compatibility, pass request argument if block accepts argument
          arity = block.arity == 0 ? 0 : 1
          handle_headers = case keep_headers = opts[:keep_headers]
          when nil, false
            CLEAR_HEADERS
          when Array
            if Rack.release >= '3'
              keep_headers = keep_headers.map(&:downcase)
            end
            lambda do |headers|
              headers.delete_if{|k,_| !keep_headers.include?(k)}
              headers.delete_if{|k,_| REPRESENTATION_HEADERS.include?(k.to_s.downcase)}
            end
          else
            raise RodaError, "Invalid :keep_headers option"
          end

          meth = define_roda_method(:"_roda_status_handler__#{code}", arity, &block)
          status_handlers[code] = define_roda_method(:"_roda_status_handler_#{code}", 1) do |result|
            res = @_response
            status = result[0]
            res.status = status
            if (result_headers = result[1]) && !result_headers.equal?(res.headers)
              res.headers.update(result_headers)
            end
            handle_headers.call(res.headers)
            kept_headers = res.headers.dup

            begin
              new_result = _roda_handle_route{arity == 1 ? send(meth, @_request) : send(meth)}
            rescue StandardError
              new_result = nil
            end

            if !new_result || (new_result[2].is_a?(Array) && new_result[2].empty?)
              fallback_headers = kept_headers.merge(res.headers)
              fallback_headers.delete_if{|k,_| REPRESENTATION_HEADERS.include?(k.to_s.downcase)}
              res.send(:initialize)
              res.status = status
              res.headers.replace(fallback_headers)
              unless status == 204 || status == 205 || status == 304 || (status >= 100 && status < 200)
                res.headers[RodaResponseHeaders::CONTENT_TYPE] = 'text/plain'
                res.write("#{status} #{Rack::Utils::HTTP_STATUS_CODES[status] || 'Error'}")
              end
              new_result = res.finish
            end

            result.replace(new_result)
          end
        end

        # Freeze the hash of status handlers so that there can be no thread safety issues at runtime.
        def freeze
          status_handlers.freeze
          super
        end
      end

      module InstanceMethods
        private

        # If routing returns a response we have a handler for, call that handler.
        def _roda_after_20__status_handler(result)
          if result && (meth = self.class.status_handlers[result[0]]) && (v = result[2]).is_a?(Array) && v.empty?
            send(meth, result)
          end
        end
      end
    end

    register_plugin(:status_handler, StatusHandler)
  end
end
