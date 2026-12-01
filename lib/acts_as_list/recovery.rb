# frozen_string_literal: true

require "json"
require "securerandom"
require "active_record"

module ActiveRecord
  module Acts
    module List
      # Neighbour-identity based recovery for list items that are paused while
      # their materials are being completed.
      #
      # A pause leaves a *recovery credential*: an explainable record that stores
      # the item identity, the list scope and the identities of the neighbours
      # that were active at the moment of the pause.  It deliberately does not
      # rely on a single integer position, because positions drift whenever new
      # items are inserted around the paused entry.
      #
      # Restoration re-resolves those stored identities against the current
      # active list and returns a receipt describing the adjacency that was
      # actually used.  Plain {ActiveRecord::Acts::List::InstanceMethods#remove_from_list}
      # keeps its historical, no-credential semantics for callers that do not
      # need recovery.
      module Recovery
        class Error < StandardError; end

        # Raised (by the bang variants) when a credential belongs to a different
        # list queue than the receiver that attempted the restore.
        class ScopeMismatchError < Error
          attr_reader :receipt

          def initialize(receipt)
            @receipt = receipt
            super(receipt["message"] || "recovery credential belongs to another list scope")
          end
        end

        # Raised (by the bang variants) when the neighbour evidence is ambiguous
        # (for example the two original neighbours swapped order) and an explicit
        # reviewed direction is required.
        class ReviewRequiredError < Error
          attr_reader :receipt

          def initialize(receipt)
            @receipt = receipt
            super(receipt["message"] || "recovery neighbors require review")
          end
        end

        class UnknownCredentialError < Error; end

        module_function

        def new_token(prefix)
          "#{prefix}_#{SecureRandom.urlsafe_base64(18)}"
        end

        # Stable JSON representation so that scope/identity comparisons do not
        # depend on Hash key ordering.
        def canonicalize(value)
          case value
          when Hash
            value.keys.sort_by(&:to_s).each_with_object({}) do |key, result|
              result[key.to_s] = canonicalize(value[key])
            end
          when Array
            value.map { |entry| canonicalize(entry) }
          else
            value
          end
        end

        def canonical_json(value)
          JSON.generate(canonicalize(value))
        end

        def parse_json(value, fallback = nil)
          return fallback if value.nil? || value == ""
          JSON.parse(value)
        rescue JSON::ParserError
          fallback
        end

        # Business identity of a record as a JSON-safe key map (supports composite
        # primary keys).
        def identity_key(record)
          primary_keys = Array(record.class.primary_key)
          if primary_keys.length == 1
            key = primary_keys.first.to_s
            return { key => record.read_attribute(primary_keys.first) } if record.respond_to?(primary_keys.first)
          end
          primary_keys.each_with_object({}) do |key, result|
            result[key.to_s] = record.read_attribute(key)
          end
        end

        def same_identity?(left, right)
          canonical_json(left) == canonical_json(right)
        end

        # The queue/scope a record currently belongs to.  For the common
        # <tt>scope: :team</tt> / <tt>scope: [:parent_id, :state]</tt> forms this
        # is a stable key/value map; string scopes are represented by their
        # evaluated condition text.
        def scope_key(record)
          condition = record.send(:scope_condition)
          if condition.is_a?(Hash)
            canonical_json(condition)
          else
            canonical_json("condition" => condition.to_s)
          end
        end

        def safe_label(record)
          columns = record.class.column_names rescue []
          %w[label name title].each do |column|
            return record.public_send(column) if columns.include?(column) && record.respond_to?(column)
          end
          nil
        end

        # A serialisable reference to a list member.  The identity key is the
        # stable anchor; the position is only evidence about the moment the
        # reference was captured.
        def reference_from_record(record, role = nil)
          return nil if record.nil?

          list_class =
            if record.respond_to?(:acts_as_list_class)
              record.acts_as_list_class.name
            else
              record.class.name
            end

          {
            "key" => identity_key(record),
            "class" => list_class,
            "item_class" => record.class.name,
            "label" => safe_label(record),
            "position" => record.current_position,
            "role" => role
          }
        end

        def active_sequence(record)
          relation = record.send(:acts_as_list_list).in_list
          relation = relation.reorder(record.send(:acts_as_list_order_argument, :asc))
          relation.to_a.map { |entry| reference_from_record(entry) }
        end

        def recovery_config(list_class)
          options = list_class.respond_to?(:acts_as_list_options) ? list_class.acts_as_list_options : {}
          options[:recovery] || options["recovery"] || {}
        end

        def store_for(list_class)
          config = recovery_config(list_class)
          requested = config.is_a?(Hash) ? (config[:store] || config["store"]) : config

          case requested
          when :memory, "memory"
            MemoryStore.instance
          when :database, "database"
            DatabaseStore.for(list_class)
          when nil, :auto, "auto"
            if DatabaseStore.table_exists?
              DatabaseStore.for(list_class)
            else
              MemoryStore.instance
            end
          else
            requested if requested.respond_to?(:find_credential)
          end
        end

        # Look up a token across the configured store and the process-local
        # ledger, so credentials created through the legacy compatibility path
        # are also resolvable.
        def find_credential(token, list_class = nil)
          if list_class && (store = store_for(list_class))
            credential = store.find_credential(token)
            return credential if credential
          end
          MemoryStore.instance.find_credential(token) ||
            (DatabaseStore.table_exists? ? DatabaseStore.for(ActiveRecord::Base).find_credential(token) : nil)
        end

        def find_record(reference)
          return nil unless reference.is_a?(Hash)
          record_class =
            if reference["item_class"] && Object.const_defined?(reference["item_class"])
              reference["item_class"].constantize
            elsif reference["class"] && Object.const_defined?(reference["class"])
              reference["class"].constantize
            end
          return nil unless record_class

          key = reference["key"] || {}
          if key.is_a?(Hash) && key.length == 1
            column, value = key.first
            record_class.unscoped.find_by(column => value)
          elsif key.is_a?(Hash) && !key.empty?
            record_class.unscoped.find_by(key.stringify_keys)
          end
        rescue StandardError
          nil
        end

        # Process-local ledger.  It is the default store when no recovery tables
        # exist and also backs the historical remove/insert compatibility path.
        class MemoryStore
          def initialize
            @credentials = {}
            @plans = {}
            @mutex = Mutex.new
            @sequence = 0
          end

          def self.instance
            @instance ||= new
          end

          def reset!
            synchronize do
              @credentials.clear
              @plans.clear
              @sequence = 0
            end
          end

          def save_credential(credential)
            synchronize do
              credential["memory_sequence"] ||= (@sequence += 1)
              @credentials[credential["token"]] = credential
            end
            credential
          end

          def find_credential(token)
            synchronize { @credentials[token] }
          end

          def find_credential_by_idempotency_key(key)
            return nil if key.nil?
            synchronize { @credentials.values.find { |credential| credential["idempotency_key"] == key } }
          end

          def credentials_for_item(list_class_name, item_key)
            wanted = Recovery.canonical_json(item_key)
            synchronize do
              @credentials.values
                .select do |credential|
                  credential["list_class"] == list_class_name &&
                    Recovery.canonical_json(credential["item_key"]) == wanted
                end
                .sort_by { |credential| credential["memory_sequence"] || 0 }
            end
          end

          def save_plan(plan)
            synchronize { @plans[plan["token"]] = plan }
            plan
          end

          def find_plan(token)
            synchronize { @plans[token] }
          end

          def transaction
            yield
          end

          private

          def synchronize
            @mutex.synchronize { yield }
          end
        end

        class CredentialRecord < ActiveRecord::Base
          self.table_name = "acts_as_list_recovery_credentials"
        end

        class RecoveryPlanRecord < ActiveRecord::Base
          self.table_name = "acts_as_list_recovery_plans"
        end

        # Optional durable schema.  Tables are created lazily only when the
        # database store is requested or auto-detected.
        class Schema
          def self.create!(connection = ActiveRecord::Base.connection)
            create_credentials_table(connection)
            create_plans_table(connection)
          end

          def self.table_exists?(name = "acts_as_list_recovery_credentials", connection = ActiveRecord::Base.connection)
            connection.data_source_exists?(name)
          rescue StandardError
            false
          end

          def self.create_credentials_table(connection)
            return if table_exists?("acts_as_list_recovery_credentials", connection)

            connection.create_table :acts_as_list_recovery_credentials do |table|
              table.string :token, null: false
              table.string :plan_token
              table.string :list_class, null: false
              table.string :item_class
              table.text :item_key
              table.string :item_label
              table.text :scope_data
              table.integer :position_before
              table.text :left_ref
              table.text :right_ref
              table.text :snapshot_data
              table.text :relations_data
              table.string :status, default: "held"
              table.string :source, default: "pause"
              table.string :direction
              table.string :idempotency_key
              table.string :operation_status, default: "pending"
              table.text :receipt_data
              table.datetime :applied_at
              table.timestamps
            end

            connection.add_index :acts_as_list_recovery_credentials, :token,
                                 unique: true, name: "index_aal_recovery_creds_on_token"
            connection.add_index :acts_as_list_recovery_credentials, :plan_token,
                                 name: "index_aal_recovery_creds_on_plan"
            connection.add_index :acts_as_list_recovery_credentials, [:list_class, :item_class],
                                 name: "index_aal_recovery_creds_on_list_item"
          end

          def self.create_plans_table(connection)
            return if table_exists?("acts_as_list_recovery_plans", connection)

            connection.create_table :acts_as_list_recovery_plans do |table|
              table.string :token, null: false
              table.string :list_class, null: false
              table.text :scope_data
              table.string :status, default: "staged"
              table.text :credential_tokens
              table.string :idempotency_key
              table.text :receipt_data
              table.text :error_data
              table.timestamps
            end

            connection.add_index :acts_as_list_recovery_plans, :token,
                                 unique: true, name: "index_aal_recovery_plans_on_token"
          end
        end

        class DatabaseStore
          def initialize(connection_class = ActiveRecord::Base)
            @connection_class = connection_class
          end

          def self.for(list_class)
            new(list_class.respond_to?(:connection) ? list_class : ActiveRecord::Base)
          end

          def self.table_exists?
            Schema.table_exists?("acts_as_list_recovery_credentials")
          end

          def ensure_schema!
            Schema.create!(@connection_class.connection)
          end

          def save_credential(credential)
            ensure_schema!
            record = CredentialRecord.find_or_initialize_by(token: credential["token"])
            record.assign_attributes(credential_attributes(credential))
            record.save!
            credential["id"] = record.id
            credential
          end

          def find_credential(token)
            return nil unless Schema.table_exists?
            record = CredentialRecord.find_by(token: token)
            record ? credential_to_hash(record) : nil
          rescue StandardError
            nil
          end

          def find_credential_by_idempotency_key(key)
            return nil if key.nil? || !Schema.table_exists?
            record = CredentialRecord.find_by(idempotency_key: key)
            record ? credential_to_hash(record) : nil
          rescue StandardError
            nil
          end

          def credentials_for_item(list_class_name, item_key)
            return [] unless Schema.table_exists?
            wanted = Recovery.canonical_json(item_key)
            CredentialRecord.where(list_class: list_class_name, item_key: wanted)
                            .order(:id)
                            .map { |record| credential_to_hash(record) }
          rescue StandardError
            []
          end

          def save_plan(plan)
            ensure_schema!
            record = RecoveryPlanRecord.find_or_initialize_by(token: plan["token"])
            record.assign_attributes(plan_attributes(plan))
            record.save!
            plan["id"] = record.id
            plan
          end

          def find_plan(token)
            return nil unless Schema.table_exists?
            record = RecoveryPlanRecord.find_by(token: token)
            record ? plan_to_hash(record) : nil
          rescue StandardError
            nil
          end

          def transaction
            CredentialRecord.transaction { yield }
          end

          private

          def dump(value)
            JSON.generate(value || {})
          end

          def load(value, fallback = nil)
            Recovery.parse_json(value, fallback)
          end

          def credential_attributes(credential)
            {
              plan_token: credential["plan_token"],
              list_class: credential["list_class"],
              item_class: credential["item_class"],
              item_key: Recovery.canonical_json(credential["item_key"]),
              item_label: credential["item_label"],
              scope_data: Recovery.canonical_json(credential["scope"]),
              position_before: credential["position_before"],
              left_ref: dump(credential["left"]),
              right_ref: dump(credential["right"]),
              snapshot_data: dump(credential["sequence"]),
              relations_data: dump(credential["relations"]),
              status: credential["status"] || "held",
              source: credential["source"] || "pause",
              direction: credential["direction"],
              idempotency_key: credential["idempotency_key"],
              operation_status: credential["operation_status"] || "pending",
              receipt_data: dump(credential["receipt"]),
              applied_at: credential["applied_at"] ? Time.parse(credential["applied_at"]) : nil
            }
          end

          def credential_to_hash(record)
            {
              "id" => record.id,
              "token" => record.token,
              "plan_token" => record.plan_token,
              "list_class" => record.list_class,
              "item_class" => record.item_class,
              "item_key" => load(record.item_key, {}),
              "item_label" => record.item_label,
              "scope" => load(record.scope_data, {}),
              "position_before" => record.position_before,
              "left" => load(record.left_ref),
              "right" => load(record.right_ref),
              "sequence" => load(record.snapshot_data, []),
              "relations" => load(record.relations_data, []),
              "status" => record.status,
              "source" => record.source,
              "direction" => record.direction,
              "idempotency_key" => record.idempotency_key,
              "operation_status" => record.operation_status,
              "receipt" => load(record.receipt_data),
              "applied_at" => record.applied_at&.utc&.iso8601,
              "created_at" => record.created_at&.utc&.iso8601
            }
          end

          def plan_attributes(plan)
            {
              list_class: plan["list_class"],
              scope_data: Recovery.canonical_json(plan["scope"]),
              status: plan["status"] || "staged",
              credential_tokens: dump(plan["credential_tokens"]),
              idempotency_key: plan["idempotency_key"],
              receipt_data: dump(plan["receipt"]),
              error_data: plan["error"]
            }
          end

          def plan_to_hash(record)
            {
              "id" => record.id,
              "token" => record.token,
              "list_class" => record.list_class,
              "scope" => load(record.scope_data, {}),
              "status" => record.status,
              "credential_tokens" => load(record.credential_tokens, []),
              "idempotency_key" => record.idempotency_key,
              "receipt" => load(record.receipt_data),
              "error" => record.error_data,
              "created_at" => record.created_at&.utc&.iso8601
            }
          end
        end
      end
    end
  end
end

require_relative "recovery/capture"
require_relative "recovery/receipts"
require_relative "recovery/resolver"
require_relative "recovery/legacy"
require_relative "recovery/pause_service"
require_relative "recovery/restore_service"
require_relative "recovery/plan_service"
