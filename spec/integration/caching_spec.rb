require 'spec_helper'

RSpec.describe JSONAPI::Serializer do
  let(:actor) do
    faked = Actor.fake
    movie = Movie.fake
    movie.owner = User.fake
    movie.actors = [faked]
    faked.movies = [movie]
    faked
  end
  let(:cache_store) { Cached::ActorSerializer.cache_store_instance }

  describe 'with caching' do
    it do
      expect(cache_store.delete(actor, namespace: 'test')).to be(false)

      Cached::ActorSerializer.new(
        [actor, actor], include: ['played_movies', 'played_movies.owner']
      ).serializable_hash

      actor_namespace = 'test-include:played_movies_played_movies.owner'
      expect(cache_store.read(actor, namespace: actor_namespace)).to be_present
      expect(cache_store.read(actor.movies[0], namespace: 'test-include:played_movies')).to be_present
      expect(
        cache_store.delete(actor.movies[0].owner, namespace: 'test')
      ).to be(false)

      # A request without includes keeps using the base namespace.
      Cached::ActorSerializer.new([actor]).serializable_hash
      expect(cache_store.read(actor, namespace: 'test')).to be_present
    end

    context 'without relationships' do
      let(:user) { User.fake }

      let(:serialized) { Cached::UserSerializer.new(user).serializable_hash.as_json }

      it do
        expect(serialized['data']).not_to have_key('relationships')
      end
    end
  end

  describe 'with caching and different fieldsets' do
    context 'when fieldset is provided' do
      it 'includes the fieldset in the namespace' do
        expect(cache_store.delete(actor, namespace: 'test')).to be(false)

        Cached::ActorSerializer.new(
          [actor], fields: { actor: %i[first_name] }
        ).serializable_hash

        # Expect cached keys to match the passed fieldset
        expect(cache_store.read(actor, namespace: 'test-fieldset:first_name')[:attributes].keys).to eq(%i[first_name])

        Cached::ActorSerializer.new(
          [actor]
        ).serializable_hash

        # Expect cached keys to match all valid actor fields (no fieldset)
        expect(cache_store.read(actor, namespace: 'test')[:attributes].keys).to eq(%i[first_name last_name email])
        expect(cache_store.delete(actor, namespace: 'test')).to be(true)
        expect(cache_store.delete(actor, namespace: 'test-fieldset:first_name')).to be(true)
      end
    end

    context 'when long fieldset is provided' do
      let(:actor_keys) { %i[first_name last_name more_fields yet_more_fields so_very_many_fields] }
      let(:digest_key) { Digest::SHA1.hexdigest(actor_keys.map(&:to_s).sort.join('_')) }

      it 'includes the hashed fieldset in the namespace' do
        Cached::ActorSerializer.new(
          [actor], fields: { actor: actor_keys }
        ).serializable_hash

        expect(cache_store.read(actor, namespace: "test-fieldset:#{digest_key}")[:attributes].keys).to eq(
          %i[first_name last_name]
        )

        expect(cache_store.delete(actor, namespace: "test-fieldset:#{digest_key}")).to be(true)
      end
    end

    context 'when the same fieldset is passed in a different order' do
      let(:namespace) { 'test-fieldset:first_name_last_name' }

      it 'reuses the same cached projection regardless of input order' do
        Cached::ActorSerializer.new(
          [actor], fields: { actor: %i[first_name last_name] }
        ).serializable_hash

        expect do
          Cached::ActorSerializer.new(
            [actor], fields: { actor: %i[last_name first_name] }
          ).serializable_hash
        end.not_to(change { cache_store.read(actor, namespace: namespace) })

        expect(cache_store.read(actor, namespace: namespace)[:attributes].keys).to(
          match_array(%i[first_name last_name])
        )
      end
    end
  end
end
