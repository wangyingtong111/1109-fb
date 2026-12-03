module Noticed
  # Persists the effective delivery configuration on a job so later changes to
  # the notifier class do not alter work that was already prepared.
  module ConfigSnapshot
    attr_accessor :noticed_config_snapshot

    def serialize
      data = super
      data["noticed_config"] = noticed_config_snapshot if noticed_config_snapshot
      data
    end

    def deserialize(job_data)
      super
      @noticed_config_snapshot = job_data["noticed_config"] || job_data[:noticed_config]
    end

    def noticed_config_sources
      snapshot = noticed_config_snapshot
      return {} unless snapshot

      snapshot["sources"] || snapshot[:sources] || {}
    end

    def noticed_config
      snapshot = noticed_config_snapshot
      return unless snapshot

      values = snapshot["values"] || snapshot[:values] || {}
      ActiveSupport::HashWithIndifferentAccess.new(values)
    end

    def noticed_config_dynamic_keys
      snapshot = noticed_config_snapshot
      return [] unless snapshot

      (snapshot["dynamic"] || snapshot[:dynamic] || []).map(&:to_sym)
    end

    def resolved_config(base)
      snapshot = noticed_config_snapshot
      return base unless snapshot

      values = snapshot["values"] || snapshot[:values] || {}
      dynamic = noticed_config_dynamic_keys
      config = ActiveSupport::HashWithIndifferentAccess.new(values)

      dynamic.each do |key|
        key = key.to_sym
        config[key] = base[key] if base.key?(key)
      end

      config
    end
  end
end
