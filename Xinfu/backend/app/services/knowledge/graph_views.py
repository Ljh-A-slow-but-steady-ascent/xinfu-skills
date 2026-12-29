"""Bounded visual projections of the released graph. Aggregates are navigation only."""

from collections import Counter, defaultdict
from functools import lru_cache

from sqlalchemy import and_, case, func, or_, select

from backend.app.services.knowledge.store import edges, nodes, _node_record

ROOT = "ORPHA:89826"
OTHER = "directory:unclassified"
GROUP_NAMES = dict(
    zip(
        [
            "290836",
            "293815",
            "315350",
            "77240",
            "79353",
            "79362",
            "79374",
            "79377",
            "79382",
            "79384",
            "79385",
            "79386",
            "79387",
            "79389",
            "79390",
            "79391",
            "90077",
        ],
        [
            "系统性疾病伴皮肤受累",
            "中毒性皮肤病",
            "自身免疫性皮肤受累",
            "原发性淋巴水肿",
            "表皮疾病",
            "皮肤附属器异常",
            "皮肤色素异常",
            "真皮疾病",
            "皮下组织疾病",
            "罕见荨麻疹",
            "未分类遗传性皮肤病",
            "皮肤肿瘤或错构瘤",
            "代谢性皮肤受累",
            "早衰",
            "光敏性皮肤病",
            "免疫缺陷伴皮肤受累",
            "其他获得性皮肤病",
        ],
        strict=True,
    )
)
FEATURE_NAMES = {
    "Thickened skin": "皮肤增厚",
    "Short stature": "身材矮小",
    "Papule": "丘疹",
    "Erythema": "红斑",
    "Pruritus": "瘙痒",
    "Nystagmus": "眼球震颤",
    "Strabismus": "斜视",
    "Intellectual disability": "智力障碍",
    "Seizure": "癫痫发作",
    "Macule": "斑疹",
}


def incident_counts(conn, version, ids):
    degree = Counter()
    for col in (edges.c.subject, edges.c.object):
        degree.update(
            dict(
                conn.execute(
                    select(col, func.count())
                    .where(edges.c.version == version, col.in_(ids))
                    .group_by(col)
                ).all()
            )
        )
    return degree


@lru_cache(maxsize=6)
def catalogue(store, version):
    v = edges.c.version == version
    seed = select(edges.c.subject.label("grp"), edges.c.subject.label("member")).where(
        v, edges.c.relation == "subclass_of", edges.c.object == ROOT
    )
    tree = seed.cte("skin_tree", recursive=True)
    tree = tree.union(
        select(tree.c.grp, edges.c.subject)
        .join(edges, edges.c.object == tree.c.member)
        .where(v, edges.c.relation == "subclass_of")
    )
    with store.engine.connect() as conn:
        diseases = dict(
            conn.execute(
                select(nodes.c.id, nodes.c.name)
                .where(
                    nodes.c.version == version,
                    nodes.c.kind == "disease",
                    nodes.c.scope == "rare_skin",
                    func.coalesce(nodes.c["metadata"]["deprecated"].as_boolean(), False)
                    == False,
                )
                .order_by(nodes.c.name, nodes.c.id)
            ).all()
        )
        memberships = defaultdict(set)
        for group, member in conn.execute(
            select(tree.c.grp, tree.c.member).where(tree.c.member.in_(diseases))
        ):
            memberships[group].add(member)
        missing = set(diseases).difference(*(memberships.values()))
        if missing:
            memberships[OTHER] = missing
        names = store.find_ids([g for g in memberships if g != OTHER], version)
        features = defaultdict(dict)
        rows = conn.execute(
            select(edges.c.subject, edges.c.object, nodes.c.name)
            .join(nodes, and_(nodes.c.id == edges.c.object, nodes.c.version == version))
            .where(
                v, edges.c.relation == "has_phenotype", edges.c.subject.in_(diseases)
            )
        )
        for member, id, name in rows:
            features[member][id] = name
    # For directory diseases without a direct ORDO path, expose observed HPO facets.
    # A member can appear in several facets; global totals count distinct disease IDs.
    remaining = set(memberships.pop(OTHER, set()))
    for hp, label in (
        ("HP:0008066", "皮肤水疱"),
        ("HP:0010783", "红斑"),
        ("HP:0001072", "皮肤增厚"),
        ("HP:0000989", "瘙痒"),
        ("HP:0200034", "丘疹"),
        ("HP:0001010", "皮肤色素减退"),
    ):
        matches = {d for d in missing if hp in features[d]}
        if len(matches) >= 2:
            key = "facet:" + hp
            memberships[key] = matches
            names[key] = {"name": "伴" + label + "的病种"}
            remaining -= matches
    if remaining:
        memberships[OTHER] = remaining
    return diseases, memberships, names, features


def global_view(store, group="", offset=0, budget=32):
    version = store.stats()["version"]
    diseases, memberships, names, features = catalogue(store, version)
    groups = []
    projected = {}
    connectors = []
    for id, members in memberships.items():
        name = GROUP_NAMES.get(
            id.split(":")[-1], names.get(id, {}).get("name", "其他目录病种")
        )
        item = dict(id=id, name=name, kind="group", members=len(members), metadata={})
        groups.append(item)
        # Count unique diseases, not repeated annotations or clinical risk.
        counts = Counter(f for d in members for f in features[d])
        for f, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[
            :6
        ]:
            label = next(features[d][f] for d in members if f in features[d])
            projected[f] = dict(
                id=f,
                kind="phenotype",
                name=FEATURE_NAMES.get(label, label),
                metadata={},
            )
            connectors.append(
                dict(
                    id="aggregate:" + id + ":" + f,
                    subject=id,
                    object=f,
                    relation="aggregate",
                    count=count,
                    metadata={},
                )
            )
    groups.sort(key=lambda g: (-g["members"], g["id"]))
    if not group and len(diseases) > budget:
        root = dict(
            id="directory:skin", name="罕见皮肤病目录", kind="directory", metadata={}
        )
        connectors += [
            dict(
                id="directory:" + g["id"],
                subject=root["id"],
                object=g["id"],
                relation="directory_group",
                count=g["members"],
                metadata={},
            )
            for g in groups
        ]
        items = [root] + groups + list(projected.values())
        degree = Counter(
            id for edge in connectors for id in (edge["subject"], edge["object"])
        )
        return dict(
            mode="groups",
            version=version,
            center=root,
            nodes=[dict(n, degree=degree[n["id"]]) for n in items],
            edges=connectors,
            total=len(diseases),
            groups=groups,
            next_offset=None,
        )
    if group and group not in memberships:
        return None
    members = [id for id in diseases if not group or id in memberships[group]]
    current = members[offset : offset + budget]
    records = {}
    links = store.related_edges(
        current,
        relations=["has_phenotype", "increased_risk", "subclass_of"],
        version=version,
        per_entity=4,
    )
    picked = {}
    for id in current:
        # Include direct members together with a sample of their observed phenotypes.
        for e in links.get(id, []):
            if (e["relation"] == "has_phenotype" and e["subject"] == id) or (
                e["object"] in current and e["subject"] in current
            ):
                picked[e["id"]] = dict(e)
    ids = set(current) | {e[k] for e in picked.values() for k in ("subject", "object")}
    records.update(store.find_ids(ids, version))
    with store.engine.connect() as conn:
        degree = incident_counts(conn, version, ids)
    return dict(
        mode="members",
        version=version,
        center=None,
        group=next((g for g in groups if g["id"] == group), None),
        nodes=[dict(n, degree=degree[n["id"]], metadata={}) for n in records.values()],
        edges=list(picked.values()),
        groups=groups,
        total=len(members),
        displayed_members=len(current),
        next_offset=offset + budget if offset + budget < len(members) else None,
    )


def local_view(store, id, depth=1, kind="", relation="", batches=None, version=None):
    version = version or store.stats()["version"]
    center = store.node(id, version)
    if not center:
        return None
    id = center["id"]
    filters = [
        edges.c.version == version,
        or_(edges.c.subject == id, edges.c.object == id),
    ]
    counts = select(edges.c.relation, func.count()).where(*filters)
    if kind:
        other = case((edges.c.subject == id, edges.c.object), else_=edges.c.subject)
        counts = counts.join(
            nodes, and_(nodes.c.id == other, nodes.c.version == version)
        ).where(nodes.c.kind == kind)
    with store.engine.connect() as conn:
        totals = dict(conn.execute(counts.group_by(edges.c.relation)).all())
    pool = {id: center}
    picked = {}
    buckets = []
    for name, total in sorted(totals.items()):
        if relation and name != relation:
            continue
        end = min(total, 6 + 6 * (batches or {}).get(name, 0))
        start = max(0, end - 36)
        limit = end - start
        part = store.graph(
            id, version=version, relation=name, kind=kind, limit=limit, offset=start
        )
        pool.update((n["id"], n) for n in part["nodes"])
        picked.update((e["id"], dict(e, hop=1)) for e in part["edges"])
        buckets.append(dict(relation=name, total=total, shown=end, start=start))
    if depth == 2:
        anchors = list(pool.keys() - {id})
        # Direction, parallel relations and source IDs all come from the original records.
        neighbors = store.related_edges(
            sorted(anchors),
            version=version,
            relations=[relation]
            if relation
            else [
                "has_phenotype",
                "subclass_of",
                "increased_risk",
                "differential",
                "specified_absence",
                "has_annotation",
                "replaced_by",
                "maps_to",
                "includes",
            ],
            per_entity=5,
        )
        possible = {
            e[k]
            for group in neighbors.values()
            for e in group
            for k in ("subject", "object")
        } - pool.keys()
        with store.engine.connect() as conn:
            candidates = {
                row["id"]: _node_record(row)
                for row in conn.execute(
                    select(nodes).where(
                        nodes.c.version == version, nodes.c.id.in_(possible)
                    )
                ).mappings()
            }
        for anchor in sorted(neighbors):
            taken = 0
            for e in neighbors[anchor]:
                if e["id"] in picked or taken >= 3 or len(picked) >= 160:
                    continue
                other = e["object"] if anchor == e["subject"] else e["subject"]
                if other not in pool and len(pool) >= 110:
                    continue
                n = pool.get(other) or candidates.get(other)
                if n is None or (kind and n["kind"] != kind and other != id):
                    continue
                pool[other] = n
                picked[e["id"]] = {**e, "hop": 2}
                taken += 1
    with store.engine.connect() as conn:
        degree = incident_counts(conn, version, list(pool))
    origin_groups = []
    if center["scope"] == "rare_skin":
        _, membership, _, _ = catalogue(store, version)
        origin_groups = sorted(
            (g for g in membership if id in membership[g]),
            key=lambda g: (g == OTHER, len(membership[g]), g),
        )
    return dict(
        origin_group=origin_groups[0] if origin_groups else None,
        mode="local",
        version=version,
        center=center,
        nodes=[dict(n, degree=degree[n["id"]]) for n in pool.values()],
        edges=list(picked.values()),
        buckets=buckets,
        total=sum(b["total"] for b in buckets),
        depth=depth,
    )
