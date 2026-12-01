$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

module Trace2
  def to_s
    unless @traced2
      @traced2 = true
      puts "AttachmentBody#to_s triggered:"
      caller.first(14).each { |c| puts "  #{c}" }
    end
    super
  end
end
Mail::AttachmentBody.prepend(Trace2)

m = Mail.new
m.attachments["r.bin"] = { content: StringIO.new("xyz") }
puts "attach assigned; now reading"
att = m.attachments[0]
puts "done; materialized=#{att.body.raw_source.materialized? rescue "n/a"}"
