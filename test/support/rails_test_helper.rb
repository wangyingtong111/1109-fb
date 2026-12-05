# typed: true
# frozen_string_literal: true

require "rails"
require "rbconfig"

# On Windows there is no system-wide zoneinfo in TZInfo's default search path.
# RubyInstaller ships one under the bundled MSYS2 toolchain, so point TZInfo
# at it when the default locations are missing. This is a no-op on other
# platforms where /usr/share/zoneinfo is present.
if Gem.win_platform?
  require "tzinfo"

  msys_zoneinfo = File.join(RbConfig::TOPDIR, "msys64", "ucrt64", "share", "zoneinfo")
  if File.exist?(File.join(msys_zoneinfo, "zone.tab"))
    TZInfo::DataSource.set(:zoneinfo, msys_zoneinfo)
  end
end

class Dummy < Rails::Application
  class << self
    def skeleton(*path)
      ROOT.join("test", "fixtures", "skeleton", *path).to_s
    end
  end

  config.autoloader = :zeitwerk
  config.eager_load = false
  config.eager_load_paths    = [skeleton("components", "platform", "app", "models")]
  config.autoload_paths      = [skeleton("components", "sales", "app", "models")]
  config.autoload_once_paths = [
    skeleton("components", "timeline", "app", "models"),
    skeleton("components", "timeline", "app", "models", "concerns"),
    skeleton("vendor", "cache", "gems", "example", "models"),
  ]
  config.root = skeleton(".")
  config.logger = Logger.new(File::NULL)
end

Rails.application.initialize!
