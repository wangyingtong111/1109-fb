# frozen_string_literal: true

# Released under the MIT License.
# Copyright, 2026, by Samuel Williams.

module Protocol
	module WebSocket
		# Represents a single ping whose pong the caller has explicitly asked to track.
		#
		# A probe is identified by the exact payload of the ping frame it sent. Pong frames are matched against that payload rather than the caller supplied label, so reusing a label for a new probe cannot be satisfied by a stale pong belonging to a previous probe.
		class PingProbe
			# The probe is still waiting for its matching pong and its deadline has not passed.
			PENDING = :pending
			
			# The matching pong was observed.
			ACKNOWLEDGED = :acknowledged
			
			# The deadline passed before the matching pong was observed.
			TIMEOUT = :timeout
			
			# The connection ended before the matching pong was observed.
			CLOSED = :closed
			
			# @parameter label [Object] A caller supplied tag used to identify the business purpose of the probe.
			# @parameter data [String] The exact payload of the sent ping frame, used to match the corresponding pong.
			# @parameter sent_at [Numeric] The monotonic time at which the ping was sent.
			# @parameter timeout [Numeric | Nil] The number of seconds to wait for a pong before timing out.
			def initialize(label, data, sent_at, timeout = nil)
				@label = label
				@data = data
				@sent_at = sent_at
				@timeout = timeout
				
				@status = PENDING
				@observed_at = nil
			end
			
			# @attribute [Object] The caller supplied tag identifying the business purpose of the probe.
			attr :label
			
			# @attribute [String] The exact payload of the sent ping frame.
			attr :data
			
			# @attribute [Numeric] The monotonic time at which the ping was sent.
			attr :sent_at
			
			# @attribute [Numeric | Nil] The number of seconds to wait for a pong before timing out.
			attr :timeout
			
			# @attribute [Symbol] The current status of the probe, one of {PENDING}, {ACKNOWLEDGED}, {TIMEOUT}, or {CLOSED}.
			attr :status
			
			# @attribute [Numeric | Nil] The monotonic time at which the matching pong was observed, or `nil` if it has not been observed yet.
			attr :observed_at
			
			# @returns [Numeric | Nil] The monotonic deadline after which the probe is considered timed out.
			def deadline
				if @timeout
					@sent_at + @timeout
				end
			end
			
			# Transition the probe to the {ACKNOWLEDGED} state if its matching pong arrived in time.
			#
			# Late pongs, stale pongs and connection closure are terminal and cannot be overwritten.
			#
			# @parameter now [Numeric] The monotonic time at which the pong was observed.
			# @returns [Symbol] The resulting status.
			def acknowledge!(now)
				return @status unless @status == PENDING
				
				if @timeout.nil? || now <= deadline
					@status = ACKNOWLEDGED
					@observed_at = now
				else
					@status = TIMEOUT
				end
				
				return @status
			end
			
			# Transition the probe to the {TIMEOUT} state if its deadline has passed.
			# @parameter now [Numeric] The current monotonic time.
			# @returns [Boolean] Whether the probe timed out as a result of this call.
			def timeout!(now)
				return false unless @status == PENDING
				return false if @timeout.nil? || now < deadline
				
				@status = TIMEOUT
				
				return true
			end
			
			# Transition the probe to the {CLOSED} state because the connection ended.
			# @returns [Boolean] Whether the probe was closed as a result of this call.
			def close!
				return false unless @status == PENDING
				
				@status = CLOSED
				
				return true
			end
			
			# @returns [Boolean] Whether the probe is still waiting for its pong.
			def pending?
				@status == PENDING
			end
			
			# @returns [Boolean] Whether the matching pong was observed in time.
			def acknowledged?
				@status == ACKNOWLEDGED
			end
			
			# @returns [Boolean] Whether the probe timed out before its pong arrived.
			def timed_out?
				@status == TIMEOUT
			end
			
			# @returns [Boolean] Whether the connection ended while the probe was still pending.
			def closed?
				@status == CLOSED
			end
		end
	end
end
