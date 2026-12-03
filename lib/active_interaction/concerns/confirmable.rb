# frozen_string_literal: true

require 'securerandom'

module ActiveInteraction
  # Adds a two-phase precheck/confirm flow to an interaction. A precheck
  # validates the inputs and evaluates the declared conditions without
  # executing any work, and registers a credential. Confirming that
  # credential re-checks everything against the current state of the world
  # before executing, so changes that happened in between are caught.
  #
  # @example
  #   class RegisterEntry < ActiveInteraction::Base
  #     string :area
  #
  #     precheck_condition :area do
  #       office = Office.find_by(area: area)
  #       errors.add(:area, :not_accepting) unless office&.accepting?
  #       { office_status: office&.status }
  #     end
  #
  #     def execute
  #       Entry.create!(area: area)
  #     end
  #   end
  #
  #   precheck = RegisterEntry.precheck(area: 'west')
  #   confirmation = RegisterEntry.confirm(precheck.token)
  #   confirmation.receipt.result if confirmation.valid?
  module Confirmable
    extend ActiveSupport::Concern

    module ClassMethods # rubocop:disable Style/Documentation
      # Declare a condition that is evaluated during precheck and
      # re-evaluated during confirmation. The block runs in the context of
      # the interaction instance. Add errors to signal that the condition
      # does not hold. The block's return value is captured into the
      # precheck and receipt contexts.
      #
      # @param name [Symbol]
      #
      # @return [Hash{Symbol => Proc}]
      def precheck_condition(name, &block)
        raise ArgumentError, 'precheck_condition requires a block' unless block

        precheck_conditions[name.to_sym] = block
      end

      # Get all the conditions declared on this interaction.
      #
      # @return [Hash{Symbol => Proc}]
      def precheck_conditions
        @_interaction_precheck_conditions ||= {}
      end

      # Validate the inputs and evaluate the conditions without executing.
      # A successful precheck is registered and its {Precheck#token} can be
      # used with {.confirm}.
      #
      # @param input [Hash, ActionController::Parameters]
      #
      # @return [Precheck]
      def precheck(input = {})
        interaction = new(input)
        interaction.valid?

        context = interaction.errors.empty? ? evaluate_precheck_conditions(interaction).first : {}

        Precheck.new(interaction: interaction, context: context).tap do |check|
          register_precheck(check) if check.valid?
        end
      end

      # Confirm a precheck. The validations and conditions are re-evaluated
      # against current state. The interaction is executed at most once per
      # precheck: confirming an already confirmed credential returns the
      # original receipt without executing again.
      #
      # @param token [String, nil]
      #
      # @return [Confirmation]
      def confirm(token)
        check = token.nil? ? nil : precheck_registry[token]
        return unknown_token_confirmation(token) if check.nil?
        return cancelled_confirmation(check) if check.cancelled?
        return already_confirmed_confirmation(check) if check.completed?

        confirm_pending(check)
      end

      # Find a registered precheck by its credential.
      #
      # @param token [String, nil]
      #
      # @return [Precheck, nil]
      def find_precheck(token)
        precheck_registry[token]
      end

      private

      def inherited(klass)
        klass.instance_variable_set(
          :@_interaction_precheck_conditions, precheck_conditions.dup
        )

        super
      end

      def precheck_registry
        @_interaction_precheck_registry ||= {}
      end

      def register_precheck(check)
        check.register!(SecureRandom.hex(16))
        precheck_registry[check.token] = check
      end

      def evaluate_precheck_conditions(interaction)
        context = {}
        failed = []
        precheck_conditions.each do |name, block|
          error_count = interaction.errors.size
          context[name] = interaction.instance_exec(&block)
          failed << name if interaction.errors.size > error_count
        end
        [context, failed]
      end

      def confirm_pending(check)
        interaction = new(check.inputs)
        interaction.valid?
        context, failed = evaluate_precheck_conditions(interaction) if interaction.errors.empty?

        return stale_confirmation(check, interaction, failed || []) unless interaction.errors.empty?

        execute_confirmed(check, interaction, context)
      end

      def execute_confirmed(check, interaction, context)
        interaction.send(:run)
        return failed_confirmation(check, interaction) unless interaction.valid?

        receipt = Receipt.new(
          token: check.token,
          result: interaction.result,
          context: context,
          inputs: interaction.inputs,
          interaction: interaction
        )
        check.complete!(receipt)
        Confirmation.new(
          interaction: interaction, token: check.token, status: :executed, receipt: receipt
        )
      end

      def unknown_token_confirmation(token)
        interaction = new({})
        interaction.errors.add(:base, :precheck_not_found)
        Confirmation.new(interaction: interaction, token: token, status: :unknown_token)
      end

      def cancelled_confirmation(check)
        interaction = new({})
        interaction.errors.add(:base, :precheck_cancelled)
        Confirmation.new(interaction: interaction, token: check.token, status: :cancelled)
      end

      def already_confirmed_confirmation(check)
        Confirmation.new(
          interaction: check.receipt.interaction,
          token: check.token,
          status: :already_confirmed,
          receipt: check.receipt
        )
      end

      def stale_confirmation(check, interaction, failed)
        status = failed.empty? ? :invalid : :stale
        Confirmation.new(
          interaction: interaction,
          token: check.token,
          status: status,
          stale_conditions: failed
        )
      end

      def failed_confirmation(check, interaction)
        Confirmation.new(interaction: interaction, token: check.token, status: :failed)
      end
    end
  end
end
