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

      expect(cache_store.delete(actor, namespace: 'test')).to be(true)
      expect(cache_store.delete(actor.movies[0], namespace: 'test')).to be(true)
      expect(
        cache_store.delete(actor.movies[0].owner, namespace: 'test')
      ).to be(false)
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
      let(:digest_key) { Digest::SHA1.hexdigest(actor_keys.join('_')) }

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
  end

  describe 'with cached lazy-loaded relationships' do
    let(:department) { LazyPlanCache::Department.new('department-1', 'Engineering') }
    let(:owner) { LazyPlanCache::User.new('owner-1', 'Owner', department) }
    let(:reviewer) { LazyPlanCache::User.new('reviewer-1', 'Reviewer', department) }
    let(:plan) { LazyPlanCache::Plan.new('plan-1', 'Plan', owner, reviewer) }

    before { LazyPlanCache::STORE.clear }

    it 'does not reuse include-dependent relationship data' do
      owner_document = LazyPlanCache::PlanSerializer.new(plan, include: ['owner.department']).serializable_hash.as_json

      expect(owner_document['data']['relationships']['owner']).to have_key('data')
      expect(owner_document['data']['relationships']['reviewer']).not_to have_key('data')
      expect(owner_document['included']).to include(
        have_type('user').and(have_id('owner-1'))
      )
      expect(owner_document['included']).not_to include(
        have_type('user').and(have_id('reviewer-1'))
      )

      reviewer_document = LazyPlanCache::PlanSerializer.new(plan, include: ['reviewer']).serializable_hash.as_json

      expect(reviewer_document['data']['relationships']['owner']).not_to have_key('data')
      expect(reviewer_document['data']['relationships']['reviewer']).to have_key('data')
      expect(reviewer_document['included']).to include(
        have_type('user').and(have_id('reviewer-1'))
      )
      expect(reviewer_document['included']).not_to include(
        have_type('user').and(have_id('owner-1'))
      )
      expect(plan.title_reads).to eq(1)
    end

    it 'reuses cached reads for equivalent include orders' do
      LazyPlanCache::PlanSerializer.new(
        plan, include: ['owner.department', 'reviewer']
      ).serializable_hash

      expect do
        LazyPlanCache::PlanSerializer.new(
          plan, include: ['reviewer', 'owner.department']
        ).serializable_hash
      end.not_to change {
        [plan.title_reads, owner.name_reads, reviewer.name_reads, department.name_reads]
      }
    end

    it 'keeps the reviewer cache usable after an owner read failure' do
      allow(plan).to receive(:owner).and_raise('owner unavailable')

      expect do
        LazyPlanCache::PlanSerializer.new(plan, include: ['owner']).serializable_hash
      end.to raise_error('owner unavailable')

      document = LazyPlanCache::PlanSerializer.new(plan, include: ['reviewer']).serializable_hash.as_json

      expect(document['data']['relationships']['owner']).not_to have_key('data')
      expect(document['data']['relationships']['reviewer']).to have_key('data')
      expect(document['included']).to include(
        have_type('user').and(have_id('reviewer-1'))
      )
      expect(plan.title_reads).to eq(1)
    end

    it 'leaves eager relationships eager' do
      document = LazyPlanCache::EagerPlanSerializer.new(plan).serializable_hash.as_json

      expect(document['data']['relationships']['owner']).to have_key('data')
      expect(document['data']['relationships']['reviewer']).not_to have_key('data')
    end
  end
end
