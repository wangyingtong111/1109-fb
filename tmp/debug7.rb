$LOAD_PATH.unshift("lib")
require "mail"
require "stringio"

Mail::Message.class_eval do
  alias_method :orig_process_body_raw, :process_body_raw
  def process_body_raw
    if @body_raw.is_a?(Mail::AttachmentBody)
      puts "process_body_raw for AttachmentBody:"
      caller.first(10).each { |c| puts "  #{c}" }
    end
    orig_process_body_raw
  end
end

m2 = Mail.new
m2.attachments["r.bin"] = { content: StringIO.new("x") }
att2 = m2.attachments[0]
puts "body_raw=#{att2.instance_variable_get(:@body_raw).class}"
