from backend.app.services.knowledge.graph_views import global_view, local_view


def test_atlas_small_catalogue_uses_real_ids_and_group_totals(test_graph_store):
    store = test_graph_store
    small = global_view(store)
    assert small["mode"] == "members"
    assert {"ORPHA:910", "ORPHA:303"} <= {n["id"] for n in small["nodes"]}
    grouped = global_view(store, budget=1)
    assert grouped["mode"] == "groups"
    group = grouped["groups"][0]
    page = global_view(store, group["id"], budget=1)
    assert page["displayed_members"] == 1 and page["total"] == group["members"]


def test_neighborhood_both_directions_and_second_hop_use_original_evidence(test_graph_store):
    store = test_graph_store
    first = local_view(store, "ORPHA:910")
    expanded = local_view(store, "ORPHA:910", 2)
    reverse = local_view(store, "DX:bcc")
    risk = next(
        e
        for e in first["edges"]
        if e["object"] == "DX:bcc" and e["relation"] == "increased_risk"
    )
    assert any(
        e["id"] == risk["id"] and e["subject"] == "ORPHA:910" for e in reverse["edges"]
    )
    assert store.evidence(risk["evidence_id"], first["version"])["url"]
    assert {e["id"] for e in first["edges"]} <= {e["id"] for e in expanded["edges"]}
    assert any(e["hop"] == 2 for e in expanded["edges"])
    assert all(n["degree"] >= 1 for n in first["nodes"])
    labels = local_view(store, "HAM10000:v1:akiec")
    assert {"DX:ak", "DX:bowen"} <= {n["id"] for n in labels["nodes"]}
