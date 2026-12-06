import importlib
import inspect
import json
from collections.abc import Iterator
from functools import partial, update_wrapper, wraps

import numpy as np
import pytest

from kedro.framework.hooks.manager import _NullPluginManager
from kedro.io import AbstractDataset, SharedMemoryDataCatalog
from kedro.pipeline import Pipeline, node
from kedro.runner import (
    END,
    SKIP,
    EndStream,
    ParallelRunner,
    SequentialRunner,
    SkipChunk,
    Task,
)

node_module = importlib.import_module("kedro.pipeline.node")


def generate_one():
    yield from range(10)


def generate_tuple():
    for i in range(10):
        yield i, i * i


def generate_list():
    for i in range(10):
        yield [i, i * i]


def generate_dict():
    for i in range(10):
        yield {"idx": i, "square": i * i}


def streaming_decorator(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        return func(*args, **kwargs)

    return wrapper


def consuming_decorator(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        return list(func(*args, **kwargs))

    return wrapper


class ClassDecorator:
    def __init__(self, func):
        self.func = func
        update_wrapper(self, func)

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)


class AppendingDataset(AbstractDataset):
    """Records every save as one line in a file, so that saves made in another
    process can be counted."""

    def __init__(self, filepath):
        self._filepath = filepath

    def _load(self):
        with open(self._filepath) as f:
            return [json.loads(line) for line in f]

    def _save(self, data):
        with open(self._filepath, "a") as f:
            f.write(json.dumps(data) + "\n")

    def _describe(self):
        return {"filepath": self._filepath}


def _module_level(func, name):
    # ParallelRunner pickles functions by name, so the decorated function needs
    # its own importable name rather than the one ``wraps`` copies from the original.
    func.__name__ = func.__qualname__ = name
    return func


wrapped_generate_one = _module_level(
    streaming_decorator(generate_one), "wrapped_generate_one"
)
consumed_generate_one = _module_level(
    consuming_decorator(generate_one), "consumed_generate_one"
)


class TestRunGeneratorNode:
    def test_generator_node_one(self, mocker, catalog):
        fake_dataset = mocker.Mock()

        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        n = node(generate_one, inputs=None, outputs="result")
        runner = SequentialRunner()
        runner.run(Pipeline([n]), catalog, _NullPluginManager())

        expected = [((i,),) for i in range(10)]
        assert fake_dataset.save.call_count == 10
        assert fake_dataset.save.call_args_list == expected

    def test_wrapped_generator_node_streams_chunks(self, mocker, catalog):
        """A wraps decorator should not turn a generator node into a single save."""
        fake_dataset = mocker.Mock()
        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        @wraps(generate_one)
        def wrapped(*args, **kwargs):
            return generate_one(*args, **kwargs)

        n = node(wrapped, inputs=None, outputs="result")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert [call.args[0] for call in fake_dataset.save.call_args_list] == list(
            range(10)
        )

    def test_wrapper_that_consumes_the_generator_is_saved_once(self, mocker, catalog):
        fake_dataset = mocker.Mock()
        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        @wraps(generate_one)
        def wrapped(*args, **kwargs):
            return list(generate_one(*args, **kwargs))

        n = node(wrapped, inputs=None, outputs="result")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert fake_dataset.save.call_args_list == [((list(range(10)),),)]

    def test_partial_of_wrapped_generator_streams_chunks(self, mocker, catalog):
        fake_dataset = mocker.Mock()
        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        n = node(partial(wrapped_generate_one), inputs=None, outputs="result")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert fake_dataset.save.call_count == 10

    def test_class_based_decorator_streams_chunks(self, mocker, catalog):
        fake_dataset = mocker.Mock()
        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        n = node(ClassDecorator(generate_one), inputs=None, outputs="result")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert fake_dataset.save.call_count == 10

    def test_wrapped_generator_node_tuple(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(
            streaming_decorator(generate_tuple), inputs=None, outputs=["left", "right"]
        )
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.save.call_args_list == [((i,),) for i in range(10)]
        assert right.save.call_args_list == [((i * i,),) for i in range(10)]

    def test_wrapped_generator_node_dict(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(
            streaming_decorator(generate_dict),
            inputs=None,
            outputs={"idx": "left", "square": "right"},
        )
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.save.call_args_list == [((i,),) for i in range(10)]
        assert right.save.call_args_list == [((i * i,),) for i in range(10)]

    def test_wrapped_generator_node_parallel_runner(self, tmp_path):
        # ParallelRunner pickles ``node.func``, so the decorated functions are
        # defined at module level.
        catalog = SharedMemoryDataCatalog(
            {"streamed": AppendingDataset(str(tmp_path / "streamed"))}
        )
        streamed = node(wrapped_generate_one, inputs=None, outputs="streamed")
        ParallelRunner(max_workers=1).run(
            Pipeline([streamed]), catalog, _NullPluginManager()
        )
        assert catalog.load("streamed") == list(range(10))

    def test_consuming_wrapper_parallel_runner(self, tmp_path):
        catalog = SharedMemoryDataCatalog(
            {"consumed": AppendingDataset(str(tmp_path / "consumed"))}
        )
        consumed = node(consumed_generate_one, inputs=None, outputs="consumed")
        ParallelRunner(max_workers=1).run(
            Pipeline([consumed]), catalog, _NullPluginManager()
        )
        assert catalog.load("consumed") == [list(range(10))]

    def test_generator_node_tuple(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()

        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(generate_tuple, inputs=None, outputs=["left", "right"])
        runner = SequentialRunner()
        runner.run(Pipeline([n]), catalog, _NullPluginManager())

        expected_left = [((i,),) for i in range(10)]
        expected_right = [((i * i,),) for i in range(10)]
        assert left.save.call_count == 10
        assert left.save.call_args_list == expected_left
        assert right.save.call_count == 10
        assert right.save.call_args_list == expected_right

    def test_generator_node_list(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()

        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(generate_list, inputs=None, outputs=["left", "right"])
        runner = SequentialRunner()
        runner.run(Pipeline([n]), catalog, _NullPluginManager())

        expected_left = [((i,),) for i in range(10)]
        expected_right = [((i * i,),) for i in range(10)]

        assert left.save.call_count == 10
        assert left.save.call_args_list == expected_left
        assert right.save.call_count == 10
        assert right.save.call_args_list == expected_right

    def test_generator_node_dict(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()

        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(generate_dict, inputs=None, outputs={"idx": "left", "square": "right"})
        runner = SequentialRunner()
        runner.run(Pipeline([n]), catalog, _NullPluginManager())

        expected_left = [((i,),) for i in range(10)]
        expected_right = [((i * i,),) for i in range(10)]

        assert 10 == left.save.call_count
        assert left.save.call_args_list == expected_left
        assert 10 == right.save.call_count
        assert right.save.call_args_list == expected_right

    def test_generator_node_tuple_with_map_unzip_outputs(
        self, mocker, monkeypatch, catalog
    ):
        """Generator nodes should stream even if unzip returns non-generator iterators.

        This mirrors ``more_itertools`` 8.14.0-10.6.0, where ``unzip`` returned
        ``map`` objects for multi-output generator nodes. The runner must detect
        streaming from the node function itself rather than the concrete output
        iterator type returned by ``unzip``.
        """
        left = mocker.Mock()
        right = mocker.Mock()

        def unzip_returning_maps(iterable):
            rows = tuple(iterable)
            return tuple(
                map(lambda row, index=index: row[index], rows)
                for index in range(len(rows[0]))
            )

        monkeypatch.setattr(node_module, "unzip", unzip_returning_maps)
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        n = node(generate_tuple, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        expected_left = [((i,),) for i in range(10)]
        expected_right = [((i * i,),) for i in range(10)]
        assert left.save.call_count == 10
        assert left.save.call_args_list == expected_left
        assert right.save.call_count == 10
        assert right.save.call_args_list == expected_right


class _IterableNotGenerator:
    """Satisfies ``collections.abc.Iterator`` without being a Python generator.

    Stand-in for real-world objects that users routinely pass through Kedro
    nodes -- e.g. ``mne.Epochs`` and custom iterator-like domain objects --
    which implement ``__iter__``/``__next__`` but must be saved as a single
    opaque object rather than streamed chunk-by-chunk.
    """

    def __init__(self, label: str, size: int = 3):
        self.label = label
        self._size = size
        self._idx = 0

    def __iter__(self):
        return self

    def __next__(self):
        if self._idx >= self._size:
            raise StopIteration
        self._idx += 1
        return f"{self.label}_chunk_{self._idx}"


class TestNonGeneratorIterables:
    """Regression tests for kedro-org/kedro#5412.

    The sequential runner used to treat any output that satisfied the
    ``Iterator`` ABC as a streaming generator-node output and iterate over it
    before saving, corrupting custom business objects. These tests pin the
    contract that only generator-function node outputs are streamed; every other
    iterable is passed to ``catalog.save`` unchanged.
    """

    def test_fake_iterable_is_iterator_but_not_generator(self):
        """Sanity check: our fixture reproduces the class of object
        (iterable + non-generator) that triggered the original bug."""
        obj = _IterableNotGenerator("x")
        assert isinstance(obj, Iterator)
        assert not inspect.isgenerator(obj)

    def test_single_iterable_output_is_passed_through(self, mocker, catalog):
        fake_dataset = mocker.Mock()
        mocker.patch.object(catalog, "get", return_value=fake_dataset)

        obj = _IterableNotGenerator("only")

        def produce_one():
            return obj

        n = node(produce_one, inputs=None, outputs="result")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert fake_dataset.save.call_count == 1
        (saved,), _ = fake_dataset.save.call_args
        assert saved is obj, "Runner must not iterate a non-generator output"

    def test_multiple_iterable_outputs_are_passed_through(self, mocker, catalog):
        """The original #5412 repro: two outputs, both iterable-but-not-
        generator, returned from a single node. Previously the runner's
        ``all(isinstance(d, Iterator) ...)`` check fired and ``interleave``
        pulled yielded chunks into ``catalog.save`` instead of the objects."""
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        left_obj = _IterableNotGenerator("left")
        right_obj = _IterableNotGenerator("right")

        def produce_two():
            return left_obj, right_obj

        n = node(produce_two, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.save.call_count == 1
        (saved_left,), _ = left.save.call_args
        assert saved_left is left_obj

        assert right.save.call_count == 1
        (saved_right,), _ = right.save.call_args
        assert saved_right is right_obj

    def test_dict_mapped_iterable_outputs_are_passed_through(self, mocker, catalog):
        """Explicit ``outputs={"a": "left", "b": "right"}`` mapping must also
        short-circuit the streaming path -- this is the exact configuration
        the #5412 reporter used to try to bypass tuple unpacking."""
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        a_obj = _IterableNotGenerator("a")
        b_obj = _IterableNotGenerator("b")

        def produce_dict():
            return {"a": a_obj, "b": b_obj}

        n = node(produce_dict, inputs=None, outputs={"a": "left", "b": "right"})
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        (saved_left,), _ = left.save.call_args
        (saved_right,), _ = right.save.call_args
        assert saved_left is a_obj
        assert saved_right is b_obj

    def test_numpy_array_outputs_are_passed_through(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left if ds_name == "left" else right,
        )

        left_array = np.array([1, 2, 3])
        right_array = np.array([4, 5, 6])

        def produce_arrays():
            return left_array, right_array

        n = node(produce_arrays, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.save.call_count == 1
        (saved_left,), _ = left.save.call_args
        assert saved_left is left_array

        assert right.save.call_count == 1
        (saved_right,), _ = right.save.call_args
        assert saved_right is right_array


class NullAwareRecordingDataset(AbstractDataset):
    """Dataset that allows saving ``None`` as a genuine field value.

    Mirrors a real adapter whose observations can legitimately be empty;
    ``AbstractDataset.save`` otherwise rejects ``None`` outright.
    """

    def __init__(self):
        self.saves = []
        self.confirms = 0
        # Bypass the generic None guard in the wrapped save, like
        # ``MemoryDataset`` does.
        self.save = self._record

    def _record(self, data):
        self.saves.append(data)

    def _load(self):
        return list(self.saves)

    def _save(self, data):
        self._record(data)

    def _describe(self):
        return {}

    def confirm(self):
        self.confirms += 1


class TestGeneratorNodeMarkers:
    """``SKIP`` marks a slot with no data for the round while ``END`` retires
    a slot early; ``None`` stays an ordinary, saveable value."""

    def test_skip_marker_and_none_value(self, catalog):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield SKIP, None  # left has no data, right yields empty observation
            yield 7, END  # left value, right stream ends

        n = node(
            generate,
            inputs=None,
            outputs=["left", "right"],
            confirms=["left", "right"],
        )
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        # Only real values reached storage; the skipped slot never saved.
        assert left.saves == [7]
        assert right.saves == [None]
        # A null-aware adapter reads the empty observation back unchanged.
        assert catalog.load("right") == [None]
        assert catalog.load("left") == [7]
        # Confirmation happens once, when the whole node finishes.
        assert left.confirms == 1
        assert right.confirms == 1

    def test_markers_with_dict_outputs(self, catalog):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield {"idx": SKIP, "square": None}
            yield {"idx": 7, "square": END}

        n = node(
            generate,
            inputs=None,
            outputs={"idx": "left", "square": "right"},
        )
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.saves == [7]
        assert right.saves == [None]

    def test_all_missing_round_advances_without_saving(self, catalog):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield SKIP, SKIP  # round with no data anywhere
            yield 1, SKIP
            yield SKIP, "b"

        n = node(generate, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.saves == [1]
        assert right.saves == ["b"]

    def test_one_stream_ends_while_other_continues_until_generator_stops(
        self, catalog
    ):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield 0, "a"
            yield 1, END

        n = node(generate, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.saves == [0, 1]
        assert right.saves == ["a"]

    def test_data_after_end_raises(self, catalog):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield 1, "a"
            yield SKIP, END
            yield 2, "b"  # right already ended

        n = node(generate, inputs=None, outputs=["left", "right"])
        with pytest.raises(ValueError, match="already ended"):
            SequentialRunner().run(
                Pipeline([n]), catalog, _NullPluginManager()
            )

    def test_repeated_end_is_idempotent(self, catalog):
        left = NullAwareRecordingDataset()
        right = NullAwareRecordingDataset()
        catalog["left"] = left
        catalog["right"] = right

        def generate():
            yield 1, "a"
            yield SKIP, END
            yield 2, END

        n = node(generate, inputs=None, outputs=["left", "right"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert left.saves == [1, 2]
        assert right.saves == ["a"]

    def test_markers_work_for_single_slot_list_output(self, catalog):
        only = NullAwareRecordingDataset()
        catalog["only"] = only

        def generate():
            yield SKIP
            yield 1
            yield END

        n = node(generate, inputs=None, outputs=["only"])
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert only.saves == [1]

    def test_markers_work_for_single_string_output(self, catalog):
        only = NullAwareRecordingDataset()
        catalog["only"] = only

        def generate():
            yield None
            yield SKIP
            yield "x"

        n = node(generate, inputs=None, outputs="only")
        SequentialRunner().run(Pipeline([n]), catalog, _NullPluginManager())

        assert only.saves == [None, "x"]

    def test_save_hook_order_preserved_with_markers(self, mocker, catalog):
        left = mocker.Mock()
        right = mocker.Mock()
        mocker.patch.object(
            catalog,
            "get",
            side_effect=lambda ds_name, **kwargs: left
            if ds_name == "left"
            else right,
        )
        hook_manager = mocker.Mock()

        def generate():
            yield SKIP, None
            yield 7, END

        n = node(generate, inputs=None, outputs=["left", "right"])
        Task(
            node=n,
            catalog=catalog,
            hook_manager=hook_manager,
            is_async=False,
        ).execute()

        before_calls = hook_manager.hook.before_dataset_saved.call_args_list
        saved = [call.args[0] for call in before_calls]
        assert [name for name, _ in saved] == ["right", "left"]
        assert [data for _, data in saved] == [None, 7]
        after_calls = hook_manager.hook.after_dataset_saved.call_args_list
        after_saved = [call.args[0] for call in after_calls]
        assert [name for name, _ in after_saved] == ["right", "left"]


class TestGeneratorMarkerImports:
    def test_markers_exported_from_runner_and_pipeline(self):
        from kedro.pipeline import END as pipeline_end
        from kedro.pipeline import SKIP as pipeline_skip

        assert pipeline_skip is SKIP
        assert pipeline_end is END
        assert isinstance(SKIP, SkipChunk)
        assert isinstance(END, EndStream)

    def test_markers_are_singletons(self):
        from kedro.pipeline.generators import EndStream, SkipChunk

        assert SkipChunk() is SKIP
        assert EndStream() is END
        assert repr(SKIP) == "SkipChunk"
        assert repr(END) == "EndStream"


