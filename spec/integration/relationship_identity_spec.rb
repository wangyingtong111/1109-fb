require 'spec_helper'

RSpec.describe JSONAPI::Serializer do
  # Records expose a database id together with a public code. The serializers
  # declare the public identity through `set_id`, so relationship linkage has
  # to match the identity used by the actually selected serializer.
  class IdentityEmployee
    attr_accessor :id, :code, :name

    def initialize(id:, code:, name: 'Employee')
      @id = id
      @code = code
      @name = name
    end
  end

  class IdentityContractor
    attr_accessor :id, :public_token, :name

    def initialize(id:, public_token:, name: 'Contractor')
      @id = id
      @public_token = public_token
      @name = name
    end
  end

  class IdentityEmployeeSerializer
    include JSONAPI::Serializer

    set_type :employee
    set_id :code
    attributes :name
  end

  class IdentityContractorSerializer
    include JSONAPI::Serializer

    set_type :contractor
    set_id :public_token
    attributes :name
  end

  class IdentityDepartment
    attr_accessor :id, :lead

    def initialize(id:, lead:)
      @id = id
      @lead = lead
    end
  end

  class IdentityDepartmentSerializer
    include JSONAPI::Serializer

    set_type :department
    belongs_to :lead, serializer: IdentityEmployeeSerializer
  end

  class IdentityAssignment
    attr_accessor :id, :lead

    def initialize(id:, lead:)
      @id = id
      @lead = lead
    end
  end

  class IdentityAssignmentSerializer
    include JSONAPI::Serializer

    set_type :assignment
    belongs_to(
      :lead,
      polymorphic: {
        IdentityEmployee => :identity_employee,
        IdentityContractor => :identity_contractor
      }
    )
  end

  class IdentityTicket
    attr_accessor :id, :assignee

    def initialize(id:, assignee:)
      @id = id
      @assignee = assignee
    end
  end

  # Public identity is computed from params instead of a fixed method.
  class IdentityParamEmployeeSerializer
    include JSONAPI::Serializer

    set_type :employee
    set_id { |record, params| params[:public] ? record.code : record.id }
    attributes :name
  end

  class IdentityTicketSerializer
    include JSONAPI::Serializer

    set_type :ticket
    belongs_to :assignee, serializer: IdentityParamEmployeeSerializer
  end

  # Legacy association that only stores the foreign key and never loads the
  # target object. An explicit id method keeps the object-free fast path.
  class IdentityLegacyDepartment
    attr_reader :id, :lead_id

    def initialize(id:, lead_id:)
      @id = id
      @lead_id = lead_id
    end

    def lead
      raise 'the target object must not be loaded on the explicit fast path'
    end
  end

  class IdentityLegacyDepartmentSerializer
    include JSONAPI::Serializer

    set_type :department
    belongs_to(
      :lead,
      id_method_name: :lead_id,
      serializer: IdentityEmployeeSerializer
    )
  end

  class IdentityExplicitDepartment
    attr_accessor :id, :lead, :lead_id

    def initialize(id:, lead:)
      @id = id
      self.lead = lead
    end

    def lead=(record)
      @lead = record
      @lead_id = record.id
    end
  end

  class IdentityExplicitDepartmentSerializer
    include JSONAPI::Serializer

    set_type :department
    belongs_to(
      :lead,
      id_method_name: :lead_id,
      serializer: IdentityEmployeeSerializer
    )
  end

  let(:employee) { IdentityEmployee.new(id: 9, code: 'U-7') }
  let(:contractor) { IdentityContractor.new(id: 55, public_token: 'C-99') }

  describe 'default relationship identity' do
    let(:serialized) do
      IdentityDepartmentSerializer.new(
        IdentityDepartment.new(id: 1, lead: employee),
        include: [:lead]
      ).serializable_hash.as_json
    end

    it 'uses the public code in the linkage' do
      expect(serialized['data'])
        .to have_relationship('lead')
        .with_data('id' => 'U-7', 'type' => 'employee')
    end

    it 'uses the same public code in the included record' do
      expect(serialized['included'])
        .to include(have_type('employee').and(have_id('U-7')))
    end

    it 'keeps linkage and included on a single identity' do
      linkage_id = serialized['data']['relationships']['lead']['data']['id']
      included_ids = serialized['included'].map { |record| record['id'] }

      expect(included_ids).to include(linkage_id)
      expect(linkage_id).not_to eq('9')
    end
  end

  describe 'polymorphic relationship identity' do
    it 'dispatches the employee type and code based identity' do
      serialized = IdentityAssignmentSerializer.new(
        IdentityAssignment.new(id: 2, lead: employee),
        include: [:lead]
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('lead')
        .with_data('id' => 'U-7', 'type' => 'employee')
      expect(serialized['included'])
        .to include(have_type('employee').and(have_id('U-7')))
    end

    it 'dispatches the contractor type and token based identity' do
      serialized = IdentityAssignmentSerializer.new(
        IdentityAssignment.new(id: 3, lead: contractor),
        include: [:lead]
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('lead')
        .with_data('id' => 'C-99', 'type' => 'contractor')
      expect(serialized['included'])
        .to include(have_type('contractor').and(have_id('C-99')))
    end
  end

  describe 'params based identity' do
    let(:ticket) { IdentityTicket.new(id: 3, assignee: employee) }

    it 'passes params to the real relationship serializer in linkage and included' do
      serialized = IdentityTicketSerializer.new(
        ticket,
        include: [:assignee],
        params: { public: true }
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('assignee')
        .with_data('id' => 'U-7', 'type' => 'employee')
      expect(serialized['included'])
        .to include(have_type('employee').and(have_id('U-7')))
    end

    it 'recomputes the identity when params change' do
      serialized = IdentityTicketSerializer.new(
        ticket,
        include: [:assignee],
        params: { public: false }
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('assignee')
        .with_data('id' => '9', 'type' => 'employee')
      expect(serialized['included'])
        .to include(have_type('employee').and(have_id('9')))
    end
  end

  describe 'explicit relationship id' do
    it 'keeps the fast path available without loading the target object' do
      serialized = IdentityLegacyDepartmentSerializer.new(
        IdentityLegacyDepartment.new(id: 4, lead_id: 9)
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('lead')
        .with_data('id' => '9', 'type' => 'employee')
    end

    it 'still honors the explicit override as a control case' do
      serialized = IdentityExplicitDepartmentSerializer.new(
        IdentityExplicitDepartment.new(id: 5, lead: employee),
        include: [:lead]
      ).serializable_hash.as_json

      expect(serialized['data'])
        .to have_relationship('lead')
        .with_data('id' => '9', 'type' => 'employee')
      expect(serialized['included'])
        .to include(have_type('employee').and(have_id('U-7')))
    end
  end

  describe 'missing public identity' do
    let(:ghost) { IdentityEmployee.new(id: 9, code: nil) }

    it 'raises the same mandatory identity error from the linkage path' do
      expect do
        IdentityDepartmentSerializer.new(
          IdentityDepartment.new(id: 6, lead: ghost)
        ).serializable_hash
      end.to raise_error(FastJsonapi::MandatoryField, /mandatory field/)
    end

    it 'raises the same mandatory identity error from the included path' do
      expect do
        IdentityDepartmentSerializer.new(
          IdentityDepartment.new(id: 6, lead: ghost),
          include: [:lead]
        ).serializable_hash
      end.to raise_error(FastJsonapi::MandatoryField, /mandatory field/)
    end

    it 'never exposes the internal id through an empty identity' do
      expect do
        IdentityDepartmentSerializer.new(
          IdentityDepartment.new(id: 6, lead: ghost)
        ).serializable_hash
      end.to raise_error(FastJsonapi::MandatoryField) { |error| expect(error.message).not_to include('"9"') }
    end
  end
end
