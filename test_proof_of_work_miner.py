"""Tests for proof-of-work-miner. Run with: python -m unittest"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest import mock

import proof_of_work_miner as pow_miner

# Low enough to be fast: about 256 tries for each block.
DIFFICULTY = 2


class FixedClockTestCase(unittest.TestCase):
    """Mining depends on the timestamp. A fixed one gives the same hashes on every run."""

    def setUp(self) -> None:
        clock = mock.patch.object(pow_miner, "now", return_value="2026-01-01T00:00:00+00:00")
        clock.start()
        self.addCleanup(clock.stop)

    def build_chain(self, first_payment: str = "Ali pays Sara 5") -> list[pow_miner.Block]:
        chain = pow_miner.new_chain(DIFFICULTY)
        for data in (first_payment, "Sara pays Omar 2", "Omar pays Ali 1"):
            pow_miner.add_block(chain, data, DIFFICULTY)
        return chain


class MiningTests(FixedClockTestCase):
    def test_mined_hash_has_the_zeros_and_is_the_real_hash(self) -> None:
        for difficulty in (1, 2, 3):
            with self.subTest(difficulty=difficulty):
                block = pow_miner.new_chain(difficulty)[0]
                self.assertTrue(block.hash.startswith("0" * difficulty))
                # mine() takes a shortcut, so compare it with the plain calculation.
                self.assertEqual(block.hash, pow_miner.compute_hash(block))

    def test_mining_stops_at_the_first_nonce_that_works(self) -> None:
        block = pow_miner.new_chain(DIFFICULTY)[0]
        self.assertGreater(block.nonce, 0)
        for nonce in range(block.nonce):
            earlier = pow_miner.compute_hash(replace(block, nonce=nonce))
            self.assertFalse(pow_miner.has_proof(earlier, DIFFICULTY))

    def test_every_field_changes_the_hash(self) -> None:
        block = self.build_chain()[1]
        changes = {
            "index": 9,
            "timestamp": "x",
            "data": "x",
            "previous_hash": "x",
            "nonce": block.nonce + 1,
        }
        for name, value in changes.items():
            with self.subTest(field=name):
                changed = replace(block, **{name: value})
                self.assertNotEqual(pow_miner.compute_hash(changed), block.hash)

    def test_zeros_must_be_at_the_start(self) -> None:
        self.assertTrue(pow_miner.has_proof("00ab", 2))
        self.assertFalse(pow_miner.has_proof("0a0b", 2))
        self.assertFalse(pow_miner.has_proof("ab00", 2))


class AttackTests(FixedClockTestCase):
    def assert_broken_at(
        self, chain: list[pow_miner.Block], position: int, reason: str, difficulty: int = DIFFICULTY
    ) -> None:
        problem = pow_miner.find_first_broken(chain, difficulty)
        self.assertIsNotNone(problem)
        self.assertEqual(problem[0], position)
        self.assertIn(reason, problem[1])

    def test_honest_chain_is_valid(self) -> None:
        self.assertIsNone(pow_miner.find_first_broken(self.build_chain(), DIFFICULTY))

    def test_changed_data_is_found_in_every_block(self) -> None:
        for position in range(4):
            with self.subTest(block=position):
                chain = self.build_chain()
                pow_miner.tamper(chain, position, "Ali pays Sara 500")
                self.assert_broken_at(chain, position, "own hash")

    def test_fixing_the_hash_without_work_is_found_in_the_same_block(self) -> None:
        for position in range(4):
            with self.subTest(block=position):
                chain = self.build_chain()
                pow_miner.tamper(chain, position, "Ali pays Sara 500")
                pow_miner.rehash(chain, position)
                self.assert_broken_at(chain, position, "start with 2 zeros")

    def test_writing_zeros_into_the_hash_is_not_work(self) -> None:
        chain = self.build_chain()
        chain[3] = replace(chain[3], hash="0" * 64)
        self.assert_broken_at(chain, 3, "own hash")

    def test_mining_only_the_changed_block_breaks_the_next_link(self) -> None:
        chain = self.build_chain()
        pow_miner.tamper(chain, 1, "Ali pays Sara 500")
        chain[1] = pow_miner.mine(chain[1], DIFFICULTY)
        self.assert_broken_at(chain, 2, "previous_hash")

    def test_mining_every_later_block_works_but_changes_the_last_hash(self) -> None:
        for position in range(4):
            with self.subTest(block=position):
                honest = self.build_chain()
                chain = list(honest)
                pow_miner.tamper(chain, position, "Ali pays Sara 500")
                total = pow_miner.remine(chain, position, DIFFICULTY)
                self.assertIsNone(pow_miner.find_first_broken(chain, DIFFICULTY))
                self.assertEqual(chain[:position], honest[:position])
                self.assertEqual(total, sum(block.nonce + 1 for block in chain[position:]))
                self.assertNotEqual(chain[-1].hash, honest[-1].hash)

    def test_cheap_chain_fails_a_higher_difficulty(self) -> None:
        self.assert_broken_at(pow_miner.new_chain(1), 0, "start with 5 zeros", difficulty=5)

    def test_removed_and_swapped_blocks(self) -> None:
        removed, swapped = self.build_chain(), self.build_chain()
        del removed[1]
        swapped[1], swapped[2] = swapped[2], swapped[1]
        self.assert_broken_at(removed, 1, "index")
        self.assert_broken_at(swapped, 1, "index")

    def test_forged_genesis_link(self) -> None:
        chain = self.build_chain()
        chain[0] = pow_miner.mine(replace(chain[0], previous_hash="f" * 64), DIFFICULTY)
        self.assert_broken_at(chain, 0, "previous_hash")

    def test_empty_chain_is_not_valid(self) -> None:
        self.assert_broken_at([], 0, "empty")

    def test_cannot_add_to_a_broken_chain(self) -> None:
        chain = self.build_chain()
        pow_miner.tamper(chain, 1, "x")
        with self.assertRaisesRegex(ValueError, "block 1 is broken"):
            pow_miner.add_block(chain, "new", DIFFICULTY)
        self.assertEqual(len(chain), 4)


class CommandLineTests(FixedClockTestCase):
    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "chain.json")

    def cli(self, command: str, *args: str) -> tuple[int, str]:
        if command != "show":
            args = (*args, "--difficulty", str(DIFFICULTY))
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = pow_miner.main([command, *args])
        return code, output.getvalue()

    def write(self, text: str) -> None:
        with open(self.path, "w", encoding="utf-8") as file:
            file.write(text)

    def test_save_and_load_give_the_same_chain(self) -> None:
        chain = self.build_chain()
        pow_miner.add_block(chain, 'quotes " and اردو and \n new line', DIFFICULTY)
        pow_miner.save_chain(chain, self.path)
        self.assertEqual(pow_miner.load_chain(self.path), chain)
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["chain.json"])

    def test_each_attack_from_the_command_line(self) -> None:
        attacks = (
            ((), 1, "BROKEN at block 1: its contents"),
            (("--rehash",), 1, "BROKEN at block 1: its hash does not start"),
            (("--remine",), 0, "VALID: 4 blocks"),
        )
        for flags, expected_code, expected_text in attacks:
            with self.subTest(flags=flags):
                pow_miner.save_chain(self.build_chain(), self.path)
                self.assertEqual(self.cli("tamper", self.path, "1", "bye", *flags)[0], 0)
                code, output = self.cli("verify", self.path)
                self.assertEqual(code, expected_code)
                self.assertIn(expected_text, output)

    def test_init_then_add_then_verify(self) -> None:
        self.assertEqual(self.cli("init", self.path)[0], 0)
        code, output = self.cli("add", self.path, "hello")
        self.assertEqual(code, 0)
        self.assertIn("Mined block 1: ", output)
        self.assertEqual(self.cli("verify", self.path)[0], 0)

    def test_init_does_not_overwrite(self) -> None:
        self.write("keep me")
        self.assertEqual(self.cli("init", self.path)[0], 2)
        with open(self.path, encoding="utf-8") as file:
            self.assertEqual(file.read(), "keep me")

    def test_full_rewrite_and_cut_chain_need_the_recorded_hash(self) -> None:
        honest = self.build_chain()
        recorded = honest[-1].hash
        rewritten = self.build_chain("Ali pays Sara 500")
        for name, chain in (("rewritten", rewritten), ("cut", honest[:-1])):
            with self.subTest(attack=name):
                pow_miner.save_chain(chain, self.path)
                # The links and proofs alone cannot show these two attacks.
                self.assertEqual(self.cli("verify", self.path)[0], 0)
                self.assertEqual(self.cli("verify", self.path, "--last-hash", recorded)[0], 1)
        pow_miner.save_chain(honest, self.path)
        self.assertEqual(self.cli("verify", self.path, "--last-hash", recorded)[0], 0)

    def test_bad_files_are_errors_and_never_valid(self) -> None:
        good = {
            "index": 0,
            "timestamp": "t",
            "data": "d",
            "previous_hash": "p",
            "nonce": 0,
            "hash": "h",
        }
        missing = {key: value for key, value in good.items() if key != "nonce"}
        bad_files = {
            "not json": "{oops",
            "nested too deep": "[" * 200_000,
            "not a list": "{}",
            "not a block": "[1]",
            "missing field": json.dumps([missing]),
            "extra field": json.dumps([{**good, "difficulty": 1}]),
            "index is true": json.dumps([{**good, "index": True}]),
            "nonce is text": json.dumps([{**good, "nonce": "0"}]),
            "data is a number": json.dumps([{**good, "data": 5}]),
        }
        for name, text in bad_files.items():
            with self.subTest(file=name):
                self.write(text)
                code, output = self.cli("verify", self.path)
                self.assertEqual(code, 2)
                self.assertNotIn("VALID", output)

    def test_missing_file_and_missing_block(self) -> None:
        self.assertEqual(self.cli("verify", self.path)[0], 2)
        self.cli("init", self.path)
        self.assertEqual(self.cli("tamper", self.path, "7", "x")[0], 2)
        self.assertEqual(self.cli("tamper", self.path, "-1", "x")[0], 2)

    def test_stopping_the_miner_keeps_the_old_chain(self) -> None:
        self.cli("init", self.path)
        before = pow_miner.load_chain(self.path)
        with mock.patch.object(pow_miner, "mine", side_effect=KeyboardInterrupt):
            self.assertEqual(self.cli("add", self.path, "hello")[0], 130)
        self.assertEqual(pow_miner.load_chain(self.path), before)

    def test_show_escapes_control_characters(self) -> None:
        self.cli("init", self.path)
        self.cli("add", self.path, "\x1b[2Jcleared")
        self.assertNotIn("\x1b", self.cli("show", self.path)[1])

    def test_bench_prints_one_row_for_each_difficulty(self) -> None:
        code, output = self.cli("bench")
        self.assertEqual(code, 0)
        self.assertEqual(len(output.splitlines()), 1 + DIFFICULTY)


if __name__ == "__main__":
    unittest.main()
