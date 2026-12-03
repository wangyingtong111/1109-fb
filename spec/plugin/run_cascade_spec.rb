require_relative "../spec_helper"

describe "run_cascade plugin" do
  # Application that explicitly declines the ids it does not handle, and
  # returns a genuine business 404 (with its own body and header) for the
  # ids it owns.
  new_app = Class.new(Roda) do
    plugin :run_cascade
    route do |r|
      r.on :id do |id|
        r.delegate unless id == "y"
        r.halt [404, {"content-type" => "text/plain", "x-business" => "new-empty"}, ["new 404: #{id}"]]
      end
    end
  end

  # Older application that only serves archived ids and declines anything
  # else, so that the host can fall through to its own default response.
  old_app = Class.new(Roda) do
    plugin :run_cascade
    route do |r|
      r.is :id do |id|
        r.delegate unless id == "x"
        "archived #{id}"
      end
    end
  end

  it "continues routing when the dispatched app explicitly declines" do
    app(:run_cascade) do |r|
      r.on "report" do
        r.run new_app
        r.run old_app
      end
    end

    status("/report/x").must_equal 200
    body("/report/x").must_equal "archived x"
  end

  it "keeps a genuine 404 from the dispatched app without trying the next app" do
    called = []
    older = old_app
    tracker = proc do |env|
      called << true
      older.call(env)
    end

    app(:run_cascade) do |r|
      r.on "report" do
        r.run new_app
        r.run tracker
      end
    end

    res = req("/report/y")
    res[0].must_equal 404
    res[1]["x-business"].must_equal "new-empty"
    body("/report/y").must_equal "new 404: y"
    called.must_equal []
  end

  it "falls back to the parent route default response when every app declines" do
    app(:run_cascade) do |r|
      r.on "report" do
        r.run new_app
        r.run old_app
      end
    end

    status("/report/z").must_equal 404
    body("/report/z").must_equal ""
  end

  it "uses the cascade header rather than the status code as the hand-off signal" do
    decline_app = proc { [200, {"x-cascade" => "pass"}, ["ignored"]] }
    keep_app = proc { [404, {"content-type" => "text/plain"}, ["real not found"]] }

    app(:run_cascade) do |r|
      r.run decline_app
      r.run keep_app
      "unreached"
    end

    res = req
    res[0].must_equal 404
    body.must_equal "real not found"
    res[1].key?("x-cascade").must_equal false
  end

  it "closes the body of a declined response before continuing" do
    closed = false
    body_obj = Object.new
    body_obj.define_singleton_method(:each) { |&b| b.call("ignored") }
    body_obj.define_singleton_method(:close) { closed = true }
    decline_app = proc { [404, {"x-cascade" => "pass"}, body_obj] }

    app(:run_cascade) do |r|
      r.run decline_app
      "after decline"
    end

    body.must_equal "after decline"
    closed.must_equal true
  end

  it "does not close the body of a response that is returned" do
    closed = false
    body_obj = Object.new
    body_obj.define_singleton_method(:each) { |&b| b.call("kept") }
    body_obj.define_singleton_method(:close) { closed = true }
    keep_app = proc { [200, {}, body_obj] }

    app(:run_cascade) do |r|
      r.run keep_app
      "unreached"
    end

    res = req
    returned = +""
    res[2].each { |chunk| returned << chunk }
    returned.must_equal "kept"
    closed.must_equal false
  end

  it "presents the mounted path to each app while keeping the parent path intact" do
    seen = nil
    probe = proc do |env|
      seen = [env["SCRIPT_NAME"].dup, env["PATH_INFO"].dup]
      [200, {}, ["ok"]]
    end

    app(:run_cascade) do |r|
      r.on "report" do
        r.run probe
      end
    end

    env = {"REQUEST_METHOD" => "GET", "SCRIPT_NAME" => "", "PATH_INFO" => "/report/x"}
    _req(app, env)
    seen.must_equal ["/report", "/x"]
    env["SCRIPT_NAME"].must_equal ""
    env["PATH_INFO"].must_equal "/report/x"
  end

  it "restores the parent path immediately after a declined run" do
    decline_app = Class.new(Roda) do
      plugin :run_cascade
      route { |r| r.delegate }
    end
    parent_view = nil

    app(:run_cascade) do |r|
      r.on "report" do
        r.run decline_app
        parent_view = [r.script_name.dup, r.path_info.dup, r.remaining_path.dup]
        "parent handled"
      end
    end

    body("/report/x").must_equal "parent handled"
    parent_view.must_equal ["", "/report/x", "/x"]
  end

  it "restores routing state so the parent keeps matching after a decline" do
    app(:run_cascade) do |r|
      r.on "report" do
        r.run new_app
        "parent report branch"
      end
    end

    body("/report/x").must_equal "parent report branch"
    body("/report/y").must_equal "new 404: y"
  end

  it "yields returned responses to the optional block" do
    keep_app = proc { [201, {}, ["created"]] }

    app(:run_cascade) do |r|
      r.run(keep_app) { |response| response[0] = 200 }
    end

    status.must_equal 200
    body.must_equal "created"
  end

  it "does not invoke the block for a declined response" do
    decline_app = proc { [404, {"x-cascade" => "pass"}, []] }
    block_called = false

    app(:run_cascade) do |r|
      r.run(decline_app) { block_called = true }
      "after decline"
    end

    body.must_equal "after decline"
    block_called.must_equal false
  end

  it "leaves ordinary r.run status semantics unchanged for callers without the plugin" do
    not_found_app = proc { [404, {"content-type" => "text/plain"}, ["direct 404"]] }

    app do |r|
      r.run not_found_app
      "unreached"
    end

    status.must_equal 404
    body.must_equal "direct 404"
  end

  it "has r.delegate produce the documented cascade response" do
    app(:run_cascade) do |r|
      r.on "defer" do
        r.delegate
      end
    end

    res = req("/defer")
    res[0].must_equal 404
    res[1]["x-cascade"].must_equal "pass"
  end

  it "works when the applications are frozen" do
    decline_app = Class.new(Roda) do
      plugin :run_cascade
      route { |r| r.delegate }
    end
    keep_app = Class.new(Roda) do
      route { |_| "kept" }
    end

    host_app = app(:run_cascade) do |r|
      r.on "report" do
        r.run decline_app
        r.run keep_app
      end
    end

    decline_app.freeze
    keep_app.freeze
    host_app.freeze

    body("/report/x").must_equal "kept"
  end
end
