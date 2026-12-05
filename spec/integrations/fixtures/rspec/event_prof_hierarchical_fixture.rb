# frozen_string_literal: true

$LOAD_PATH.unshift File.expand_path("../../../../../lib", __FILE__)
require "active_support"
require "test-prof"

TestProf::EventProf.configure do |config|
  config.hierarchical = true
end

module Instrumenter
  def self.notify(event = "test.event", time = 0)
    ActiveSupport::Notifications.publish(
      event,
      0,
      time
    )
  end
end

module FiberStore
  class << self
    attr_accessor :fiber
  end
end

describe "Something" do
  it "invokes once" do
    Instrumenter.notify "test.event", 0.1
    expect(true).to eq true
  end

  context "nested" do
    around do |example|
      fiber = Fiber.new { Instrumenter.notify "test.event", 0.05 }
      TestProf::EventProf.handoff_context(fiber)
      fiber.resume
      example.run
    end

    it "invokes in a fiber" do
      expect(true).to eq true
    end
  end

  it "invokes again" do
    Instrumenter.notify "test.event", 0.15
    expect(true).to eq true
  end
end

describe "Stale" do
  context "nested" do
    around do |example|
      FiberStore.fiber = Fiber.new { Instrumenter.notify "test.event", 0.07 }
      TestProf::EventProf.handoff_context(FiberStore.fiber)
      example.run
    end

    it "hands off its context" do
      expect(true).to eq true
    end
  end

  context "nested" do
    it "invokes in a new round" do
      Instrumenter.notify "test.event", 0.02
      expect(true).to eq true
    end
  end

  it "receives a late notification from the previous round" do
    FiberStore.fiber.resume
    Instrumenter.notify "test.event", 0.03
    expect(true).to eq true
  end
end
