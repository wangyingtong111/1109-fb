require "test_helper"

class Noticed::CoderTest < ActiveSupport::TestCase
  test "load keeps whole-params fallback for missing records" do
    account = accounts(:one)
    serialized = Noticed::Coder.dump(title: "Ready", link: account)
    account.destroy!

    result = Noticed::Coder.load(serialized)
    assert_equal "Couldn't find Account with 'id'=#{account.id}", result[:noticed_error]
    assert_equal serialized, result[:original_params]
  end

  test "load_partial deserializes readable params and wraps the missing record" do
    user = users(:one)
    account = accounts(:one)
    serialized = Noticed::Coder.dump(title: "Ready", link: user, record: account)
    user.destroy!

    result = Noticed::Coder.load_partial(serialized)
    assert_equal "Ready", result[:title]
    assert_equal account, result[:record]

    link = result[:link]
    assert_kind_of Noticed::Coder::UnreadableValue, link
    assert_kind_of ActiveRecord::RecordNotFound, link.error
    assert_equal({"_aj_globalid" => "gid://dummy/User/#{user.id}"}, link.original_value)
  end

  test "load_partial keeps distinct error paths for missing records and invalid types" do
    user = users(:one)
    serialized = Noticed::Coder.dump(link: user)
    serialized["broken"] = {"_aj_serialized" => "Noticed::BogusSerializer", "value" => "1"}
    user.destroy!

    result = Noticed::Coder.load_partial(serialized)
    assert_kind_of ActiveRecord::RecordNotFound, result[:link].error
    assert_kind_of ArgumentError, result["broken"].error
    assert_not_equal result[:link].error.class, result["broken"].error.class
  end

  test "load_partial round-trips numbers, symbol keys, and time values" do
    time = Time.utc(2026, 12, 4, 12, 0, 0)
    serialized = Noticed::Coder.dump("title" => "Ready", count: 3, happened_at: time)

    result = Noticed::Coder.load_partial(serialized)
    assert_equal "Ready", result["title"]
    assert_equal 3, result[:count]
    assert_equal time, result[:happened_at]
  end

  test "unreadable value exposes safe display text" do
    user = users(:one)
    serialized = Noticed::Coder.dump(link: user)
    user.destroy!

    link = Noticed::Coder.load_partial(serialized)[:link]
    assert_equal link.error.message, link.to_s
  end

  test "unreadable value can be resolved after the record is restored" do
    user = users(:one)
    serialized = Noticed::Coder.dump(link: user)
    user_id = user.id
    user.destroy!

    link = Noticed::Coder.load_partial(serialized)[:link]
    assert_same link, link.resolve

    restored = User.create!(id: user_id, email: "restored@example.org")
    assert_equal restored, link.resolve
  end

  test "partial coder can be opted into for serialized attributes" do
    user = users(:one)
    serialized = Noticed::Coder::Partial.dump(title: "Ready", link: user)
    user.destroy!

    result = Noticed::Coder::Partial.load(serialized)
    assert_equal "Ready", result[:title]
    assert_kind_of Noticed::Coder::UnreadableValue, result[:link]
  end

  test "load_partial returns nil for nil data" do
    assert_nil Noticed::Coder.load_partial(nil)
  end
end
