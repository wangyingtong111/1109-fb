# frozen-string-literal: true

#
class Roda
  module RodaPlugins
    # The pass plugin adds a request +pass+ method to skip the current match
    # block as if it did not match.
    #
    #   plugin :pass
    #
    #   route do |r|
    #     r.on "foo", :bar do |bar|
    #       r.pass if bar == 'baz'
    #       "/foo/#{bar} (not baz)"
    #     end
    #
    #     r.on "foo/baz" do
    #       "/foo/baz"
    #     end
    #   end
    #
    # By default, passing only restores the remaining path.  Any changes
    # the passed match block made to the response status, headers, or body
    # are kept.  If you want passing to also undo response changes made by
    # the passed block, so the block behaves as if it had never run, use
    # the +rollback+ option:
    #
    #   plugin :pass, rollback: true
    #
    #   route do |r|
    #     response['group'] = 'books'
    #
    #     r.on "report" do
    #       response.write "draft"
    #       response['candidate'] = '1'
    #       r.pass if legacy_id?
    #       "report"
    #     end
    #
    #     # Response body only contains "final", the group header is still
    #     # set, and the candidate header and draft body are removed.
    #     "final"
    #   end
    #
    # With the +rollback+ option, a checkpoint of the response status,
    # headers, and body is taken before running each match block, and the
    # checkpoint is restored if the block passes.  Checkpoints nest, so a
    # pass in an outer match block also undoes response changes made by
    # inner match blocks that already committed or passed.  Match blocks
    # that halt or return normally are not affected, and changes made
    # before the match block runs are kept.  The +staging+ option is
    # accepted as an alias for +rollback+.
    module Pass
      # Enable response rollback support if the rollback or staging
      # option is given.
      def self.configure(app, opts=(no_positional_opts = true; OPTS), rollback: opts[:rollback], staging: opts[:staging], **kw)
        RodaPlugins.check_keywords("the pass plugin", no_positional_opts, opts, kw)

        if rollback || staging
          app::RodaRequest.send(:include, RollbackRequestMethods)
          app::RodaResponse.send(:include, RollbackResponseMethods)
        end
      end

      module RollbackResponseMethods
        # Return a checkpoint of the current response status, headers,
        # body, and body length, so the response can later be restored
        # to its current state.  The checkpoint is a copy, so later
        # changes to the response do not modify it.
        def response_checkpoint
          [@status, @headers.dup, @body.dup, @length]
        end

        # Restore the response status, headers, body, and body length to
        # the given checkpoint created by response_checkpoint.
        def rollback_response_checkpoint(checkpoint)
          @status, @headers, @body, @length = checkpoint
          nil
        end
      end

      module RollbackRequestMethods
        private

        # Checkpoint the response before running the match block, and
        # roll back the response to the checkpoint if the block passes.
        def always
          checkpoint = response.response_checkpoint
          ret = super
          response.rollback_response_checkpoint(checkpoint)
          ret
        end

        # Checkpoint the response before running the match block, and
        # roll back the response to the checkpoint if the block passes.
        def if_match(_)
          checkpoint = response.response_checkpoint
          ret = super
          response.rollback_response_checkpoint(checkpoint) unless ret == false
          ret
        end
      end

      module RequestMethods
        # Skip the current match block as if it did not match.
        def pass
          throw :pass
        end

        private

        # Handle passing inside the match block.
        def always
          rp = @remaining_path
          ret = catch(:pass){super}
          @remaining_path = rp
          ret
        end

        # Handle passing inside the match block.
        def if_match(_)
          rp = @remaining_path
          ret = catch(:pass){super}
          @remaining_path = rp
          ret
        end
      end
    end

    register_plugin(:pass, Pass)
  end
end
