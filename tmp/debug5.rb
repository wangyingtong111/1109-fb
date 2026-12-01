$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

module Trace
  def to_s
    if !@traced
      @traced = true
      puts "AttachmentBody#to_s triggered:"
      caller.first(12).each { |c| puts "  #{c}" }
    end
    super
  end
end
Mail::AttachmentBody.prepend(Trace)

reg = Mail::OneShotBodyRegistry.new
p = Mail::Part.new(:body => Mail::AttachmentBody.new(StringIO.new("xyz"), reg, "tok"), :content_type => "application/octet-stream")
