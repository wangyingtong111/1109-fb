require 'spec_helper'

# A record whose `owner` reader simulates a precise query: every read returns
# the next object and records how many times it was invoked. This lets us prove
# that the relationship linkage and the included record share one read.
class RotatingOwnerRecord
  attr_reader :id, :read_count

  def initialize(id, owners)
    @id = id
    @owners = owners
    @read_count = 0
  end

  def owner
    @read_count += 1
    @owners[@read_count - 1] || @owners.last
  end
end

class RotatingOwnerSerializer
  include JSONAPI::Serializer

  set_type :rotating_owner_record

  belongs_to :owner, id_method_name: :uid, serializer: UserSerializer do |object|
    object.owner
  end
end

RSpec.describe JSONAPI::Serializer do
  let(:movie) do
    mov = Movie.fake
    mov.actors = rand(2..5).times.map { Actor.fake }
    mov.owner = User.fake
    poly_act = Actor.fake
    poly_act.movies = [Movie.fake]
    mov.polymorphics = [User.fake, poly_act]
    mov.actor_or_user = Actor.fake
    mov
  end
  let(:params) { {} }
  let(:serialized) do
    MovieSerializer.new(movie, params).serializable_hash.as_json
  end

  describe 'relationships' do
    it do
      actors_rel = movie.actors.map { |a| { 'id' => a.uid, 'type' => 'actor' } }

      expect(serialized['data'])
        .to have_relationship('actors').with_data(actors_rel)

      expect(serialized['data'])
        .to have_relationship('owner')
        .with_data('id' => movie.owner.uid, 'type' => 'user')

      expect(serialized['data'])
        .to have_relationship('creator')
        .with_data('id' => movie.owner.uid, 'type' => 'user')

      expect(serialized['data'])
        .to have_relationship('actors_and_users')
        .with_data(
          [
            { 'id' => movie.polymorphics[0].uid, 'type' => 'user' },
            { 'id' => movie.polymorphics[1].uid, 'type' => 'actor' }
          ]
        )

      expect(serialized['data'])
        .to have_relationship('dynamic_actors_and_users')
        .with_data(
          [
            { 'id' => movie.polymorphics[0].uid, 'type' => 'user' },
            { 'id' => movie.polymorphics[1].uid, 'type' => 'actor' }
          ]
        )

      expect(serialized['data'])
        .to have_relationship('auto_detected_actors_and_users')
        .with_data(
          [
            { 'id' => movie.polymorphics[0].uid, 'type' => 'user' },
            { 'id' => movie.polymorphics[1].uid, 'type' => 'actor' }
          ]
        )
    end

    describe 'has relationship meta' do
      it do
        expect(serialized['data']['relationships']['actors'])
          .to have_meta('count' => movie.actors.length)
      end
    end

    context 'with include' do
      let(:params) do
        { include: [:actors] }
      end

      it do
        movie.actors.each do |actor|
          expect(serialized['included']).to include(
            have_type('actor')
            .and(have_id(actor.uid))
            .and(have_relationship('played_movies')
            .with_data([{ 'id' => actor.movies[0].id, 'type' => 'movie' }]))
          )
        end
      end

      context 'with `if` conditions' do
        let(:params) do
          {
            include: ['actors'],
            params: { conditionals_off: 'yes' }
          }
        end

        it do
          movie.actors.each do |actor|
            expect(serialized['included']).not_to include(
              have_type('actor')
              .and(have_id(actor.uid))
              .and(have_relationship('played_movies'))
            )
          end
        end
      end

      context 'with has_many polymorphic' do
        let(:params) do
          { include: ['actors_and_users.played_movies'] }
        end

        it do
          expect(serialized['included']).to include(
            have_type('user').and(have_id(movie.polymorphics[0].uid))
          )

          expect(serialized['included']).to include(
            have_type('movie').and(have_id(movie.polymorphics[1].movies[0].id))
          )

          expect(serialized['included']).to include(
            have_type('actor')
            .and(have_id(movie.polymorphics[1].uid))
            .and(
              have_relationship('played_movies').with_data(
                [{
                  'id' => movie.polymorphics[1].movies[0].id,
                  'type' => 'movie'
                }]
              )
            )
          )
        end
      end

      context 'with belongs_to polymorphic' do
        let(:params) do
          { include: ['actor_or_user'] }
        end

        it do
          expect(serialized['included']).to include(
            have_type('actor').and(have_id(movie.actor_or_user.uid))
          )
        end
      end
    end

    describe 'relationship read consistency' do
      let(:first_owner) { User.fake }
      let(:second_owner) { User.fake }
      let(:record) { RotatingOwnerRecord.new('record-1', [first_owner, second_owner]) }

      it 'reads the owner once and reuses it for the linkage and the included record' do
        payload = RotatingOwnerSerializer.new(record, include: [:owner]).serializable_hash.as_json

        expect(payload['data']['relationships']['owner']['data']['id']).to eq(first_owner.uid)
        expect(payload['included'].map { |item| item['id'] }).to include(first_owner.uid)
        expect(payload['included'].map { |item| item['id'] }).not_to include(second_owner.uid)
        expect(record.read_count).to eq(1)
      end

      it 'allows an independent serialization to observe the next read result' do
        RotatingOwnerSerializer.new(record, include: [:owner]).serializable_hash

        payload = RotatingOwnerSerializer.new(record, include: [:owner]).serializable_hash.as_json
        expect(payload['data']['relationships']['owner']['data']['id']).to eq(second_owner.uid)
        expect(payload['included'].first['id']).to eq(second_owner.uid)
      end

      it 'does not reuse owners across different resources' do
        other_owner = User.fake
        other_record = RotatingOwnerRecord.new('record-2', [other_owner])

        payload = RotatingOwnerSerializer.new(
          [record, other_record],
          is_collection: true,
          include: [:owner]
        ).serializable_hash.as_json

        ids = payload['data'].map { |item| item['relationships']['owner']['data']['id'] }
        expect(ids).to eq([first_owner.uid, other_owner.uid])
        expect(record.read_count).to eq(1)
        expect(other_record.read_count).to eq(1)
      end
    end
  end
end
