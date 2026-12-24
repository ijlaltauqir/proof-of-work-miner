# proof-of-work-miner

A small blockchain in one Python file where every block costs work to make. To add a
block, the computer has to search for a number (the nonce) that gives a hash starting with
enough zeros. Finding it takes thousands of tries. Checking it takes one.

Project 3 of 10 in my beginner blockchain series.
Previous project: [mini-blockchain](https://github.com/ijlaltauqir/mini-blockchain).

## Try it

You need Python 3.10 or newer. There is nothing to install.

```
git clone https://github.com/ijlaltauqir/proof-of-work-miner
cd proof-of-work-miner
python proof_of_work_miner.py init chain.json
python proof_of_work_miner.py add chain.json "Ali pays Sara 5"
python proof_of_work_miner.py verify chain.json
```

| Command | What it does |
|---|---|
| `init FILE` | starts a new chain and mines the first (genesis) block |
| `add FILE TEXT` | mines a block, but only if the chain is still valid |
| `show FILE` | prints every block |
| `verify FILE` | checks the chain and names the first broken block |
| `tamper FILE INDEX TEXT` | changes old data on purpose, so you can test `verify` |
| `bench` | times each difficulty |

Every command except `show` takes `--difficulty N`, from 1 to 7. It is the number of zeros
each hash must start with, and the default is 4. Use the same number for the whole chain.

`verify` exits with 0 for a valid chain, 1 for a broken one, and 2 if the file could not
be checked.

## Real output

Your hashes, tries and times will be different.

An honest chain:

```
$ python proof_of_work_miner.py init chain.json
Created chain.json with the genesis block
Mined block 0: 38,627 tries in 0.04 s
Last hash: 0000bc73451b83020c0d5e3e9a00212788ca170e77c1228f5fe88920de6b98c3
$ python proof_of_work_miner.py add chain.json "Ali pays Sara 5"
Mined block 1: 70,569 tries in 0.05 s
Last hash: 00007fd4147de04a5fe52b8e635e3524ecaf16bd402eaa732862298e3aca44bb
$ python proof_of_work_miner.py add chain.json "Sara pays Omar 2"
Mined block 2: 90,778 tries in 0.05 s
Last hash: 0000914d8b63b31aed58adccc2cc662a169017d1142ed7fcf1e6044ca718bff8
$ python proof_of_work_miner.py verify chain.json
VALID: 3 blocks, every link and every proof checked
```

Someone changes block 1 and fixes its hash, but does not do the work. In `mini-blockchain`
this got past block 1 and was only found at block 2. Now block 1 itself gives it away:

```
$ python proof_of_work_miner.py tamper chain.json 1 "Ali pays Sara 500" --rehash
Changed the data in block 1.
Now run verify.
$ python proof_of_work_miner.py verify chain.json
BROKEN at block 1: its hash does not start with 4 zeros
```

A patient attacker mines block 1 and every block after it again. This works, but it has to
be paid for. Only the last hash you wrote down earlier shows the change:

```
$ python proof_of_work_miner.py tamper chain.json 1 "Ali pays Sara 500" --remine
Changed the data in block 1.
Mined 2 block(s) again: 332,881 tries in 0.18 s
Now run verify.
$ python proof_of_work_miner.py verify chain.json
VALID: 3 blocks, every link and every proof checked
$ python proof_of_work_miner.py verify chain.json --last-hash 0000914d8b63b31aed58adccc2cc662a169017d1142ed7fcf1e6044ca718bff8
BROKEN: the chain is fine, but the last hash is not the one you recorded
```

Each extra zero costs about 16 times more:

```
$ python proof_of_work_miner.py bench
difficulty  average tries  expected tries  seconds per block
         1             16              16            0.00002
         2            267             256            0.00015
         3          3,355           4,096            0.00190
         4         63,535          65,536            0.03591
```

## How it works

1. A block has an index, a timestamp, some data, the previous block's hash, a nonce, and
   its own hash. Its own hash is the SHA-256 of the other five fields.
2. Nobody can choose what a SHA-256 hash looks like. The only way to get one that starts
   with zeros is to change the nonce and try again: 0, 1, 2, and so on.
3. A hash is written with 16 different characters, so one try in 16 starts with one zero,
   one in 256 with two, and one in 65,536 with four. That is where the 16 comes from.
4. `verify` checks four things in each block: the index, the link to the block before, the
   block's own hash, and the zeros. It stops at the first problem.
5. The difficulty is not saved in the file. An attacker who can edit the file would just
   write a lower number. The person who checks the chain decides how much work is enough.

## Run the tests

```
python -m unittest
```

25 tests. They cover mining, changed data in every block, hashes fixed without work, blocks
mined again, removed and swapped blocks, a chain that is too cheap, and damaged files.

## Can you explain it?

1. Why does finding a nonce take thousands of tries when checking it takes only one?
2. Why must an attacker who changes block 1 also mine every block after it again?
3. What could an attacker do if `verify` read the difficulty from the chain file?

## Limits

- Work makes a rewrite slow, not impossible. At difficulty 4 this short chain can be
  rewritten in under a second. Real networks are safer because honest miners keep adding
  blocks, and an attacker has to work faster than all of them.
- The difficulty is fixed. Real blockchains change it so that blocks arrive at a steady
  speed when more computers join.
- `--last-hash` only helps if you keep that hash somewhere the attacker cannot change.
- Blocks are not signed, so the chain does not show who wrote them.
- It mines on one processor core in Python, which is very slow next to real mining machines.
- It is one file on one computer. There is no network, no mining reward and no coins.
- It is for learning. Do not store anything important in it.

Written with Claude as a coding partner.
