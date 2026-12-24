"""proof-of-work-miner: a blockchain where every block costs real work to make."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone

# The first block has no block before it, so it points at a fixed value instead.
GENESIS_PREVIOUS_HASH = "0" * 64

# Difficulty is how many zeros a hash must start with. Each extra zero means 16 times
# more tries: 4 takes a moment, 6 takes many seconds, and 7 takes minutes.
DEFAULT_DIFFICULTY = 4
MAX_DIFFICULTY = 7

BENCH_BLOCKS = 50


@dataclass(frozen=True)
class Block:
    index: int
    timestamp: str
    data: str
    previous_hash: str
    nonce: int = 0
    hash: str = ""


def header(block: Block) -> bytes:
    """Return every field except the nonce and the stored hash, as bytes to hash."""
    fields = asdict(block)
    del fields["nonce"], fields["hash"]
    # Sorted keys and fixed separators: the same block must always give the same
    # bytes, or an honest block would fail its own check.
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")


def compute_hash(block: Block) -> str:
    return hashlib.sha256(header(block) + str(block.nonce).encode("ascii")).hexdigest()


def has_proof(block_hash: str, difficulty: int) -> bool:
    return block_hash.startswith("0" * difficulty)


def mine(block: Block, difficulty: int) -> Block:
    """Try nonce 0, 1, 2, ... until the hash starts with enough zeros."""
    # The header stays the same on every try, so hash it once and copy that state.
    # The nonce comes last in compute_hash to make this possible.
    start = hashlib.sha256(header(block))
    for nonce in itertools.count():
        attempt = start.copy()
        attempt.update(str(nonce).encode("ascii"))
        block_hash = attempt.hexdigest()
        if has_proof(block_hash, difficulty):
            return replace(block, nonce=nonce, hash=block_hash)
    raise AssertionError("unreachable: itertools.count never ends")


def tries(block: Block) -> int:
    # Mining starts at nonce 0, so nonce 0 means one try.
    return block.nonce + 1


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_chain(difficulty: int) -> list[Block]:
    return [mine(Block(0, now(), "genesis", GENESIS_PREVIOUS_HASH), difficulty)]


def add_block(chain: list[Block], data: str, difficulty: int) -> Block:
    # Building on a broken chain would hide the damage under new, valid blocks.
    problem = find_first_broken(chain, difficulty)
    if problem:
        raise ValueError(f"refusing to add: block {problem[0]} is broken, {problem[1]}")
    block = mine(Block(len(chain), now(), data, chain[-1].hash), difficulty)
    chain.append(block)
    return block


def find_first_broken(chain: list[Block], difficulty: int) -> tuple[int, str] | None:
    """Return (position, reason) for the first broken block, or None if all are valid."""
    if not chain:
        return 0, "the chain is empty, even the genesis block is missing"

    expected_previous = GENESIS_PREVIOUS_HASH
    for position, block in enumerate(chain):
        # Use the position in the list, because the stored index can be edited too.
        if block.index != position:
            return position, "its index does not match its place in the chain"
        if block.previous_hash != expected_previous:
            return position, "its previous_hash does not match the block before it"
        if block.hash != compute_hash(block):
            return position, "its contents do not match its own hash"
        # Only now is the stored hash known to be real, so its zeros prove something.
        if not has_proof(block.hash, difficulty):
            return position, f"its hash does not start with {difficulty} zeros"
        expected_previous = block.hash
    return None


def tamper(chain: list[Block], index: int, data: str) -> None:
    """Change old data the way an attacker would, so you can watch verify catch it."""
    if not 0 <= index < len(chain):
        raise ValueError(f"there is no block {index}")
    chain[index] = replace(chain[index], data=data)


def rehash(chain: list[Block], index: int) -> None:
    """Fix one block's hash without doing the work."""
    chain[index] = replace(chain[index], hash=compute_hash(chain[index]))


def remine(chain: list[Block], first: int, difficulty: int) -> int:
    """Redo the work from one block to the end. Return how many tries it took."""
    total = 0
    for position in range(first, len(chain)):
        previous_hash = chain[position - 1].hash if position else GENESIS_PREVIOUS_HASH
        block = replace(chain[position], previous_hash=previous_hash)
        chain[position] = mine(block, difficulty)
        total += tries(chain[position])
    return total


def save_chain(chain: list[Block], path: str) -> None:
    # Write a second file, then swap it in: a crash half way keeps the old chain.
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump([asdict(block) for block in chain], file, indent=2)
        file.write("\n")
    os.replace(temporary, path)


def load_chain(path: str) -> list[Block]:
    """Read a chain. Checks the shape of the file only, not whether the chain is valid."""
    with open(path, encoding="utf-8") as file:
        try:
            items = json.load(file)
        except (ValueError, RecursionError) as error:
            raise ValueError("the file is not valid JSON") from error
    if not isinstance(items, list):
        raise ValueError("the file must hold a list of blocks")
    return [parse_block(position, item) for position, item in enumerate(items)]


def parse_block(position: int, item: object) -> Block:
    number_fields = ("index", "nonce")
    text_fields = ("timestamp", "data", "previous_hash", "hash")
    if not isinstance(item, dict) or set(item) != {*number_fields, *text_fields}:
        raise ValueError(f"block {position} does not have exactly the expected fields")
    # type() and not isinstance(), because True counts as an int in Python.
    if not all(type(item[name]) is int for name in number_fields):
        raise ValueError(f"block {position} has an index or nonce that is not a whole number")
    if not all(isinstance(item[name], str) for name in text_fields):
        raise ValueError(f"block {position} has a field that is not text")
    return Block(**item)


def bench(highest: int) -> None:
    """Mine blocks at each difficulty, to show that every extra zero costs 16 times more."""
    print("difficulty  average tries  expected tries  seconds per block")
    for difficulty in range(1, highest + 1):
        started = time.perf_counter()
        # A different index in each block gives each one a different search.
        blocks = [Block(i, now(), "bench", GENESIS_PREVIOUS_HASH) for i in range(BENCH_BLOCKS)]
        average = sum(tries(mine(block, difficulty)) for block in blocks) / BENCH_BLOCKS
        seconds = (time.perf_counter() - started) / BENCH_BLOCKS
        print(f"{difficulty:>10}  {average:>13,.0f}  {16**difficulty:>14,}  {seconds:>17.5f}")


def run(args: argparse.Namespace) -> int:
    if args.command == "bench":
        bench(args.difficulty)
        return 0

    started = time.perf_counter()
    if args.command == "init":
        if os.path.exists(args.file):
            raise ValueError(f"{args.file} already exists, not overwriting it")
        chain = new_chain(args.difficulty)
        seconds = time.perf_counter() - started
        save_chain(chain, args.file)
        print(f"Created {args.file} with the genesis block")
        print(f"Mined block 0: {tries(chain[0]):,} tries in {seconds:.2f} s")
        print(f"Last hash: {chain[-1].hash}")
        return 0

    chain = load_chain(args.file)
    if args.command == "add":
        block = add_block(chain, args.data, args.difficulty)
        seconds = time.perf_counter() - started
        save_chain(chain, args.file)
        print(f"Mined block {block.index}: {tries(block):,} tries in {seconds:.2f} s")
        print(f"Last hash: {block.hash}")
    elif args.command == "show":
        for block in chain:
            # JSON escapes control characters, so block data cannot drive the terminal.
            print(json.dumps(asdict(block), indent=2))
    elif args.command == "tamper":
        tamper(chain, args.index, args.data)
        cost = ""
        if args.rehash:
            rehash(chain, args.index)
        elif args.remine:
            total = remine(chain, args.index, args.difficulty)
            seconds = time.perf_counter() - started
            count = len(chain) - args.index
            cost = f"Mined {count} block(s) again: {total:,} tries in {seconds:.2f} s\n"
        save_chain(chain, args.file)
        print(f"Changed the data in block {args.index}.\n{cost}Now run verify.")
    elif args.command == "verify":
        problem = find_first_broken(chain, args.difficulty)
        if problem:
            print(f"BROKEN at block {problem[0]}: {problem[1]}")
            return 1
        if args.last_hash is not None and chain[-1].hash != args.last_hash.lower():
            print("BROKEN: the chain is fine, but the last hash is not the one you recorded")
            return 1
        print(f"VALID: {len(chain)} blocks, every link and every proof checked")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="A small blockchain with proof of work.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, help_text: str, file: bool = True) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help_text)
        if file:
            sub.add_argument("file", help="the JSON file that holds the chain")
        return sub

    def add_difficulty(sub: argparse.ArgumentParser, help_text: str) -> None:
        # The difficulty is never read from the file: an attacker who can edit the file
        # would write a lower one. Whoever checks the chain sets the rule.
        sub.add_argument(
            "--difficulty",
            type=int,
            choices=range(1, MAX_DIFFICULTY + 1),
            default=DEFAULT_DIFFICULTY,
            help=f"{help_text} (default {DEFAULT_DIFFICULTY})",
        )

    zeros = "how many zeros each hash must start with"
    add_difficulty(command("init", "start a new chain"), zeros)
    add = command("add", "mine a new block")
    add.add_argument("data", help="text to store")
    add_difficulty(add, zeros)
    command("show", "print every block")
    verify = command("verify", "check the chain and name the first broken block")
    verify.add_argument("--last-hash", help="the last hash you wrote down earlier")
    add_difficulty(verify, zeros)
    attack = command("tamper", "change old data on purpose, to test verify")
    attack.add_argument("index", type=int, help="which block to change")
    attack.add_argument("data", help="the new text")
    repair = attack.add_mutually_exclusive_group()
    repair.add_argument("--rehash", action="store_true", help="fix that block's hash, no work")
    repair.add_argument("--remine", action="store_true", help="mine it and all later blocks again")
    add_difficulty(attack, "zeros to mine for with --remine")
    add_difficulty(command("bench", "time each difficulty", file=False), "highest one to time")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError) as error:
        # Exit code 2, not 0: a chain that could not be checked is not a valid chain.
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        # Mining can be slow, so stopping it with Ctrl+C is normal and not a crash.
        print("stopped", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
