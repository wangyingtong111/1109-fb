class StateSpecificPermittedInspectionExample
  include AASM

  attr_accessor :approved, :submitted_count

  aasm do
    state :draft, :initial => true
    state :filed

    event :submit, :after => :record_submission do
      transitions :from => :draft, :to => :filed, :guard => :approved?
    end
  end

  def approved?
    !!approved
  end

  def record_submission
    self.submitted_count = submitted_count.to_i + 1
  end
end
