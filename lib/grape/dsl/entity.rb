# frozen_string_literal: true

module Grape
  module DSL
    module Entity
      MERGE_OPTION_KEYS = %i[merge deep_merge combine].freeze
      private_constant :MERGE_OPTION_KEYS

      # Allows you to make use of Grape Entities by setting
      # the response body to the serializable hash of the
      # entity provided in the `:with` option. This has the
      # added benefit of automatically passing along environment
      # and version information to the serialization, making it
      # very easy to do conditional exposures. See Entity docs
      # for more info.
      #
      # @param args [Array] either `(object)` or `(key, object)` where key is a Symbol
      #   used to nest the representation under that key in the response body.
      # @param root [Symbol, String, nil] wraps the representation under this root key.
      # @param with [Class, nil] the entity class to use for representation.
      #   If omitted, the entity class is inferred from the object via {#entity_class_for_obj}.
      # @param deep [Boolean] fill the representation into the segment the body
      #   already holds, instead of replacing that segment. A path both calls
      #   present with the same value is kept; a path they present differently
      #   raises {Grape::Exceptions::ConflictingPresent} naming that path.
      # @param options [Hash] additional options forwarded to the entity's `represent` call.
      #
      # @example
      #
      #   get '/users/:id' do
      #     present User.find(params[:id]),
      #       with: API::Entities::User,
      #       admin: current_user.admin?
      #   end
      #
      # @example Two modules filling in one report segment
      #
      #   get '/report' do
      #     present :summary, { source: 'manual' }, deep: true
      #     present :summary, { count: 3 }, deep: true
      #   end
      #   # => { summary: { source: 'manual', count: 3 } }
      def present(*args, root: nil, with: nil, deep: false, **options)
        deep = merge_requested?(deep, options)
        # No [nil, object] Array to destructure for the one-argument form.
        object = args.first
        key, object = args if args.count == 2 && object.is_a?(Symbol)
        entity_class = with || entity_class_for_obj(object)
        representation = entity_class ? entity_representation_for(entity_class, object, options) : object
        representation = { root => representation } if root

        body merged_with_body(representation, key, entity_class, deep)
      end

      # Attempt to locate the Entity class for a given object, if not given
      # explicitly: a +represent+ registration or Klass::Entity for the object's
      # class or an ancestor, then the same for its element class. Object is
      # excluded: a global ::Entity class is not a representer.
      # @param object [Object] the object to locate the Entity class for
      # @return [Class] the located Entity class, or nil if none is found
      def entity_class_for_obj(object)
        # Read once for both lookups: it walks every scope up to the API's root,
        # and any object that answers #first (a Hash among them) needs both.
        representations = inheritable_setting.representations
        entity_for_class(object.class, representations) || entity_for_class(element_class(object), representations)
      end

      private

      # The merge option is spelled `deep` by primary docs, while `merge`,
      # `deep_merge` and `combine` are accepted as explicit opt-ins too. The
      # aliases are taken out of the entity options so they never leak into a
      # `represent` call that does not know them.
      def merge_requested?(deep, options)
        aliases = MERGE_OPTION_KEYS.filter_map { |name| options.delete(name) if options.key?(name) }
        deep || aliases.any?
      end

      # +representation+ merged into the body an earlier +present+ set: under
      # +key+ when there is one, and whole when it came from an entity. With
      # +deep+, a segment the body already holds is filled in field by field.
      def merged_with_body(representation, key, entity_class, deep)
        return deep_merged_with_body(representation, key) if deep
        return replace_segment(key, representation) if key
        return representation unless entity_class && body
        raise ArgumentError, "representation of type `#{representation.class}` cannot be merged" unless representation.respond_to?(:merge)

        body.merge(representation)
      end

      # The body with +key+ replaced by +representation+, which is what a
      # +present+ without +deep+ does to a segment an earlier one set.
      def replace_segment(key, representation)
        return { key => representation } unless body

        body.merge(key => representation)
      end

      # The body with +representation+ filled into it field by field, under
      # +key+ when there is one. A path both presents set keeps the value the
      # body already holds when the two agree, and is reported to the caller
      # when they do not, so the answer never depends on which present ran
      # first. A list is a value like any other: two different lists conflict
      # rather than being concatenated into duplicates.
      def deep_merged_with_body(representation, key)
        overlay = key ? { key => representation } : representation
        return overlay unless body

        conflicts = []
        merged = deep_present_merge(body, overlay, [], conflicts)
        raise Grape::Exceptions::ConflictingPresent, sorted_paths(conflicts) unless conflicts.empty?

        merged
      end

      # The conflicting paths in a stable order, so a response listing several
      # of them does not depend on the order either Hash happened to iterate.
      def sorted_paths(paths)
        paths.uniq.sort_by { |path| path.map(&:to_s) }
      end

      # +overlay+ merged into a copy of +base+ field by field, collecting the
      # path of every value the two hold differently. Neither argument is
      # modified: the body an earlier +present+ set belongs to the endpoint,
      # and the representation may be the entity's own Hash.
      def deep_present_merge(base, overlay, path, conflicts)
        base = present_hash(base)
        overlay = present_hash(overlay)
        return merge_hashes(base, overlay, path, conflicts) if base.is_a?(Hash) && overlay.is_a?(Hash)
        return base if base == overlay

        conflicts << path
        base
      end

      # Each key of +overlay+ fills into a copy of +base+. A Hash under the same
      # key is merged recursively; any other value is either kept when both
      # sides agree or recorded as a conflict at its full path.
      def merge_hashes(base, overlay, path, conflicts)
        overlay.each_with_object(base.dup) do |(key, value), merged|
          merged[key] = if base.key?(key)
                          deep_present_merge(base[key], value, [*path, key], conflicts)
                        else
                          value
                        end
        end
      end

      # +object+ as the Hash it serializes to, when it does its own conversion
      # (a Grape::Entity among them), so a field-by-field merge can see its
      # fields. A real Hash is kept as it came, including its indifferent or
      # ordered variant; anything else is handed back untouched.
      def present_hash(object)
        return object if object.is_a?(Hash)
        return object.serializable_hash if object.respond_to?(:serializable_hash)
        return object.to_hash if object.respond_to?(:to_hash)

        object
      end

      # The class standing in for a collection or wrapper: ActiveRecord::Relation
      # and the like expose #klass, anything else falls back to the class of its
      # first element.
      #
      # Consulted only once the object's own class has come up empty, because
      # both tests are duck-typed and plenty of single objects answer them —
      # a Struct is Enumerable, so it responds to #first, and so does any model
      # that includes Enumerable. Asking this first meant `represent Model,
      # with: Entity` was silently ignored for those, the entity for the
      # *element* type being looked up instead. Deferring it also keeps #first
      # from being called at all when the object resolves on its own class.
      #
      # @param object [Object] the object to represent.
      # @return [Class, nil]
      def element_class(object)
        return object.klass if object.respond_to?(:klass)

        object.first.class if object.respond_to?(:first)
      end

      # @param klass [Class, nil] the class to look an entity up for.
      # @param representations [Hash, nil] the +represent+ registrations in scope.
      # @return [Class, nil] the registered or conventionally named entity.
      def entity_for_class(klass, representations)
        return if klass.nil?

        if representations
          potential = klass.ancestors.detect { |ancestor| representations.key?(ancestor) }
          return representations[potential] if potential && representations[potential]
        end

        conventional_entity_for(klass) if klass.const_defined?(:Entity)
      end

      # The +Entity+ constant of the nearest of +klass+'s ancestors defining
      # one, when it can represent.
      def conventional_entity_for(klass)
        owner = klass.ancestors.detect { |ancestor| ancestor != Object && ancestor.const_defined?(:Entity, false) }
        return unless owner

        entity = owner.const_get(:Entity, false)
        entity if entity.respond_to?(:represent)
      end

      # The embeds go straight into the call: collected into a Hash of their
      # own and splatted, they cost every +present+ a second Hash.
      #
      # @param entity_class [Class] the entity class to use for representation.
      # @param object [Object] the object to represent.
      # @param options [Hash] additional options forwarded to the entity's `represent` call.
      # @return the representation of the given object as done through the given entity_class.
      def entity_representation_for(entity_class, object, options)
        return entity_class.represent(object, env:, **options) unless env.key?(Grape::Env::API_VERSION)

        entity_class.represent(object, env:, version: env[Grape::Env::API_VERSION], **options)
      end
    end
  end
end
