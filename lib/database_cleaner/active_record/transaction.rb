module DatabaseCleaner
  module ActiveRecord
    # Wraps the transaction strategy so that every #start records the exact
    # connection it leased and the exact transaction boundary it opened.
    #
    # Parallel test cases share one connection pool but each owns a distinct
    # session. #clean rolls back only the boundaries recorded by this strategy
    # instance, so ending one case never rolls back another case's transaction
    # on another pooled connection (or an outer transaction on the same one).
    class Transaction < Base
      # One cleanup round started by a single #start call.
      class Session
        attr_reader :id, :connection, :boundary, :thread

        def initialize(id, connection, boundary)
          @id = id
          @connection = connection
          @boundary = boundary
          @thread = Thread.current
          @mutex = Mutex.new
          @closed = false
        end

        def closed?
          @closed
        end

        # Rolls back only this session's boundary and returns the leased
        # connection to the pool exactly once. Closing is idempotent so a
        # repeated #clean cannot roll the same boundary twice.
        def close(pool)
          @mutex.synchronize do
            return if @closed

            begin
              rollback_owned_boundary
            ensure
              return_lease(pool)
              @closed = true
            end
          end
        end

        private

        def rollback_owned_boundary
          connection.lock.synchronize do
            if boundary && boundary_still_open?
              # Roll back the precise Transaction object returned by
              # begin_transaction: a root transaction is fully rolled back,
              # while a nested savepoint only rolls back to that savepoint and
              # leaves any caller-owned outer transaction intact.
              connection.rollback_transaction(boundary)
            elsif connection.open_transactions > 0
              connection.rollback_transaction
            end
          end
        end

        def boundary_still_open?
          return true unless boundary.respond_to?(:closed?)
          !boundary.closed?
        end

        def return_lease(pool)
          if pool.respond_to?(:active_connection?) && pool.active_connection? == connection
            pool.release_connection
          else
            # The session may be ended from an orchestrator thread that does
            # not hold the lease itself; return the checked-out connection
            # directly instead of releasing that other thread's lease.
            pool.checkin(connection)
          end
        rescue StandardError
          # Lease bookkeeping must not mask the rollback outcome.
        end
      end

      def initialize(*args)
        super(*args)
        @sessions = []
        @sessions_mutex = Mutex.new
        @session_sequence = 0
      end

      def start
        connection = acquire_connection

        # Hack to make sure that the connection is properly set up before cleaning
        connection.transaction {}

        register_session(connection)
      end

      def clean
        sessions = closable_sessions

        first_error = nil
        sessions.reverse_each do |session|
          begin
            session.close(connection_class.connection_pool)
          rescue => error
            first_error ||= annotate_error(error, session)
          ensure
            remove_session(session)
          end
        end

        raise first_error if first_error
      end

      # The sessions still registered with this strategy instance.
      def sessions
        @sessions_mutex.synchronize { @sessions.dup }
      end

      # How many sessions have actually been started by this strategy.
      def started_session_count
        @sessions_mutex.synchronize { @session_sequence }
      end

      private

      def acquire_connection
        if ::ActiveRecord.version >= Gem::Version.new("7.2")
          connection_class.connection_pool.lease_connection
        else
          connection_class.connection
        end
      end

      def register_session(connection)
        session_id = @sessions_mutex.synchronize do
          @session_sequence += 1
        end

        # When the connection already carries a caller-owned transaction, mark
        # the current boundary dirty so Active Record models the new boundary as
        # an explicit savepoint instead of a restart-parent that would restart
        # (and therefore wipe) the outer transaction on rollback.
        connection.lock.synchronize do
          current_transaction = connection.current_transaction
          if connection.open_transactions.positive? && current_transaction.respond_to?(:dirty!)
            current_transaction.dirty!
          end
        end

        boundary = connection.begin_transaction(joinable: false)
        session = Session.new(session_id, connection, boundary)

        @sessions_mutex.synchronize { @sessions << session }
        session
      end

      def closable_sessions
        @sessions_mutex.synchronize do
          active_sessions = @sessions.reject(&:closed?)
          owned_by_current_thread = active_sessions.select { |session| session.thread == Thread.current }
          return owned_by_current_thread unless owned_by_current_thread.empty?

          # A dedicated strategy instance can be started on a worker thread and
          # ended by an orchestrator thread. Honor that single-session handoff.
          # The fallback is deliberately disabled once several sessions exist:
          # a shared instance serving parallel cases must never let a repeated
          # clean reclaim a session that another case still owns.
          active_sessions.size == 1 && @session_sequence == 1 ? active_sessions : []
        end
      end

      def remove_session(session)
        @sessions_mutex.synchronize { @sessions.delete(session) }
      end

      def annotate_error(error, session)
        annotated = error.exception(
          "[DatabaseCleaner::ActiveRecord::Transaction session ##{session.id} on " \
          "connection #{session.connection.object_id}] #{error.class}: #{error.message}"
        )
        annotated.set_backtrace(error.backtrace) if error.respond_to?(:backtrace) && error.backtrace
        annotated
      rescue StandardError
        error
      end
    end
  end
end
