"""Merkle tree hashes and proofs, as defined in RFC 6962 section 2.1."""

import hashlib

LEAF_PREFIX = b"\x00"
NODE_PREFIX = b"\x01"


def _sha256(data: bytes) -> bytes:
    """SHA-256 of data, as 32 raw bytes."""
    return hashlib.sha256(data).digest()


def leaf_hash(data: bytes) -> bytes:
    """The hash of one entry. The 0x00 prefix marks it as a leaf."""
    return _sha256(LEAF_PREFIX + data)


def node_hash(left: bytes, right: bytes) -> bytes:
    """The hash of an inner node. The 0x01 prefix marks it as an inner node."""
    return _sha256(NODE_PREFIX + left + right)


def _split(n: int) -> int:
    """The largest power of 2 smaller than n, so the left part is always a full tree."""
    if n < 2:
        raise ValueError("can only split 2 or more leaves")
    k = 1
    while k * 2 < n:
        k *= 2
    return k


def root(leaves: list[bytes]) -> bytes:
    """The root hash of a list of entries (MTH in the RFC)."""
    if len(leaves) == 0:
        return _sha256(b"")
    if len(leaves) == 1:
        return leaf_hash(leaves[0])
    k = _split(len(leaves))
    return node_hash(root(leaves[:k]), root(leaves[k:]))


# Used by the log, which has all the entries: building proofs


def inclusion_proof(leaves: list[bytes], index: int) -> list[bytes]:
    """The sibling hashes on the path from leaves[index] up to the root,
    closest sibling first (PATH in the RFC)."""
    if index < 0 or index >= len(leaves):
        raise ValueError(f"index {index} out of range for {len(leaves)} leaves")
    if len(leaves) == 1:
        return []
    k = _split(len(leaves))
    if index < k:
        return inclusion_proof(leaves[:k], index) + [root(leaves[k:])]
    return inclusion_proof(leaves[k:], index - k) + [root(leaves[:k])]


def consistency_proof(leaves: list[bytes], old_size: int) -> list[bytes]:
    """The hashes a client needs to rebuild both the old root (the first old_size
    leaves) and the new root (all leaves) from the same pieces (PROOF in the RFC)."""
    if old_size < 1 or old_size > len(leaves):
        raise ValueError(f"old size {old_size} out of range for {len(leaves)} leaves")
    return _subproof(old_size, leaves, True)


def _subproof(old_size: int, leaves: list[bytes], whole_old_tree: bool) -> list[bytes]:
    """SUBPROOF in the RFC. whole_old_tree is True while the first old_size leaves
    here are the entire old tree, so the client already has their hash (the old root)."""
    if old_size == len(leaves):
        if whole_old_tree:
            return []  # the client already has this hash: it's the old root
        return [root(leaves)]
    k = _split(len(leaves))
    if old_size <= k:
        # the old tree ends in the left part; the right part is only in the new tree
        return _subproof(old_size, leaves[:k], whole_old_tree) + [root(leaves[k:])]
    # the old tree fills the whole left part and ends in the right part
    return _subproof(old_size - k, leaves[k:], False) + [root(leaves[:k])]




def _root_from_inclusion_proof(
    leaf: bytes, index: int, size: int, proof: list[bytes]
) -> bytes:
    """Rebuilds the root from a leaf hash and its proof, following PATH backwards.
    Raises ValueError if the proof has the wrong number of hashes."""
    if size == 1:
        if proof:
            raise ValueError("proof is too long")
        return leaf
    if not proof:
        raise ValueError("proof is too short")
    k = _split(size)
    sibling = proof[-1]  # the last hash is the sibling at the top
    rest = proof[:-1]
    if index < k:
        # we are in the left part, so the sibling is on the right
        return node_hash(_root_from_inclusion_proof(leaf, index, k, rest), sibling)
    # we are in the right part, so the sibling is on the left
    return node_hash(
        sibling, _root_from_inclusion_proof(leaf, index - k, size - k, rest)
    )


def _roots_from_consistency_proof(
    old_size: int,
    new_size: int,
    whole_old_tree: bool,
    proof: list[bytes],
    old_root: bytes,
) -> tuple[bytes, bytes]:
    """Rebuilds (old root, new root) from the proof, following SUBPROOF backwards.
    Raises ValueError if the proof has the wrong number of hashes."""
    if old_size == new_size:
        if whole_old_tree:
            if proof:
                raise ValueError("proof is too long")
            return old_root, old_root  # the hash we already have
        if len(proof) != 1:
            raise ValueError("proof has the wrong length")
        return proof[0], proof[0]  # this part is the same in both trees
    if not proof:
        raise ValueError("proof is too short")
    k = _split(new_size)
    sibling = proof[-1]  # the last hash is the sibling at the top
    rest = proof[:-1]
    if old_size <= k:
        # the old tree is all in the left part: only the new root uses the sibling
        old, new = _roots_from_consistency_proof(
            old_size, k, whole_old_tree, rest, old_root
        )
        return old, node_hash(new, sibling)
    # the sibling is the full left part, which both trees share
    old, new = _roots_from_consistency_proof(
        old_size - k, new_size - k, False, rest, old_root
    )
    return node_hash(sibling, old), node_hash(sibling, new)


# Used by clients, which have only an entry, the tree size and the root: checking proofs

def verify_inclusion(
    entry: bytes, index: int, size: int, proof: list[bytes], expected_root: bytes
) -> bool:
    """True if the proof shows that entry is at index in the tree with expected_root.
    Never raises: a proof comes from a log we don't trust."""
    if index < 0 or index >= size:
        return False
    try:
        rebuilt = _root_from_inclusion_proof(leaf_hash(entry), index, size, proof)
    except ValueError:
        return False
    return rebuilt == expected_root


def verify_consistency(
    old_size: int, new_size: int, old_root: bytes, new_root: bytes, proof: list[bytes]
) -> bool:
    """True if the proof shows that the tree with old_root is the start of the tree
    with new_root. Never raises: a proof comes from a log we don't trust."""
    if old_size < 1 or old_size > new_size:
        return False
    try:
        old, new = _roots_from_consistency_proof(
            old_size, new_size, True, proof, old_root
        )
    except ValueError:
        return False
    return old == old_root and new == new_root
