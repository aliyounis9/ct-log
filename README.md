# CT Log: a replicated Certificate Transparency log

A Certificate Transparency log in Python, replicated across several nodes. Every node keeps an identical
copy of the log, even when messages are lost, duplicated or delayed, the network splits, and nodes crash
and restart.

![The visualization replaying a chaos run](viz/screenshot.png)

*A chaos run in the visualization: node `a` is cut off from the rest, `b` and `e` have crashed, and the
chart shows each node's log growing over time.*

## Contents

1. [What this project is](#1-what-this-project-is)
2. [Quick start](#2-quick-start)
3. [Tests](#3-tests)
4. [The chaos script](#4-the-chaos-script)
5. [The live cluster](#5-the-live-cluster)
6. [The visualization](#6-the-visualization)
7. [How it works](#7-how-it-works)
8. [Code layout](#8-code-layout)
9. [References](#references)

## 1. What this project is

### An example: DigiNotar, 2011

Browsers trust a website's certificate if any trusted certificate authority (CA) signed it. In 2011,
attackers broke into DigiNotar, a Dutch CA, and issued certificates for domains like `google.com`. Browsers
accepted them, and they were used to intercept the traffic of Google users in Iran
([Google's report][google-blog], [Fox-IT's investigation][fox-it], [IEEE Spectrum][ieee]). The certificates looked valid, so nothing in the
system made them visible; the attack came to light only after people reported it.

### What Certificate Transparency changes

Certificate Transparency ([RFC 6962][rfc6962], [RFC 9162][rfc9162]) puts every certificate into public,
append-only logs, and browsers like Chrome and Safari only accept certificates that have been logged. Google can watch the logs
for `google.com` and spot a certificate it never asked for. CT doesn't stop bad certificates; it makes them
impossible to hide.

### Why I built this

That only works if the log itself can be trusted. It has to stay up, so it runs on several machines, and
those copies must never disagree: a log that shows different histories to different people would let a
certificate hide again. I wanted to build that part, a log that keeps one history across machines while
messages get lost and machines crash.

### What my log does

- **replicates every entry to every node, in the same order**. Entries are certificate records like
  `{"domain": "google.com", "issuer": "DigiNotar"}`.
- **stays correct on a bad network**: lost messages are resent, duplicates are ignored, and a split
  network never leads to two different histories.
- **survives crashes**: a node saves every message to disk before using it, so after a restart it reloads
  its log and catches up.
- **keeps each log as a Merkle tree (RFC 6962)**, so logs can be compared by their root hash, and a client
  can check with a proof that an entry is in the log, or that nothing in an older log was changed.

It comes with a **chaos script** that throws random crashes, restarts and partitions at a cluster, a
**live cluster** of real processes talking over UDP, and a **visualization** that plays back both.

## 2. Quick start

Python 3.12 or newer. Run everything from the repo root.

```
git clone https://github.com/aliyounis9/ct-log.git
cd ct-log
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m ctlog
```

`python -m ctlog` opens a menu:

```
CT log: a Certificate Transparency log replicated across several nodes
  1  run all the tests (pytest, about 3 minutes)
  2  run the chaos script: a simulated run with random crashes, restarts and
     partitions on a lossy network, then checks on the result (about 10 s)
  3  start a live cluster: one process per node over UDP, and a prompt to submit
     entries, inspect the logs, crash and restart nodes, split the network
  4  open the visualization: plays back a saved run in the browser
  q  quit
choose:
```

Every question after that has a default in `[brackets]`; Enter takes it. Ctrl-C goes back to the menu.

A good first tour: **2** (Enter at every question, then `y` to open it in the browser), then **3** (Enter
at every question, then try the commands it prints).

## 3. Tests

```
python -m pytest -q
```

Or menu item 1. It takes about 3 minutes. There is one test file per module, plus two that run whole
clusters on the simulated network:

- `test_replication.py`: logs end up identical on perfect, duplicating, mixed and 90%-loss networks; a
  restarted node catches up; a partition causes no conflict and heals.
- `test_chaos.py`: a full chaos run passes every check, and the same seed gives the same run.

`test_merkle.py` checks the root against a reference implementation and that tampered proofs are rejected.

## 4. The chaos script

A simulated run (one process, simulated clock) that randomly drops, duplicates and delays messages, splits
the network, and crashes and restarts nodes, then checks the result. The same seed always gives the same run.

It asks for a seed, the number of nodes (2 to 13), how many nodes can be down at once, and the network
conditions. A run has two phases:

- **unstable, 40 s**: entries are submitted to random nodes while nodes crash and restart and the network
  splits and heals.
- **stable, 20 s**: no more crashes or partitions (messages are still lost), so the nodes can catch up.

Every 0.5 s it checks with Merkle consistency proofs that no two logs conflict and no node lost an entry.
At the end:

```
checks:
  ok    faults happened: 12 crashes, 11 restarts, 6 partitions, 14 submits rejected (sent to a crashed node)
  ok    no conflicts and nothing lost at any of the 121 snapshots
  ok    11 of 11 restarted nodes came back with every entry they had when they crashed (11 had some, the others had none yet)
  ok    all 5 nodes are running with the same 26 entries (root 97f02d72)
  ok    all 26 accepted entries are in the log exactly once, in the order each node got them
  ok    all 26 accepted entries have an inclusion proof that checks out against another node's root
all 6 checks hold
```

The run is saved to `recordings/` for the visualization. Without the menu:

```
python -m ctlog.chaos_script --seed 7 --nodes 10 --max-crashed 4 --drop 0.3 --duplicate 0.3 --latency 1 200
```

## 5. The live cluster

Menu item 3 (or `python -m ctlog start`) starts one process per node and a network process, all on
localhost over UDP (ports 9000-9013 and 10000-10013 must be free). Nodes never talk directly: every message
goes through the network process, which drops, duplicates and delays it. The default network is harsh on
purpose (90% dropped, 80% duplicated), so a new entry can take a few seconds to reach every log.

It prints every command with an example, then opens the `ctlog>` prompt (`help COMMAND` explains one):

| Command | What it does |
|---|---|
| `submit a google.com DigiNotar` | sends an entry to node `a` |
| `inspect` | every node's log side by side, with each node's Merkle root |
| `status a` | what `a` holds right now, and which nodes its entries are waiting for |
| `prove a 0` | checks that entry 0 is in `a`'s log, against another node's root |
| `consistent a b` | checks that the shorter of the two logs is the start of the longer one |
| `partition a b` | splits the network into {a b} and the rest |
| `heal` | joins the network again |
| `conditions 0.2 0.1 10 200` | drop 20%, duplicate 10%, delay 10-200 ms |
| `network` | partitions, conditions and message counts |
| `crash b` / `restart b` | kills `b`, then starts it again from its file on disk |
| `quit` | stops everything |

```
ctlog> submit a google.com DigiNotar b minerva.edu LetsEncrypt c bank.com Sectigo
a: ok
b: ok
c: ok
ctlog> inspect
  #  a                           b                           c                           d                           e
  0  minerva.edu (LetsEncrypt)   minerva.edu (LetsEncrypt)   minerva.edu (LetsEncrypt)   minerva.edu (LetsEncrypt)   minerva.edu (LetsEncrypt)
  1  bank.com (Sectigo)          bank.com (Sectigo)          bank.com (Sectigo)          bank.com (Sectigo)          bank.com (Sectigo)
  2  google.com (DigiNotar)      google.com (DigiNotar)      google.com (DigiNotar)      google.com (DigiNotar)      google.com (DigiNotar)
identical, 3 entries
roots: a 206d8bce   b 206d8bce   c 206d8bce   d 206d8bce   e 206d8bce
```

Things to try:

| Do this | What happens |
|---|---|
| `crash d`, then `submit a example.com Sectigo` | the entry waits for `d` (`status a` shows "waiting for ... d") |
| `restart d` | `d` reloads its log, catches up, and the entry is added everywhere |
| `partition a b`, then submit to `a` and to `c` | neither side adds anything, so there's no conflict |
| `heal` | both entries are added everywhere, in the same order |

If you choose to record the session, it's saved to `recordings/` when you quit.

## 6. The visualization

`viz/replay.html` plays back a recording in the browser, offline. After a run, the menu offers to open it
directly; menu item 4 opens the empty page, where **LOAD RECORDING** picks a file from `recordings/`.

- **Cluster**: each node with its state, size and root (same color = same root), partitions as separate
  boxes, and the messages between nodes. Click a node to see inside it.
- **Event log**: every submit, crash, restart, partition and heal.
- **Chart**: each node's log size over time.
- **Invariants** and **final checks**: the checks at the current moment and at the end of the run.

Space plays and pauses; ← and → step; clicking the chart jumps.

## 7. How it works

Each node passes entries through two layers:

```
node a                                                                node b
submit --> TOB --> FIFO --> ~~~~~~~~~ network ~~~~~~~~~ --> FIFO --> TOB --> log
```

- **FIFO broadcast** (`fifo_broadcast.py`) numbers each node's messages, ignores duplicates, holds messages
  that arrive early until the gap is filled, and resends what other nodes are missing. Every new message is
  saved to disk before it's used, so a restarted node reloads its log and never reuses a number.
- **Total order broadcast** (`total_order_broadcast.py`) gives each entry a Lamport timestamp and adds it to
  the log only once every other node has moved past that timestamp. Every node applies the same rule to the
  same timestamps, so every node gets the same order. Idle nodes send heartbeats so they don't hold others up.
- **The log** (`log.py`, `merkle.py`) is append-only and computes the Merkle root and proofs.

**The Merkle tree** ([RFC 6962, section 2.1][rfc6962-merkle]): each entry is hashed into a leaf, and pairs
of hashes are hashed together up to a single root. The root sums up the whole log, so two nodes with the
same root have identical logs, and changing any entry changes it. An inclusion proof is the few hashes
needed to rebuild the root from one entry (about log₂ n of them), and a consistency proof shows that an
older root is the start of a newer one, so nothing was changed or removed. Leaves and inner nodes are
hashed with different prefixes (`0x00` and `0x01`), so one can't pass for the other.

![A Merkle tree of 4 entries, with the inclusion proof for entry e2](viz/merkle_tree.svg)

*A log of 4 entries. H is SHA-256 and `|` joins the bytes. To check that `e2` is in the log, a client needs
only the proof `[h3, h01]`: it hashes `e2` into `h2`, combines it with `h3` into `h23`, then with `h01` into
the root, and compares that with the root it trusts.*

Because a node waits to hear from every other node, a crashed or cut-off node pauses new entries everywhere
until it's back. That's deliberate: during a partition the log stops rather than let two sides build
different histories.

The protocol code is the same in the simulation and the live cluster; only the clock and the network change:

| | simulation (tests, chaos script) | live cluster |
|---|---|---|
| nodes | one process | one process per node |
| clock | simulated (`sim_scheduler.py`) | real (`live/asyncio_scheduler.py`) |
| network | `network.py`, in memory | the same `Network`, in its own process, over UDP |

## 8. Code layout

| Where | What |
|---|---|
| `ctlog/` | the protocol: `log.py`, `merkle.py`, `storage.py`, `fifo_broadcast.py`, `total_order_broadcast.py`, `node.py`, `network.py`, `faults.py`, `sim_scheduler.py` |
| `ctlog/chaos_script/` | the chaos script |
| `ctlog/live/` | the live cluster |
| `ctlog/menu.py` | the menu |
| `viz/replay.html` | the visualization |
| `tests/` | the tests |

## References

- Google Security Blog, [An update on attempted man-in-the-middle attacks][google-blog] (August 29, 2011)
- Fox-IT, [Black Tulip: report of the investigation into the DigiNotar certificate authority breach][fox-it]
  (2012), commissioned by the Dutch government
- IEEE Spectrum, [DigiNotar certificate authority breach crashes e-government in the Netherlands][ieee] (2011)
- [RFC 6962: Certificate Transparency][rfc6962] (the version browsers implement)
- [RFC 9162: Certificate Transparency Version 2.0][rfc9162]

[google-blog]: https://security.googleblog.com/2011/08/update-on-attempted-man-in-middle.html
[fox-it]: https://zoek.officielebekendmakingen.nl/blg-191225.pdf
[ieee]: https://spectrum.ieee.org/diginotar-certificate-authority-breach-crashes-egovernment-in-the-netherlands
[rfc6962]: https://www.rfc-editor.org/rfc/rfc6962
[rfc6962-merkle]: https://www.rfc-editor.org/rfc/rfc6962#section-2.1
[rfc9162]: https://www.rfc-editor.org/rfc/rfc9162
