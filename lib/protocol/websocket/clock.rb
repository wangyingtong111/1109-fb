# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

module Protocol
	module WebSocket
		# A small wrapper around the process-wide monotonic clock.
		#
		# Any object that responds to `#now` can be used instead, which makes timing dependent logic (like ping timeouts) deterministic in tests.
		class Clock
			# @parameter clock [Symbol] The clock identifier passed to `Process.clock_gettime`.
			def initialize(clock = Process::CLOCK_MONOTONIC)
				@clock = clock
			end
			
			# @returns [Numeric] The current monotonic time, in seconds.
			def now
				Process.clock_gettime(@clock)
			end
		end
	end
end
