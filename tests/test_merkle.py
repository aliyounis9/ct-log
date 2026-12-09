import hashlib

import pytest

from ctlog import merkle

ENTRIES = [f"entry {i}".encode() for i in range(8)]

# Test data from transparency-dev/merkle, the Merkle tree library used by Google's
# transparency logs: LeafInputs() and RootHashes() in
# https://github.com/transparency-dev/merkle/blob/main/testonly/constants.go
# REFERENCE_ROOTS[i] is the root of the first i + 1 leaves.
REFERENCE_LEAVES = [
    bytes.fromhex(h)
    for h in [
        "",
        "00",
        "10",
        "2021",
        "3031",
        "40414243",
        "5051525354555657",
        "606162636465666768696a6b6c6d6e6f",
    ]
]
REFERENCE_ROOTS = [
    "6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d",
    "fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125",
    "aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77",
    "d37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7",
    "4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4",
    "76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef",
    "ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c",
    "5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328",
]


def test_leaf_hash_puts_0x00_in_front():
    assert merkle.leaf_hash(b"abc") == hashlib.sha256(b"\x00abc").digest()


def test_node_hash_puts_0x01_in_front():
    left, right = b"L" * 32, b"R" * 32
    assert merkle.node_hash(left, right) == hashlib.sha256(b"\x01" + left + right).digest()


@pytest.mark.parametrize("n, k", [(2, 1), (3, 2), (4, 2), (5, 4), (8, 4), (9, 8)])
def test_split_is_largest_power_of_2_below_n(n, k):
    assert merkle._split(n) == k


def test_split_needs_at_least_2_leaves():
    with pytest.raises(ValueError):
        merkle._split(1)


def test_empty_root_is_hash_of_nothing():
    assert merkle.root([]).hex() == (
        "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_root_of_one_entry_is_its_leaf_hash():
    assert merkle.root([b"a"]) == merkle.leaf_hash(b"a")


def test_root_of_3_entries():
    #       root
    #      /    \
    #     x      l2
    #    / \
    #   l0  l1
    l0, l1, l2 = [merkle.leaf_hash(e) for e in ENTRIES[:3]]
    expected = merkle.node_hash(merkle.node_hash(l0, l1), l2)
    assert merkle.root(ENTRIES[:3]) == expected


def test_root_of_5_entries():
    #            root
    #          /      \
    #        x         l4
    #      /   \
    #     y     z
    #    / \   / \
    #   l0 l1 l2 l3
    l0, l1, l2, l3, l4 = [merkle.leaf_hash(e) for e in ENTRIES[:5]]
    y = merkle.node_hash(l0, l1)
    z = merkle.node_hash(l2, l3)
    expected = merkle.node_hash(merkle.node_hash(y, z), l4)
    assert merkle.root(ENTRIES[:5]) == expected


@pytest.mark.parametrize("size", range(1, 9))
def test_root_matches_reference_implementation(size):
    assert merkle.root(REFERENCE_LEAVES[:size]).hex() == REFERENCE_ROOTS[size - 1]


@pytest.mark.parametrize("index", range(8))
def test_changing_any_entry_changes_the_root(index):
    tampered = list(ENTRIES)
    tampered[index] = b"tampered"
    assert merkle.root(tampered) != merkle.root(ENTRIES)


def test_swapping_two_entries_changes_the_root():
    swapped = [ENTRIES[1], ENTRIES[0]] + ENTRIES[2:]
    assert merkle.root(swapped) != merkle.root(ENTRIES)


def test_two_hashes_used_as_one_entry_dont_give_the_same_root():
    # without the 0x00/0x01 prefixes, these two different logs would have the same root
    a, b = b"A", b"B"
    fake_entry = merkle.leaf_hash(a) + merkle.leaf_hash(b)
    assert merkle.root([fake_entry]) != merkle.root([a, b])


# Inclusion proofs


def test_every_inclusion_proof_verifies():
    for size in range(1, 11):
        entries = [f"entry {i}".encode() for i in range(size)]
        expected_root = merkle.root(entries)
        for index in range(size):
            proof = merkle.inclusion_proof(entries, index)
            assert merkle.verify_inclusion(
                entries[index], index, size, proof, expected_root
            )


def test_one_entry_needs_no_proof():
    entries = [b"only"]
    assert merkle.inclusion_proof(entries, 0) == []
    assert merkle.verify_inclusion(b"only", 0, 1, [], merkle.root(entries))


def test_inclusion_proof_has_one_hash_per_level():
    # entry 2 of 5 is 3 levels below the root (see test_root_of_5_entries)
    assert len(merkle.inclusion_proof(ENTRIES[:5], 2)) == 3


def test_inclusion_proofs_match_rfc_example():
    # The 7-entry tree from RFC 6962 section 2.1.3, with the RFC's names:
    #
    #             hash
    #            /    \
    #           k      l
    #          / \    / \
    #         g   h  i   j
    #        / \ / \ / \  |
    #        a b c d e f d6
    #        | | | | | |
    #       d0 d1 d2 d3 d4 d5
    d = ENTRIES[:7]
    a, b, c, d_, e, f, j = [merkle.leaf_hash(entry) for entry in d]
    g = merkle.node_hash(a, b)
    h = merkle.node_hash(c, d_)
    i = merkle.node_hash(e, f)
    k = merkle.node_hash(g, h)
    l = merkle.node_hash(i, j)

    assert merkle.inclusion_proof(d, 0) == [b, h, l]
    assert merkle.inclusion_proof(d, 3) == [c, g, l]
    assert merkle.inclusion_proof(d, 4) == [f, j, k]
    assert merkle.inclusion_proof(d, 6) == [i, k]


def valid_inclusion_case():
    """Entry 2 of a 5-entry tree, with its proof and the root."""
    entries = ENTRIES[:5]
    return entries[2], 2, 5, merkle.inclusion_proof(entries, 2), merkle.root(entries)


def test_inclusion_rejects_wrong_entry():
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(b"other", index, size, proof, expected_root)


@pytest.mark.parametrize("wrong_index", [1, 3])
def test_inclusion_rejects_wrong_index(wrong_index):
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(entry, wrong_index, size, proof, expected_root)


@pytest.mark.parametrize("wrong_size", [3, 4, 9, 10])
def test_inclusion_rejects_wrong_size(wrong_size):
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(entry, index, wrong_size, proof, expected_root)


@pytest.mark.parametrize("other_size", [6, 7, 8])
def test_inclusion_cant_tell_sizes_with_the_same_path_apart(other_size):
    # In trees of 5 to 8 entries, entry 2 has the same path to the root (left of the
    # split at 4), so its proof is the same. The RFC 9162 algorithm accepts these too.
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert merkle.verify_inclusion(entry, index, other_size, proof, expected_root)


def test_inclusion_rejects_wrong_root():
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(entry, index, size, proof, merkle.root(ENTRIES))


@pytest.mark.parametrize("position", [0, 1, 2])
def test_inclusion_rejects_a_changed_hash(position):
    entry, index, size, proof, expected_root = valid_inclusion_case()
    proof[position] = b"\x00" * 32
    assert not merkle.verify_inclusion(entry, index, size, proof, expected_root)


def test_inclusion_rejects_proof_that_is_too_short():
    entry, index, size, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(entry, index, size, proof[:-1], expected_root)


@pytest.mark.parametrize("at_start", [True, False], ids=["extra-at-start", "extra-at-end"])
def test_inclusion_rejects_proof_that_is_too_long(at_start):
    # the proof is read from the end, so only the length check notices an extra hash at the start
    entry, index, size, proof, expected_root = valid_inclusion_case()
    extra = merkle.leaf_hash(b"extra")
    longer = [extra] + proof if at_start else proof + [extra]
    assert not merkle.verify_inclusion(entry, index, size, longer, expected_root)


def test_inclusion_rejects_hashes_in_the_wrong_order():
    entry, index, size, proof, expected_root = valid_inclusion_case()
    reversed_proof = list(reversed(proof))
    assert not merkle.verify_inclusion(entry, index, size, reversed_proof, expected_root)


@pytest.mark.parametrize("index, size", [(5, 5), (9, 5), (-1, 5), (0, 0)])
def test_inclusion_rejects_index_outside_the_tree(index, size):
    entry, _, _, proof, expected_root = valid_inclusion_case()
    assert not merkle.verify_inclusion(entry, index, size, proof, expected_root)


@pytest.mark.parametrize("entries, index", [(ENTRIES[:5], 5), (ENTRIES[:5], -1), ([], 0)])
def test_inclusion_proof_needs_an_index_inside_the_tree(entries, index):
    with pytest.raises(ValueError):
        merkle.inclusion_proof(entries, index)


# Consistency proofs


def test_every_consistency_proof_verifies():
    entries = [f"entry {i}".encode() for i in range(10)]
    for new_size in range(1, 11):
        new_root = merkle.root(entries[:new_size])
        for old_size in range(1, new_size + 1):
            old_root = merkle.root(entries[:old_size])
            proof = merkle.consistency_proof(entries[:new_size], old_size)
            assert merkle.verify_consistency(
                old_size, new_size, old_root, new_root, proof
            )


def test_consistency_proofs_match_rfc_example():
    # the same 7-entry tree as in test_inclusion_proofs_match_rfc_example
    d = ENTRIES[:7]
    a, b, c, d_, e, f, j = [merkle.leaf_hash(entry) for entry in d]
    g = merkle.node_hash(a, b)
    h = merkle.node_hash(c, d_)
    i = merkle.node_hash(e, f)
    k = merkle.node_hash(g, h)
    l = merkle.node_hash(i, j)

    assert merkle.consistency_proof(d, 3) == [c, d_, g, l]
    assert merkle.consistency_proof(d, 4) == [l]
    assert merkle.consistency_proof(d, 6) == [i, j, k]


def test_same_size_needs_no_proof_but_the_same_root():
    entries = ENTRIES[:5]
    same_root = merkle.root(entries)
    other_root = merkle.root(ENTRIES[1:6])
    assert merkle.consistency_proof(entries, 5) == []
    assert merkle.verify_consistency(5, 5, same_root, same_root, [])
    assert not merkle.verify_consistency(5, 5, same_root, other_root, [])


def valid_consistency_case():
    """A tree of 3 entries, the same tree after 2 more entries, and the proof between them."""
    old_entries, new_entries = ENTRIES[:3], ENTRIES[:5]
    proof = merkle.consistency_proof(new_entries, 3)
    return 3, 5, merkle.root(old_entries), merkle.root(new_entries), proof


@pytest.mark.parametrize("changed", [0, 1, 2])
def test_consistency_catches_a_rewritten_old_entry(changed):
    old_size, new_size, old_root, _, _ = valid_consistency_case()
    rewritten = list(ENTRIES[:5])
    rewritten[changed] = b"changed"
    proof = merkle.consistency_proof(rewritten, old_size)
    assert not merkle.verify_consistency(
        old_size, new_size, old_root, merkle.root(rewritten), proof
    )


def test_consistency_rejects_wrong_old_root():
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    wrong = merkle.root(ENTRIES[1:4])
    assert not merkle.verify_consistency(old_size, new_size, wrong, new_root, proof)


def test_consistency_rejects_wrong_new_root():
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    wrong = merkle.root(ENTRIES[1:6])
    assert not merkle.verify_consistency(old_size, new_size, old_root, wrong, proof)


@pytest.mark.parametrize("wrong_old_size", [2, 4])
def test_consistency_rejects_wrong_old_size(wrong_old_size):
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    assert not merkle.verify_consistency(
        wrong_old_size, new_size, old_root, new_root, proof
    )


@pytest.mark.parametrize("position", [0, 1, 2, 3])
def test_consistency_rejects_a_changed_hash(position):
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    proof[position] = b"\x00" * 32
    assert not merkle.verify_consistency(old_size, new_size, old_root, new_root, proof)


def test_consistency_rejects_proof_that_is_too_short():
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    assert not merkle.verify_consistency(
        old_size, new_size, old_root, new_root, proof[:-1]
    )


@pytest.mark.parametrize("at_start", [True, False], ids=["extra-at-start", "extra-at-end"])
def test_consistency_rejects_proof_that_is_too_long(at_start):
    old_size, new_size, old_root, new_root, proof = valid_consistency_case()
    extra = merkle.leaf_hash(b"extra")
    longer = [extra] + proof if at_start else proof + [extra]
    assert not merkle.verify_consistency(old_size, new_size, old_root, new_root, longer)


@pytest.mark.parametrize("old_size, new_size", [(5, 3), (0, 5), (0, 0)])
def test_consistency_rejects_impossible_sizes(old_size, new_size):
    _, _, old_root, new_root, proof = valid_consistency_case()
    assert not merkle.verify_consistency(old_size, new_size, old_root, new_root, proof)


@pytest.mark.parametrize("entries, old_size", [(ENTRIES[:5], 0), (ENTRIES[:5], 6), ([], 1)])
def test_consistency_proof_needs_an_old_size_inside_the_tree(entries, old_size):
    with pytest.raises(ValueError):
        merkle.consistency_proof(entries, old_size)


def test_consistency_rejects_extra_hash_when_old_tree_is_a_full_part():
    # 4 -> 5: the old tree is the left part of the new tree, so the proof is only [l4]
    # and the client uses the old root for the left part. An extra hash must be rejected.
    old_root, new_root = merkle.root(ENTRIES[:4]), merkle.root(ENTRIES[:5])
    proof = merkle.consistency_proof(ENTRIES[:5], 4)
    assert merkle.verify_consistency(4, 5, old_root, new_root, proof)
    longer = [merkle.leaf_hash(b"extra")] + proof
    assert not merkle.verify_consistency(4, 5, old_root, new_root, longer)
