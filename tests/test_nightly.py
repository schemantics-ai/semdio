"""The nightly gate must reject partial or misattributed worker results."""

import json
import subprocess
import unittest
from unittest.mock import patch

from tools import nightly


class NightlyChecks(unittest.TestCase):
    def test_worker_must_report_the_requested_seed_and_all_steps(self):
        for seed, steps, moves in [
            (11, 25_000, 25_000),
            (10, 24_999, 24_999),
            (10, 25_000, 24_999),
        ]:
            result = {"seed": seed, "steps": steps, "operations": {"move": moves}}
            with (
                self.subTest(result=result),
                patch.object(
                    subprocess, "check_output", return_value=json.dumps(result)
                ),
                self.assertRaisesRegex(RuntimeError, "Incomplete replay for seed 10"),
            ):
                nightly.replay(10)

    def test_complete_count_cannot_hide_missing_removals(self):
        for removals in (0, 249, 250):
            result = dict(
                seed=10,
                steps=25000,
                operations=dict(move=25000 - removals, remove_inline=removals),
            )
            with (
                self.subTest(removals=removals),
                patch.object(
                    subprocess, "check_output", return_value=json.dumps(result)
                ),
            ):
                if removals == 250:
                    self.assertEqual(nightly.replay(10), result)
                else:
                    with self.assertRaises(RuntimeError):
                        nightly.replay(10)

    def test_worker_failure_names_the_reproducible_seed(self):
        with (
            patch.object(
                subprocess,
                "check_output",
                side_effect=subprocess.CalledProcessError(1, "stress"),
            ),
            self.assertRaisesRegex(RuntimeError, "Replay failed for seed 91"),
        ):
            nightly.replay(91)

    def test_full_schedule_has_one_million_steps(self):
        self.assertEqual(nightly.SHARDS * nightly.SEQUENCES * 100, 1_000_000)
        self.assertEqual(nightly.STEPS, 1_000_000)
