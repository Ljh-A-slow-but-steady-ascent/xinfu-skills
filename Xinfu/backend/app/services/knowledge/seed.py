"""Clinically sourced entries used by the bundled knowledge release."""

from backend.app.services.knowledge.candidates import HAM_LABELS, PAD_LABELS, ZERO_LABELS, zero_id

SEED_VERSION = "xinfu-2026.11.1"
XP = "ORPHA:910"
DEB = "ORPHA:303"
EB = zero_id("epidermolysis bullosa")
XP_FEATURES = {
    "HP:0003593": ("婴儿期起病", "Infantile onset", ["幼年起病"], "皮肤改变最早在哪个月龄出现？出生后第一个月到一岁间是否已出现？"),
    "HP:0001480": ("雀斑样色素沉着", "Freckling", ["雀斑", "面部雀斑样色素沉着"], "两岁前，脸上或其他日晒部位是否已经出现密集的雀斑样斑点？"),
    "HP:0000992": ("皮肤光敏", "Cutaneous photosensitivity", ["日晒反应", "日晒后红斑", "光敏感"], "短时间日晒后，是否出现明显且持续的红斑、灼痛或水疱？"),
}
DEB_FEATURES = {
    "HP:0000987": ("瘢痕形成", "Atypical scarring of skin", ["皮肤瘢痕", "留疤", "瘢痕"], "以往的水疱愈合后，原部位是否留下持久的瘢痕？"),
    "HP:0008066": ("皮肤水疱", "Abnormal blistering of the skin", ["水疱", "水泡", "反复起疱"], "轻微摩擦后，手足、膝肘等部位是否反复出现水疱或糜烂？"),
}
QUESTIONS = XP_FEATURES | DEB_FEATURES

LESIONS = {
    "nevus": ("色素痣", "Melanocytic naevus", "常为界限清楚、颜色较均匀的斑或丘疹。可出现在面部、躯干及四肢，多年保持相似外观。新出现或持续变化、异于其余痣的病灶需要与黑色素瘤鉴别。", "melanocytic-naevus"),
    "bcc": ("基底细胞癌", "Basal cell carcinoma", "结节型常见半透明或珍珠样丘疹、卷边及扩张血管，可结痂或溃破。多见于头颈日晒处，浅表型可出现在躯干。色素性与浅表病灶可分别与色素痣、黑色素瘤或日光性角化病相似。", "basal-cell-carcinoma"),
    "ak": ("日光性角化病", "Actinic keratosis", "触感粗糙，常呈带鳞屑的红斑或角化斑，常见于头皮、面、耳及手背等长期日晒部位。明显增厚、压痛、溃破或持续增大时，鉴别皮肤鳞状细胞癌。", "actinic-keratosis"),
    "sk": ("脂溢性角化病", "Seborrhoeic keratosis", "典型为边界清楚、表面疣状、像贴在皮肤上的丘疹或斑块。较常见于面部、颈部和躯干，成人可多发。深色或受刺激的病灶可与黑色素瘤、基底细胞癌或鳞状细胞癌相似。", "seborrhoeic-keratosis"),
    "scc": ("皮肤鳞状细胞癌", "Cutaneous squamous cell carcinoma", "可表现为逐渐增大的角化性或结痂性结节，可有压痛或溃疡。常见于面耳、手背等日晒处，也可发生在慢性瘢痕。与日光性角化病、Bowen 病及其他角化性病灶鉴别。", "cutaneous-squamous-cell-carcinoma"),
    "melanoma": ("黑色素瘤", "Melanoma", "可表现为新出现或持续变化的斑、斑块或结节，常见不对称、边界不规则或颜色不均，也可缺乏色素。需查看全身及掌跖、甲等部位，鉴别色素痣、色素性基底细胞癌和脂溢性角化病。", "melanoma"),
    "bowen": ("鲍恩病（皮肤鳞状细胞原位癌）", "Bowen disease", "可表现为持续存在的红色鳞屑性斑块，常有清楚边界。", "intraepidermal-squamous-cell-carcinoma"),
    "solar-lentigo": ("日光性黑子", "Solar lentigo", "常见于长期日晒的面部和手背，表现为界限清楚的棕色斑。", "solar-lentigo"),
    "lichenoid-keratosis": ("苔藓样角化病", "Lichenoid keratosis", "常见单发、轻度鳞屑性红褐色病灶，常在躯干或上肢。", "lichenoid-keratosis"),
    "dermatofibroma": ("皮肤纤维瘤", "Dermatofibroma", "常为四肢坚实丘疹，侧向挤压时表面可凹陷。", "dermatofibroma"),
    "vascular": ("血管性病变", "Vascular skin lesions", "HAM10000 收录血管瘤、血管角化瘤、化脓性肉芽肿及出血性病变。", ""),
}


def node(id, kind, name, english="", *, aliases=(), scope="", summary="", metadata=None):
    return dict(id=id, kind=kind, name=name, english=english, aliases=list(aliases), scope=scope,
                summary=summary, metadata=metadata or {})


def evidence(id, title, url, version, locator, summary="", *, available="摘要与原文链接", quote=""):
    return dict(id=id, title=title, url=url, version=version, locator=locator,
                summary=summary, available=available, quote=quote)


def edge(subject, relation, object, evidence_id, *, priority=0, metadata=None):
    return dict(subject=subject, relation=relation, object=object, evidence_id=evidence_id,
                priority=priority, metadata=metadata or {})


def seed():
    nodes = {
        XP: node(XP, "disease", "色素性干皮病", "Xeroderma pigmentosum", aliases=["XP"], scope="rare_skin",
                 summary="可在幼年出现日晒部位的雀斑样色素沉着和不同程度的皮肤光敏。紫外线相关皮肤肿瘤风险升高，包括基底细胞癌、皮肤鳞状细胞癌和黑色素瘤。"),
        DEB: node(DEB, "disease", "营养不良型大疱性表皮松解症", "Dystrophic epidermolysis bullosa", aliases=["DEB", "难治型大疱性表皮松解症"], scope="rare_skin",
                  summary="皮肤脆性增高，轻微外力可诱发水疱或糜烂，愈合可遗留瘢痕及粟丘疹。表现因亚型而异。"),
    }
    sources = {
        "XP:clinical": evidence("XP:clinical", "GeneReviews · Xeroderma Pigmentosum",
            "https://pubmed.ncbi.nlm.nih.gov/20301571/#abstract", "2022-03-24", "Abstract · Clinical characteristics",
            "面部雀斑样色素沉着通常在两岁前出现。部分患者轻微日晒后有严重晒伤或持续红斑。",
            quote="marked freckle-like pigmentation of the face before age two years"),
        "XP:risk": evidence("XP:risk", "GeneReviews · Xeroderma Pigmentosum",
            "https://pubmed.ncbi.nlm.nih.gov/20301571/#abstract", "2022-03-24", "Abstract · Clinical characteristics",
            "XP 患者在幼年即可出现紫外线相关皮肤肿瘤，基底细胞癌、鳞状细胞癌和黑色素瘤风险升高。",
            quote="Greatly increased risk of sunlight-induced cutaneous neoplasms (basal cell carcinoma, squamous cell carcinoma, melanoma)"),
        "DEB:clinical": evidence("DEB:clinical", "GeneReviews · Dystrophic Epidermolysis Bullosa",
            "https://www.ncbi.nlm.nih.gov/books/NBK1304/?report=reader#:~:text=heals%20with%20scarring", "NBK1304", "Clinical Characteristics · Dominant DEB Phenotypes",
            "DEB 患者轻微摩擦后可起疱。显性 DEB 的水疱可局限于手足、膝肘，愈合后仍可留瘢痕。",
            quote="Blistering may be relatively benign but nonetheless heals with scarring."),
        "PAD:paper": evidence("PAD:paper", "PAD-UFES-20 · 数据集论文",
            "https://doi.org/10.1016/j.dib.2020.106221", "2020 / v1", "Data Description · Diagnostic labels",
            "PAD-UFES-20 将 Bowen 病记入 SCC 标签。"),
        "HAM:paper": evidence("HAM:paper", "HAM10000 · 数据集论文",
            "https://doi.org/10.1038/sdata.2018.161", "2018 / v1", "Methods · Diagnostic categories",
            "akiec 包含日光性角化病和上皮内癌。bkl 包含脂溢性角化病、日光性黑子及苔藓样角化病。"),
    }
    edges = [edge(XP, "increased_risk", "DX:" + disease, "XP:risk", priority=100)
             for disease in ("bcc", "scc", "melanoma")]
    for illness, features, source in [(XP, XP_FEATURES, "XP:clinical"), (DEB, DEB_FEATURES, "DEB:clinical")]:
        for id, (name, english, aliases, _) in features.items():
            nodes[id] = node(id, "phenotype", name, english, aliases=aliases, scope="skin",
                             metadata={"clinical_feature": id != "HP:0003593", "onset": id == "HP:0003593"})
            edges.append(edge(illness, "has_phenotype", id, source, priority=100))
    for key, (cn, en, summary, slug) in LESIONS.items():
        id = "DX:" + key
        nodes[id] = node(id, "disease", cn, en, scope="skin", summary=summary)
        source = "DX:" + key
        if slug:
            sources[source] = evidence(source, f"DermNet · {en}", "https://dermnetnz.org/topics/" + slug,
                                       "DermNet 网页", "Clinical features / Differential diagnosis", summary)
        nodes[id]["metadata"]["evidence_ids"] = [source if slug else "HAM:paper"]
    for disease in ("ak", "sk", "nevus", "scc", "dermatofibroma"):
        sources.setdefault("DX:bcc-differential", evidence("DX:bcc-differential", "DermNet · Basal cell carcinoma in skin of colour",
            "https://dermnetnz.org/topics/basal-cell-carcinoma-in-skin-of-colour#differential-diagnosis",
            "DermNet 网页", "What is the differential diagnosis of basal cell carcinoma?",
            "根据病灶外观，BCC 可与日光性角化病、痣、脂溢性角化病、鳞状细胞癌等鉴别。"))
        edges.append(edge("DX:bcc", "differential", "DX:" + disease, "DX:bcc-differential"))
    for raw, (english, cn, target) in PAD_LABELS.items():
        id = "PAD-UFES-20:v1:" + raw
        nodes[id] = node(id, "label", cn, english, aliases=[raw], scope="skin",
                         metadata={"dataset": "PAD-UFES-20", "version": "v1", "raw_label": raw})
        edges.append(edge(id, "maps_to", "DX:" + target, "PAD:paper", priority=30))
        if raw == "SCC":
            edges.append(edge(id, "includes", "DX:bowen", "PAD:paper", priority=30))
    for raw, (cn, targets) in HAM_LABELS.items():
        id = "HAM10000:v1:" + raw
        nodes[id] = node(id, "label", cn, aliases=[raw], scope="skin",
                         metadata={"dataset": "HAM10000", "version": "v1", "raw_label": raw})
        for target in targets:
            relation = "includes" if len(targets) > 1 else "maps_to"
            edges.append(edge(id, relation, "DX:" + target, "HAM:paper", priority=30))
    for en, cn in ZERO_LABELS.items():
        id = zero_id(en)
        nodes[id] = node(id, "disease", cn, en, scope="skin")
    nodes[EB]["metadata"]["evidence_ids"] = ["DEB:clinical"]
    edges.append(edge(DEB, "subclass_of", EB, "DEB:clinical", priority=50))
    return nodes, edges, sources
