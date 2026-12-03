# frozen_string_literal: true

module ActiveInteraction
  # The record of a confirmed precheck. It ties the conditions that held at
  # confirmation time to the result of the execution they allowed.
  class Receipt
    # @return [String] The credential of the confirmed precheck.
    attr_reader :token

    # @return [Object] The value returned by the interaction's execution.
    attr_reader :result

    # @return [Hash] The values captured from the conditions when they were
    #   last evaluated before execution.
    attr_reader :context

    # @return [Inputs] The inputs the execution ran with.
    attr_reader :inputs

    # @return [Base] The interaction instance that was executed.
    attr_reader :interaction

    # @param token [String]
    # @param result [Object]
    # @param context [Hash]
    # @param inputs [Inputs]
    # @param interaction [Base]
    def initialize(token:, result:, context:, inputs:, interaction:)
      @token = token
      @result = result
      @context = context
      @inputs = inputs
      @interaction = interaction
    end
  end
end
