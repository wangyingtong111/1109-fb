class StateWithAliasesExample
  include AASM

  aasm :column => :status do
    state :open, :initial => true
    state :closed, :aliases => [:archived]

    event :close do
      transitions :from => :open, :to => :closed
    end
  end

  attr_accessor :status

  def initialize(status = nil)
    @status = status
  end
end
