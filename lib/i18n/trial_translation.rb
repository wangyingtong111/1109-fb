# frozen_string_literal: true

module I18n
  # The result of a trial translation (see I18n.trial_translate).
  #
  # Carries the translated text (with the original placeholders kept where
  # interpolation values were missing) plus the missing interpolation
  # variables, located per node, so that e.g. a copy approval page can point
  # at the exact spots that still need values.
  class TrialTranslation
    # The translated string, hash or array. Placeholders whose values were
    # not given are kept as-is (e.g. "%{name}").
    attr_reader :text

    # A hash mapping the path of each node with missing interpolation
    # variables to the names of those variables, e.g.
    #
    #   { [:body] => [:name], [:buttons, 1] => [:order] }
    #
    # A variable used multiple times in the same node is listed once, while
    # variables missing in different nodes are listed per node. Only nodes
    # with missing variables are included.
    attr_reader :missing

    def initialize(text, missing)
      @text = text
      @missing = missing
    end

    # True if any interpolation variables were missing.
    def missing?
      !missing.empty?
    end
  end
end
