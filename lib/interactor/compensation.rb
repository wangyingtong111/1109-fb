module Interactor
  # Internal: Interactor::Compensation runs compensations registered via the
  # "compensate" method when an interactor is rolled back. It is prepended to
  # interactor classes so that registered compensations run before any custom
  # "rollback" method, which continues to work unchanged.
  module Compensation
    # Internal: Run registered compensations in reverse order of registration
    # and then invoke the interactor's own "rollback" method. Each registered
    # compensation is run at most once, whether the interactor failed partway
    # through invocation or is rolled back after succeeding.
    #
    # Returns nothing.
    def rollback
      run_compensations
      super
    end
  end
end
