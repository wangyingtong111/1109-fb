class AddDeliveryReceiptToNoticedNotifications < ActiveRecord::Migration[6.1]
  def change
    add_column :noticed_notifications, :delivery_receipt, :json
  end
end
