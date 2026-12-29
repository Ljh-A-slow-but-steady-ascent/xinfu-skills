from __future__ import annotations

from threading import Event
from time import monotonic, sleep

import pytest

from backend.app.database import CaseRepository, init_database
from backend.app.services.knowledge import phenotypes
from backend.app.services.knowledge.candidates import HAM_LABELS, PAD_LABELS, PAD_SET, ZERO_LABELS, ZERO_SET, candidate_metadata
from backend.app.services.knowledge.seed import DEB, SEED_VERSION, XP, edge, node, seed
from backend.app.services.rag.retriever import LocalRagRetriever


def test_versioned_labels_and_directional_evidence(test_graph_store):
    store = test_graph_store
    assert store.publish(SEED_VERSION, *seed(), statistics={}) == store.stats()
    assert store.stats()["labels"] == 13
    for dataset, labels in [("PAD-UFES-20", PAD_LABELS), ("HAM10000", HAM_LABELS)]:
        for label in labels:
            id = f"{dataset}:v1:{label}"
            assert id in {row["id"] for row in store.search(label)["items"]}
            assert store.graph(id)["edges"]

    pad_scc = store.graph("PAD-UFES-20:v1:SCC")["edges"]
    assert {(item["relation"], item["object"]) for item in pad_scc} == {("maps_to", "DX:scc"), ("includes", "DX:bowen")}
    assert {item["object"] for item in store.graph("HAM10000:v1:akiec")["edges"]} == {"DX:ak", "DX:bowen"}
    assert {item["object"] for item in store.graph("HAM10000:v1:bkl")["edges"]} == {
        "DX:sk", "DX:solar-lentigo", "DX:lichenoid-keratosis",
    }
    risk = store.graph("DX:bcc", relation="increased_risk")["edges"][0]
    assert (risk["subject"], risk["object"]) == (XP, "DX:bcc")
    assert any(item["id"] == risk["id"] for item in store.graph(XP)["edges"])
    scar = next(item for item in store.graph(DEB)["edges"] if item["object"] == "HP:0000987")
    for relation in (risk, scar):
        evidence = store.evidence(relation["evidence_id"], SEED_VERSION)
        assert evidence["url"].startswith("https://") and evidence["locator"] and evidence["quote"]


def test_worker_task_mapping_keeps_candidate_sets_separate(test_graph_store):
    store = test_graph_store
    modalities = ["image_only", "text_only", "image_text"]
    for mode in modalities:
        data = candidate_metadata({"candidate_set": PAD_SET, "prediction_mode": "supervised_multimodal_pad",
            "model_version": "test", "top_predictions": [
                {"raw_label": label, "label": english, "score": .5} for label, (english, _, _) in PAD_LABELS.items()
            ]}, mode)
        assert data["task"] == "lesion_classification"
        assert len([item for item in data["top_predictions"] if store.node(item["entity_id"])]) == 6
    zero = candidate_metadata({"candidate_set": ZERO_SET, "prediction_mode": "zero_shot_clip_cosine",
        "model_version": "test", "top_predictions": [
            {"label_en": label, "label": cn, "score": .4} for label, cn in ZERO_LABELS.items()
        ]}, "zero_shot")
    assert zero["task"] == "description_matching" and len(zero["top_predictions"]) == 10
    assert all(store.node(item["entity_id"]) and "label_entity_id" not in item for item in zero["top_predictions"])
    legacy = candidate_metadata({"top_predictions": [{"label": "BCC", "score": .5}]}, "image_text")
    assert "entity_id" not in legacy["top_predictions"][0]


def test_only_confirmed_hpo_enters_lirical_and_old_result_cannot_become_current(monkeypatch, create_visit, test_graph_store, test_database_url):
    store = test_graph_store
    store.publish("test-release", *seed(), statistics={"sources": {"HPO": {"version": "test-hpo"}}})
    monkeypatch.setattr(phenotypes, "knowledge_store", lambda: store)
    repo = CaseRepository(init_database(test_database_url))
    case = create_visit(repo, 1, age=8, sex="女", lesion_site="面部",
                        chief_complaint="面颊雀斑样色素沉着。", medical_history="短时间日晒后出现持续红斑。")
    service = phenotypes.PhenotypeService(repo)

    first_started, release_first = Event(), Event()
    inputs = []

    def simulate(packet, version):
        assert version == "test-hpo"
        inputs.append(packet["phenotypicFeatures"])
        if len(inputs) == 1:
            first_started.set()
            assert release_first.wait(8)
        return {"analysisMetadata": {"hpoVersion": version},
                "analysisResults": [{"diseaseId": XP, "posttestProbability": .5}]}

    monkeypatch.setattr(phenotypes, "_run_lirical", simulate)
    assert service.suggestions(case)[0]["status"] == "pending"
    with pytest.raises(ValueError, match="有效的 HPO"):
        service.confirm(case, "HP:9999999", "present", 1)
    service.confirm(case, "HP:0000992", "pending", 1)
    assert service.state(case)["phenopacket"]["phenotypicFeatures"] == []
    try:
        first = service.confirm(case, "HP:0001480", "present", 1)["job"]["job_id"]
        assert first_started.wait(5)
        second = service.confirm(case, "HP:0000992", "absent", 1)["job"]["job_id"]
        assert first != second
    finally:
        release_first.set()
    deadline = monotonic() + 8
    while monotonic() < deadline and service.get_job(case, second)["status"] != "COMPLETED":
        sleep(.03)
    assert service.get_job(case, first)["status"] == "COMPLETED"
    assert service.state(case)["job"]["job_id"] == second
    assert [{(item["type"]["id"], item["excluded"]) for item in batch} for batch in inputs] == [
        {("HP:0001480", False)}, {("HP:0001480", False), ("HP:0000992", True)},
    ]
    assert service.state(case)["job"]["job_id"] == second


def test_adaptive_questions_use_documented_frequencies_and_refresh_after_confirmation(monkeypatch, create_visit, test_graph_store, test_database_url):
    store = test_graph_store
    nodes, relations, sources = seed()
    source = "XP:risk"
    light, freckling, scarring, blistering = "HP:0000992", "HP:0001480", "HP:0000987", "HP:0008066"
    relations.extend([
        edge(XP, "has_phenotype", freckling, source, metadata={"frequency": "HP:0040280"}),
        edge(DEB, "specified_absence", freckling, source),
        edge(XP, "has_phenotype", scarring, source, metadata={"frequency": "3/5"}),
        edge(DEB, "has_phenotype", scarring, source, metadata={"frequency": "40%"}),
        edge(XP, "has_phenotype", blistering, source, metadata={"frequency": "Very frequent (99-80%)"}),
        edge(DEB, "has_phenotype", blistering, source, metadata={"frequency": ""}),
    ])
    store.publish("test-adaptive", nodes, relations, sources, statistics={"sources": {"HPO": {"version": "test-hpo"}}})
    monkeypatch.setattr(phenotypes, "knowledge_store", lambda: store)
    repo = CaseRepository(init_database(test_database_url))
    case = create_visit(repo, 1, age=8, sex="女", lesion_site="面部",
                        chief_complaint="日晒反应", medical_history="")
    service = phenotypes.PhenotypeService(repo)
    inputs = []

    def simulate(packet, version):
        inputs.append({(item["type"]["id"], item["excluded"]) for item in packet["phenotypicFeatures"]})
        xp_score = .1 if (freckling, True) in inputs[-1] else .5
        return {"analysisMetadata": {"hpoVersion": version}, "analysisResults": [
            {"diseaseId": XP, "posttestProbability": xp_score},
            {"diseaseId": DEB, "posttestProbability": 1 - xp_score},
        ]}

    def completed(job_id):
        deadline = monotonic() + 8
        while monotonic() < deadline:
            job = service.get_job(case, job_id)
            if job["status"] == "COMPLETED":
                return job
            assert job["status"] in {"QUEUED", "RUNNING"}, job
            sleep(.03)
        pytest.fail("Ranking did not finish")

    monkeypatch.setattr(phenotypes, "_run_lirical", simulate)
    assert service.questions(case) == []
    first = completed(service.confirm(case, light, "present", 1)["job"]["job_id"])
    questions = service.questions(case)
    assert [item["hpo_id"] for item in questions] == [freckling, scarring]
    assert questions[0]["information_gain"] == pytest.approx(1.0)
    assert questions[0]["frequency_coverage"] == 1.0
    assert questions[1]["information_gain"] > 0
    assert questions[0]["ranking_job_id"] == first["job_id"]
    saved = service.confirm(case, freckling, "absent", 1, ranking_job_id=questions[0]["ranking_job_id"])
    with pytest.raises(phenotypes.StaleRankingError):
        service.confirm(case, scarring, "present", 1, ranking_job_id=questions[1]["ranking_job_id"])
    second = completed(saved["job"]["job_id"])
    assert second["job_id"] != first["job_id"]
    assert second["result"]["skin_candidates"][0]["id"] == DEB
    assert inputs == [{(light, False)}, {(light, False), (freckling, True)}]
    updated = service.questions(case)
    assert [item["hpo_id"] for item in updated] == [scarring]
    assert updated[0]["information_gain"] < questions[1]["information_gain"]


def test_legacy_citations_still_resolve(monkeypatch):
    monkeypatch.delenv("XINFU_KNOWLEDGE_DSN", raising=False)
    retriever = LocalRagRetriever()
    id = "GUIDE_AAD_BASAL_CELL_CARCINOMA#C01"
    evidence = retriever.read([id])
    assert evidence[0]["id"] == id and evidence[0]["citation"]["section"]


def test_visit_recommends_phenotypes_from_current_note_before_ranking(monkeypatch, create_visit, test_graph_store, test_database_url):
    store = test_graph_store
    entities, relations, sources = seed()
    entities["HP:0000989"] = node("HP:0000989", "phenotype", "Pruritus", "Pruritus", scope="skin",
                                 metadata={"clinical_feature": True})
    entities["HP:0200034"] = node("HP:0200034", "phenotype", "Papule", "Papule", aliases=["Skin papule"],
                                 scope="skin", metadata={"clinical_feature": True})
    store.publish("test-visit-terms", entities, relations, sources, statistics={})
    monkeypatch.setattr(phenotypes, "knowledge_store", lambda: store)
    repo = CaseRepository(init_database(test_database_url))
    case = create_visit(repo, 1, age=25, sex="女", lesion_site="面部",
                        chief_complaint="面部反复发痒。查体记录 Skin papule。", medical_history="")
    service = phenotypes.PhenotypeService(repo)

    suggested = {item["hpo_id"]: item for item in service.suggestions(case)}
    assert suggested["HP:0000989"]["source_text"] == "面部反复发痒。"
    assert suggested["HP:0200034"]["source_text"] == "查体记录 Skin papule。"
    assert service.observations(case) == []
    assert service.state(case)["job"] is None

    itch = suggested["HP:0000989"]
    service.confirm(case, itch["hpo_id"], "present", 1, source_type="history", source_text=itch["source_text"])
    assert service.observations(case)[0]["source_text"] == itch["source_text"]
    assert "HP:0000989" not in {item["hpo_id"] for item in service.suggestions(case)}

    repo.update_case_record(case, {"chief_complaint": "查体记录已经修订。"})
    with pytest.raises(phenotypes.StaleRankingError):
        service.confirm(case, "HP:0200034", "present", 1, source_type="history",
                        source_text=suggested["HP:0200034"]["source_text"])
