module FriendlyId
  # A FriendlyId slug stored in an external table.
  #
  # @see FriendlyId::History
  class Slug < ActiveRecord::Base
    belongs_to :sluggable, polymorphic: true

    attr_writer :effective_until, :effective_until_known, :history_terminal

    def sluggable
      sluggable_type.constantize.unscoped { super }
    end

    def to_param
      slug
    end

    # The first moment at which this slug occurrence was effective.
    #
    # FriendlyId's stock history table stores this in `created_at`. Applications
    # which have added an explicit `valid_from` column can use that instead.
    def effective_from
      optional_time_attribute(:valid_from) ||
        optional_time_attribute(:effective_from) ||
        optional_time_attribute(:created_at)
    end
    alias valid_from effective_from

    # The first moment at which this slug occurrence stopped being effective.
    #
    # For legacy history rows this is derived from the next occurrence for the
    # same sluggable. It remains nil for the currently effective occurrence.
    def effective_until
      explicit = optional_time_attribute(:valid_to) || optional_time_attribute(:valid_until)
      explicit || @effective_until
    end
    alias valid_until effective_until
    alias valid_to effective_until

    # Whether FriendlyId can determine when this occurrence stopped, either from
    # an explicit end time, the next occurrence, or because it is still current.
    def effective_until_known?
      explicit = optional_time_attribute(:valid_to) || optional_time_attribute(:valid_until)
      return true unless explicit.nil?
      return @effective_until_known if defined?(@effective_until_known)
      false
    end

    # Whether this occurrence was effective at the supplied time.
    def effective_at?(time)
      return false if time.nil? || effective_from.nil?

      starts_at = effective_from
      return false if starts_at > time

      ends_at = effective_until
      return time < ends_at if ends_at

      effective_until_known?
    end
    alias valid_at? effective_at?

    # Whether this occurrence has all of the timing information needed to
    # explain a historical lookup.
    def complete?
      !effective_from.nil? && effective_until_known?
    end

    # Whether this occurrence is the last known occurrence for its sluggable.
    def terminal?
      !!@history_terminal
    end

    # A stable description of the timing information available for this row.
    def temporal_status
      if effective_from.nil?
        :missing_start
      elsif !effective_until_known?
        :missing_end
      elsif terminal?
        :current
      else
        :complete
      end
    end

    def assign_history_window(ends_at, known: true, terminal: false)
      @effective_until = ends_at
      @effective_until_known = known
      @history_terminal = terminal
      self
    end

    private

    def optional_time_attribute(name)
      name = name.to_s
      return nil unless self.class.column_names.include?(name)
      self[name]
    end
  end
end
