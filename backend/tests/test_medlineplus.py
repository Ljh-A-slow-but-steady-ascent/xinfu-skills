from backend.app.services.knowledge.medlineplus import _link, skin_genetics


def test_skin_genetics_is_selected_by_disease_scope_instead_of_a_shared_alias():
    assert skin_genetics("Dystrophic epidermolysis bullosa")
    assert skin_genetics("Xeroderma pigmentosum")
    assert skin_genetics("Pachyonychia congenita")
    assert not skin_genetics("ADCY5-related dyskinesia")
    assert not skin_genetics("Nonsyndromic dilated cardiomyopathy")


def test_genetic_topic_links_require_the_same_disease_title():
    doc = {"title": "Junctional epidermolysis bullosa", "collection": "genetics", "mesh_ids": []}
    row = {"id": "ORPHA:305", "kind": "disease", "scope": "rare_skin", "weight": 65,
           "name": "交界型大疱性表皮松解症", "english": doc["title"]}
    broader = {**row, "id": "ORPHA:303", "english": "Dystrophic epidermolysis bullosa", "weight": 95}
    lookup = {doc["title"].lower(): [broader, row]}
    assert _link(doc, lookup)["id"] == "ORPHA:305"
