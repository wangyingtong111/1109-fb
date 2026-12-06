require "execjs/module"
require "execjs/runtimes"
require "execjs/workspace"

module ExecJS
  def self.runtime
    @runtime ||= Runtimes.autodetect
  end
end
