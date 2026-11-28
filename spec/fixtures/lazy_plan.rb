require 'active_support'
require 'active_support/cache'

module LazyPlanCache
  STORE = ActiveSupport::Cache::MemoryStore.new

  class Department
    attr_reader :id

    def initialize(id, name)
      @id = id
      @stored_name = name
      @name_reads = 0
    end

    def name
      @name_reads += 1
      @stored_name
    end

    attr_reader :name_reads
  end

  class User
    attr_reader :id, :department

    def initialize(id, name, department)
      @id = id
      @stored_name = name
      @department = department
      @name_reads = 0
    end

    def name
      @name_reads += 1
      @stored_name
    end

    def department_id
      department.id
    end

    attr_reader :name_reads
  end

  class Plan
    attr_reader :id, :owner, :reviewer

    def initialize(id, title, owner, reviewer)
      @id = id
      @stored_title = title
      @owner = owner
      @reviewer = reviewer
      @title_reads = 0
    end

    def title
      @title_reads += 1
      @stored_title
    end

    def owner_id
      owner.id
    end

    def reviewer_id
      reviewer.id
    end

    attr_reader :title_reads
  end

  class DepartmentSerializer
    include JSONAPI::Serializer

    set_type :department
    attribute :name
    cache_options store: LazyPlanCache::STORE, namespace: 'lazy-plan'
  end

  class UserSerializer
    include JSONAPI::Serializer

    set_type :user
    attribute :name
    belongs_to :department, serializer: DepartmentSerializer, lazy_load_data: true
    cache_options store: LazyPlanCache::STORE, namespace: 'lazy-plan'
  end

  class PlanSerializer
    include JSONAPI::Serializer

    set_type :plan
    attribute :title
    belongs_to :owner, serializer: UserSerializer, lazy_load_data: true
    belongs_to :reviewer, serializer: UserSerializer, lazy_load_data: true
    cache_options store: LazyPlanCache::STORE, namespace: 'lazy-plan'
  end

  class EagerPlanSerializer < PlanSerializer
    belongs_to :owner, serializer: UserSerializer
  end
end
