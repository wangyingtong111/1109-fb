# a review case can be closed either by a manual signature or automatically
# by supplementary evidence - both branches lead to the same state
class ReviewCase
  include AASM

  attr_reader :log
  attr_writer :signed, :supplementary_evidence

  aasm :whiny_transitions => false do
    state :pending, :initial => true
    state :filed
    state :archived

    event :approve do
      transitions :from => :pending, :to => :filed, :guard => :signed,
                  :branch => :manual_signature, :after => :log_manual_signature
      transitions :from => :pending, :to => :filed, :guard => :supplementary_evidence,
                  :branch => :auto_evidence, :after => :log_auto_evidence
    end

    event :archive do
      transitions :from => :filed, :to => :archived, :guard => :signed,
                  :branch => :manual_signature, :after => :log_manual_signature
      transitions :from => :filed, :to => :archived, :guard => :supplementary_evidence,
                  :branch => :auto_evidence, :after => :log_auto_evidence
    end
  end

  def initialize
    @log = []
  end

  def signed
    !!@signed
  end

  def supplementary_evidence
    !!@supplementary_evidence
  end

  def log_manual_signature
    @log << :manual_signature
  end

  def log_auto_evidence
    @log << :auto_evidence
  end
end
