import unittest

from migen import run_simulation

from .samplepath import SamplePath
from .scenarios import build_scenarios, golden_model


INPUT_SIGNALS = ("in_valid", "in_data", "in_tag", "pause", "flush",
                 "alarm_event", "alarm_ack")


class SamplePathCase(unittest.TestCase):
    def _run(self, name, vectors):
        dut = SamplePath(alarm_width=4)
        golden = golden_model(vectors)
        idle = {sig: 0 for sig in INPUT_SIGNALS}
        initial = golden_model([idle])[0]
        failures = []

        def test_gen():
            observed = (
                "out_valid", "out_data", "out_tag", "alarm",
                "alarm_count", "s1_valid", "s1_data", "s1_tag")
            # Drive vector N, then yield through the edge that registers it;
            # the state read afterwards is the golden response to vectors
            # 0..N-1 (the reset state for the first iteration).
            for cycle, vector in enumerate(vectors):
                want = initial if cycle == 0 else golden[cycle - 1]
                for sig in INPUT_SIGNALS:
                    yield getattr(dut, sig).eq(vector[sig])
                yield
                for sig in observed:
                    got = yield getattr(dut, sig)
                    if got != want[sig]:
                        failures.append(
                            "%s cycle %d %s: got %d want %d"
                            % (name, cycle, sig, got, want[sig]))

        run_simulation(dut, test_gen())
        if failures:
            self.fail("\n".join(failures))

    def test_scenarios(self):
        for scenario in build_scenarios():
            name, vectors = scenario[0], scenario[1]
            with self.subTest(scenario=name):
                self._run(name, vectors)


if __name__ == "__main__":
    unittest.main()
