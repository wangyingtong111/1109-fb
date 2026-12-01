# frozen-string-literal: true
require "mobility/locale_aliases"

module Mobility
  module Plugins
=begin

Explicit locale aliases for translated attributes.

Aliases are opt-in and are never inferred from similar-looking locale tags:

  Mobility.configure do
    plugins do
      backend :key_value
      locale_aliases "fr-CA" => ["fr_CA"]
    end
  end

The option can also be passed directly to +translates+. A +true+ value uses
the aliases declared on +Mobility.locale_aliases+.

=end
    module LocaleAliases
      extend Plugin

      default false
      requires :backend, include: :before

      def self.configure_default(defaults, key, *args)
        aliases = args[0]
        extra_options = args.drop(1).compact.each_with_object({}) { |options, hash| hash.merge!(options) }
        aliases = aliases.merge(extra_options) if aliases.is_a?(Hash) && !extra_options.empty?
        defaults[key] = aliases
      end

      initialize_hook do
        if options[:locale_aliases] && options[:locale_aliases] != true
          Mobility::LocaleAliases.build(
            options[:locale_aliases],
            conflict: options[:locale_conflict] || options[:conflicts] ||
              options[:on_conflict] || options[:conflict] ||
              options[:policy] || options[:conflict_strategy]
          )
        end
      end

      Conflict = Mobility::LocaleAliases::Conflict
    end

    register_plugin(:locale_aliases, LocaleAliases)
  end
end
