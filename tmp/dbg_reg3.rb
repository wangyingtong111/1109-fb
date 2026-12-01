$LOAD_PATH.unshift("lib")
require "mail"

Mail::AttachmentsList.class_eval do
  alias_method :orig_init, :initialize
  def initialize(parts_list)
    puts "AL init parts_list class=#{parts_list.class} responds=#{parts_list.respond_to?(:one_shot_body_registry)}"
    orig_init(parts_list)
    puts "AL registry=#{@one_shot_registry.object_id} parts registry=#{parts_list.one_shot_body_registry.object_id rescue "n/a"}"
  end
end

m = Mail.new
m.attachments
