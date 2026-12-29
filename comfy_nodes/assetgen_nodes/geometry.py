"""Array-only mesh measurements in the original Y-up TRELLIS coordinate system."""

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components


def components(n, faces):
    a = faces.ravel()
    b = faces[:, [1, 2, 0]].ravel()
    adj = csr_matrix((np.ones(len(a), dtype=np.bool_), (a, b)), shape=(n, n))
    return connected_components(adj, directed=False)[1]


def rows(a):
    a = np.ascontiguousarray(a)
    return a.view(f"V{a.dtype.itemsize * a.shape[1]}").ravel()


def weld(v, f):
    _, index, inverse = np.unique(rows(v + 0.0), return_index=True, return_inverse=True)
    return v[index], inverse.reshape(-1)[f].astype(np.int32)


def nested_shells(v, f, groups, counts, closed):
    """Screen for nested components by testing representative surface points, not centroids."""
    if len(counts) == 1:
        return {"detected": False, "method": "no disconnected shells", "tested": 0}
    order = np.argsort(-counts)
    # Test the 32 largest candidates against the largest component only.
    outer = groups == order[0]
    shell = f[outer]
    if not closed:
        return {"detected": None, "reason": "open or non-manifold mesh, parity unreliable"}
    points = []
    for group in order[1:33]:
        faces = f[groups == group]
        points.append(v[faces[np.linspace(0, len(faces) - 1, 5, dtype=int)]].mean(1))
    try:
        import trimesh

        body = trimesh.Trimesh(v, shell, process=False)
        inside = body.contains(np.vstack(points)).reshape(-1, 5)
        return dict(
            detected=bool(inside.all(1).any()),
            tested=len(points),
            method="5 face centres inside largest closed component, up to 32 satellites",
            candidates=int(inside.all(1).sum()),
        )
    except (ImportError, ValueError, RuntimeError) as exc:
        return dict(detected=None, reason=str(exc))


def topology(v, f, *, seams=False, markers=False):
    if not len(f) or not np.isfinite(v).all() or f.min() < 0 or f.max() >= len(v):
        raise ValueError("Empty, non-finite or invalid indexed geometry")
    raw = len(v)
    if seams:
        v, f = weld(v, f)
    n = len(v)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    cross = np.cross(b - a, c - a)
    collapsed = np.einsum("ij,ij->i", cross, cross) <= 1.0e-24
    del a, b, c, cross
    canon = rows(np.sort(f, axis=1))
    unique, first = np.unique(canon, return_index=True)
    duplicates = len(f) - len(unique)
    del unique, canon
    a = f.ravel()
    b = f[:, [1, 2, 0]].ravel()
    code = np.minimum(a, b).astype(np.int64) * n + np.maximum(a, b)
    order = np.argsort(code)
    edges, ix, counts = np.unique(code[order], return_index=True, return_counts=True)
    two = ix[counts == 2]
    direction = (a < b)[order]
    flipped = direction[two] == direction[two + 1]
    open_edges = int((counts == 1).sum())
    multi = int((counts > 2).sum())
    consistent = not flipped.any() and not multi
    closed = open_edges == 0 and multi == 0
    data = dict(
        vertices=raw,
        geometric_vertices=n,
        triangles=len(f),
        degenerate_faces=int(collapsed.sum()),
        duplicate_faces=duplicates,
        non_manifold_edges=multi,
        open_edges=open_edges,
        inconsistent_edges=int(flipped.sum()),
        consistent_winding=bool(consistent),
        watertight=closed,
        dimensions=np.ptp(v, axis=0).tolist(),
        self_intersections=None,
        self_intersection_note="Blender BVH on exported mesh only",
    )
    if markers:
        bad_faces = np.ones(len(f), dtype=bool)
        bad_faces[first] = False
        bad_faces |= collapsed
        bad = np.concatenate(
            (edges[counts != 2], edges[counts == 2][flipped], code[bad_faces.repeat(3)])
        )
        data["defect_edges"] = np.stack((v[bad // n], v[bad % n]), axis=1)[:4096].round(7).tolist()
        data["markers_truncated"] = len(bad) > 4096
    del a, b, order, code, edges, counts, two, ix, direction
    labels = components(n, f)
    _, groups, sizes = np.unique(labels[f[:, 0]], return_inverse=True, return_counts=True)
    data["components"] = len(sizes)
    data["largest_components"] = sorted(sizes.tolist(), reverse=True)[:10]
    data["internal_surfaces"] = nested_shells(v, f, groups.ravel(), sizes, closed)
    return data
