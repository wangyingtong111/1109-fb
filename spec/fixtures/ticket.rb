class Ticket
  attr_accessor :id, :subject, :duplicate_of, :related_ticket, :related_ticket_ids

  def initialize(id: nil, subject: nil)
    @id = id
    @subject = subject
  end

  # An unsaved ticket has no persisted id yet.
  def persisted?
    !id.nil?
  end
end

class TicketSerializer
  include JSONAPI::Serializer

  set_type :ticket

  attributes :subject

  # Block + proc serializer keeps the associated object around, so an unsaved
  # referenced ticket can be linked through its document-local identifier.
  has_one :duplicate_of, serializer: ->(object, _params) { TicketSerializer } do |record|
    record.duplicate_of
  end

  has_many :related_tickets, serializer: ->(object, _params) { TicketSerializer } do |record|
    Array(record.related_ticket_ids)
  end
end
