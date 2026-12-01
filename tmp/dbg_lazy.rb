$LOAD_PATH.unshift("lib")
require "mail"

Mail::Message.class_eval do
  alias_method :orig_body_lazy, :body_lazy
  def body_lazy(value)
    if value.is_a?(Mail::AttachmentBody)
      puts "body_lazy AttachmentBody; has_cte=#{has_content_transfer_encoding?} cte=#{header[:content_transfer_encoding].inspect rescue "err"}"
    end
    orig_body_lazy(value)
    if value.is_a?(Mail::AttachmentBody)
      puts "after: body.encoding=#{@body.encoding.inspect} body_raw=#{@body_raw.class}"
    end
  end
end

m4 = Mail.new
m4.attachments["x.png"] = { content: "hello", encoding: "base64", mime_type: "image/png" }
