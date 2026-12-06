require 'rubygems'

class Gem::Mirror
  # A Selection describes a single artifact that was chosen from the real
  # index for a requested target platform.
  #
  # +name+::      gem name
  # +version+::   Gem::Version chosen from the index
  # +platform+::  platform string exactly as recorded in the index
  # +target+::    requested target platform the selection belongs to
  # +fallback+::  true when the target had no matching artifact and the
  #               generic (ruby) artifact was used instead
  class Selection
    attr_reader :name, :version, :platform, :target, :fallback

    def initialize(name, version, platform, target, fallback)
      @name = name
      @version = version
      @platform = platform
      @target = target
      @fallback = fallback
    end

    # true when the artifact matches the requested target platform exactly.
    def exact?
      !@fallback
    end

    # true when the artifact is the generic (ruby) package used because the
    # target platform had no adapted artifact of its own.
    def fallback?
      @fallback
    end

    def filename
      if @platform == Gem::Mirror::RUBY
        "#{@name}-#{@version}.gem"
      else
        "#{@name}-#{@version}-#{@platform}.gem"
      end
    end

    def ==(other)
      other.is_a?(self.class) &&
        name == other.name &&
        version == other.version &&
        platform == other.platform &&
        target == other.target &&
        fallback == other.fallback
    end
    alias eql? ==

    def hash
      [name, version, platform, target, fallback].hash
    end
  end

  # Selector resolves which stable artifacts of every gem should be mirrored
  # for a set of requested target platforms.
  #
  # Input is the raw +[name, version, platform]+ tuples as marshaled into the
  # real repository index. Versions are interpreted as real Gem::Version
  # objects, so prereleases never participate in the ranking and 1.10 ranks
  # above 1.2.
  class Selector
    # Parses the platform list accepted from configuration or the
    # RUBYGEMS_MIRROR_PLATFORMS environment variable. Platforms are separated
    # by commas, whitespace or both. Returns an empty array for nil/blank
    # input.
    def self.parse_platforms(value)
      values =
        if value.respond_to?(:to_ary)
          value.flat_map { |entry| entry.to_s.split(/[\s,]+/) }
        else
          value.to_s.split(/[\s,]+/)
        end

      values.reject(&:empty?).map { |platform| normalize_platform(platform) }.uniq
    end

    # Platforms stored in the index may be String or Gem::Platform objects.
    # Normalize both to the exact string form recorded by the index.
    def self.normalize_platform(platform)
      platform.to_s
    end

    # +specs+::       array of +[name, version, platform]+ index tuples
    # +platforms+::   requested target platform strings
    # +allow_fallback+:: when true, a target without an adapted artifact
    #                  falls back to the generic (ruby) artifact
    def initialize(specs, platforms, allow_fallback)
      @specs = specs
      @platforms = platforms.map { |platform| self.class.normalize_platform(platform) }
      @allow_fallback = allow_fallback
    end

    # Returns the Selection chosen for every gem name on every requested
    # target platform. Each target keeps its own selection rationale even
    # when two targets resolve to the same generic artifact.
    def selections
      candidates = stable_candidates

      @platforms.flat_map do |target|
        candidates.keys.sort.map do |name|
          choose(name, target, candidates)
        end.compact
      end
    end

    private

    # Builds a name -> platform -> candidates map containing only stable
    # releases, so prerelease entries can never influence the ranking.
    def stable_candidates
      candidates = Hash.new { |by_name, name| by_name[name] = Hash.new { |by_platform, platform| by_platform[platform] = [] } }

      @specs.each do |name, version, platform|
        next if version.prerelease?

        platform = self.class.normalize_platform(platform)
        candidates[name][platform] << version
      end

      candidates
    end

    def choose(name, target, candidates)
      target_versions = candidates.fetch(name, {})[target]

      if target_versions && !target_versions.empty?
        version = target_versions.max
        Selection.new(name, version, target, target, false)
      elsif @allow_fallback
        ruby_versions = candidates.fetch(name, {})[RUBY]
        return nil unless ruby_versions && !ruby_versions.empty?

        version = ruby_versions.max
        Selection.new(name, version, RUBY, target, true)
      end
    end
  end
end
