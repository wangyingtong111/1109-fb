import gc
import tempfile
import unittest
from pathlib import Path

from lean_interact.interface import Command, CommandResponse
from lean_interact.sessioncache import PickleSessionCache


class FakeServer:
    def run(self, request, verbose=False, timeout=None):
        return CommandResponse(env=1)


class TestPickleSessionCacheOwnership(unittest.TestCase):
    def test_pickle_paths_are_owned_by_their_state(self):
        with tempfile.TemporaryDirectory() as working_dir:
            cache = PickleSessionCache(working_dir=Path(working_dir))
            server = FakeServer()
            paths = []
            for index in range(200):
                request = Command(cmd=f"def value_{index} := {index}")
                state_id = cache.add(server, request, CommandResponse(env=index + 1))
                paths.append(cache[state_id].pickle_file)
                del request
                if index % 16 == 0:
                    gc.collect()

            self.assertEqual(len(paths), 200)
            self.assertEqual(len(set(paths)), 200)
            self.assertEqual(cache.keys(), list(range(-1, -201, -1)))
            for state_id in cache.keys():
                self.assertTrue(Path(cache[state_id].pickle_file).name.startswith(f"{state_id}_"))


if __name__ == "__main__":
    unittest.main()
