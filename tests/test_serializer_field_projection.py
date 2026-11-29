import pytest

from rest_framework import serializers


class TrackingMapping(dict):
    def __init__(self, *args, reads, **kwargs):
        super().__init__(*args, **kwargs)
        self.reads = reads

    def __getitem__(self, key):
        self.reads.append(key)
        return super().__getitem__(key)


class OwnerSerializer(serializers.Serializer):
    display = serializers.CharField()
    notes = serializers.CharField()


class ItemSerializer(serializers.Serializer):
    title = serializers.CharField()
    owner = OwnerSerializer()
    delayed = serializers.IntegerField()


def make_item(reads):
    return TrackingMapping(
        title='status',
        owner=TrackingMapping(
            display='Alice',
            notes='private',
            reads=reads,
        ),
        delayed=8,
        reads=reads,
    )


def test_nested_projection_only_reads_selected_paths():
    reads = []
    serializer = ItemSerializer(
        make_item(reads), fields=['title', 'owner.display']
    )

    assert serializer.data == {
        'title': 'status',
        'owner': {'display': 'Alice'},
    }
    assert reads == ['title', 'owner', 'display']


def test_projection_output_uses_declaration_order():
    serializer = ItemSerializer(
        make_item([]), fields=['owner.display', 'title']
    )

    assert list(serializer.data) == ['title', 'owner']
    assert list(serializer.data['owner']) == ['display']


def test_empty_subprojection_is_distinct_from_unselected_child():
    reads = []
    empty_child = ItemSerializer(
        make_item(reads), fields={'title': True, 'owner': []}
    )

    assert empty_child.data == {'title': 'status', 'owner': {}}
    assert reads == ['title', 'owner']

    reads.clear()
    without_child = ItemSerializer(make_item(reads), fields=['title'])

    assert without_child.data == {'title': 'status'}
    assert reads == ['title']


def test_projection_does_not_change_fields_or_validation():
    serializer = ItemSerializer(
        data={
            'title': 'status',
            'owner': {'display': 'Alice', 'notes': 'private'},
            'delayed': 8,
        },
        fields=['title', 'owner.display'],
    )

    assert list(serializer.fields) == ['title', 'owner', 'delayed']
    assert list(serializer.fields['owner'].fields) == ['display', 'notes']
    assert serializer.is_valid()
    assert serializer.validated_data == {
        'title': 'status',
        'owner': {'display': 'Alice', 'notes': 'private'},
        'delayed': 8,
    }
    assert serializer.data == {
        'title': 'status',
        'owner': {'display': 'Alice'},
    }


def test_projection_is_available_for_many_serializers():
    reads = []
    serializer = ItemSerializer(
        [make_item(reads), make_item(reads)],
        many=True,
        fields=['owner.display'],
    )

    assert serializer.data == [
        {'owner': {'display': 'Alice'}},
        {'owner': {'display': 'Alice'}},
    ]
    assert reads == ['owner', 'display', 'owner', 'display']


def test_projection_is_available_for_list_fields():
    reads = []
    owner = TrackingMapping(
        display='Alice', notes='private', reads=reads
    )
    data = TrackingMapping(owners=[owner], reads=reads)

    class OwnerListSerializer(serializers.Serializer):
        owners = OwnerSerializer(many=True)

    serializer = OwnerListSerializer(
        data, fields={'owners': ['display']}
    )

    assert serializer.data == {'owners': [{'display': 'Alice'}]}
    assert reads == ['owners', 'display']


def test_projection_can_be_supplied_to_to_representation():
    reads = []
    serializer = ItemSerializer()

    assert serializer.to_representation(
        make_item(reads), fields=['owner.display']
    ) == {'owner': {'display': 'Alice'}}
    assert reads == ['owner', 'display']


def test_projection_aliases():
    reads = []
    serializer = ItemSerializer(
        make_item(reads), only=['owner.display']
    )

    assert serializer.data == {'owner': {'display': 'Alice'}}
    assert reads == ['owner', 'display']


@pytest.mark.parametrize('projection', [[], {}])
def test_empty_top_level_projection_reads_nothing(projection):
    reads = []
    serializer = ItemSerializer(make_item(reads), fields=projection)

    assert serializer.data == {}
    assert reads == []
