# frozen_string_literal: true

require "active_record"

require_relative "pagination/errors"
require_relative "pagination/cursor"
require_relative "pagination/fingerprint"
require_relative "pagination/models"
require_relative "pagination/page"
require_relative "pagination/schema"
require_relative "pagination/versioned_reader"
require_relative "pagination/list_paginator"

module ActiveRecord
  module Acts
    module List
      # Versioned, position-free pagination for +acts_as_list+ queues.
      module Pagination
      end
    end
  end
end
