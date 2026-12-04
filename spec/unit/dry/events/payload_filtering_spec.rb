# frozen_string_literal: true

require "dry/events"

RSpec.describe "Payload filtering" do
  subject(:publisher) do
    Class.new {
      include Dry::Events::Publisher[:payload_filtering_publisher]
    }.new
  end

  before do
    publisher.register_event(
      :route,
      target: {zone: "east", group: "classic"}
    )
  end

  it "filters against the resolved event payload" do
    seen = []

    publisher.subscribe(:route, target: {zone: "east"}) do |event|
      seen << [event[:target][:zone], event[:target][:group]]
    end

    publisher.publish(:route)
    publisher.publish(:route, target: {group: "new"})

    expect(seen).to eql([["east", "classic"], ["east", "new"]])
  end

  it "merges sibling defaults and preserves an explicit nil override" do
    seen = []

    publisher.subscribe(:route, target: {zone: "east"}) do |event|
      seen << [:east, event[:target][:group]]
    end

    publisher.subscribe(:route, target: {zone: nil}) do |event|
      seen << [:nil, event[:target][:group]]
    end

    publisher.publish(:route, target: {group: "new"})
    publisher.publish(:route, target: {zone: nil, group: "new"})

    expect(seen).to eql([[:east, "new"], [:nil, "new"]])
  end

  it "can still filter against the raw publish parameters" do
    matched = []
    skipped = []

    publisher.subscribe(:route, {target: {group: "new"}}, filter_by: :params) do |event|
      matched << event[:target]
    end

    publisher.subscribe(:route, {target: {zone: "east"}}, filter_by: :params) do |event|
      skipped << event[:target]
    end

    publisher.publish(:route, target: {group: "new"})

    expect(matched).to eql([{zone: "east", group: "new"}])
    expect(skipped).to be_empty
  end

  it "supports an explicit payload filter selection" do
    seen = []

    publisher.subscribe(:route, target: {zone: "east"}, filter_by: :payload) do |event|
      seen << event[:target]
    end

    publisher.publish(:route)

    expect(seen).to eql([{zone: "east", group: "classic"}])
  end

  it "does not let callback or input mutations change registered defaults" do
    defaults = {target: {zone: "east", group: "classic"}}
    publisher.register_event(:mutable_route, defaults)
    defaults[:target][:group] = "changed after registration"

    seen = []
    publisher.subscribe(:mutable_route) do |event|
      seen << event[:target].dup
      event[:target][:group] = "changed in callback"
    end

    publisher.publish(:mutable_route)
    publisher.publish(:mutable_route)

    expect(seen).to eql([
      {zone: "east", group: "classic"},
      {zone: "east", group: "classic"}
    ])
  end
end
