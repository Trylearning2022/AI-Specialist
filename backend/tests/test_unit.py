"""Kiểm thử đơn vị các thành phần lõi (không cần dịch vụ chạy)."""
from aicommon.markdown import chunk_markdown, insert_ids, normalize_vn_structure, parse_sections, section_text
from aicommon.text import detect_legacy, numbers, tcvn3_to_unicode, unaccent
from services.orchestrator.verifier import REFUSAL, check_citations, verify_a, verify_b

DOC = """---
id: QD-1-2026
so_hieu: "1/QĐ-X"
ten: "Thử"
---

# Thử

## Chương I. CHUNG
<!-- id: QD-1-2026.C1 -->

### Điều 1. Thời hạn
<!-- id: QD-1-2026.D1 -->

1. Thời hạn là 05 năm.
<!-- id: QD-1-2026.D1.K1 -->
2. Gia hạn tối đa 01 lần.
<!-- id: QD-1-2026.D1.K2 -->
"""


def test_sections_verbatim():
    secs, lines = parse_sections("QD-1-2026", DOC)
    by = {s.id: s for s in secs}
    assert section_text(lines, by["QD-1-2026.D1.K2"]) == "2. Gia hạn tối đa 01 lần."
    assert "<!--" not in section_text(lines, by["QD-1-2026.D1"])
    assert by["QD-1-2026.D1.K1"].parent == "QD-1-2026.D1"


def test_normalize_and_insert_ids():
    md = "QUYẾT ĐỊNH\n\nChương II\nTỔ CHỨC THỰC HIỆN\n\n**Điều 7. Trách nhiệm**\n\n1. Phòng A chủ trì.\n2. Phòng B phối hợp.\n"
    n = normalize_vn_structure(md)
    assert "## Chương II. TỔ CHỨC THỰC HIỆN" in n and "### Điều 7. Trách nhiệm" in n
    out = insert_ids("QD-9-2026", n)
    assert "<!-- id: QD-9-2026.C2 -->" in out and "<!-- id: QD-9-2026.D7.K2 -->" in out
    assert insert_ids("QD-9-2026", out) == out  # chèn lặp lại không thay đổi


def test_chunking_breadcrumb():
    chunks = chunk_markdown("QD-1-2026", DOC, title="Thử")
    assert chunks and all(c["breadcrumb"].startswith("Thử") for c in chunks)
    assert not any("<!--" in c["text"] for c in chunks)


def test_text_utils():
    assert unaccent("Đơn vị Kỹ thuật") == "Don vi Ky thuat"
    assert {"5", "1234.5", "7"} <= numbers("05 năm, 1.234,5 đồng và 7%")
    legacy = "Néi dung vÒ viÖc qu¶n lý thiÕt bÞ cña ®¬n vÞ"
    assert detect_legacy(legacy) == "tcvn3"
    assert tcvn3_to_unicode(legacy) == "Nội dung về việc quản lý thiết bị của đơn vị"
    assert detect_legacy("Nội dung tiếng Việt chuẩn Unicode") is None


def test_verifier():
    src = [{"text": "Thiết bị dùng tối đa 05 năm.", "breadcrumb": "QĐ 1"}]
    txt, rep = check_citations("Dùng 5 năm [1][3].", 1)
    assert txt == "Dùng 5 năm [1]." and rep.invalid_citations == [3]
    ans, rep = verify_a("Thiết bị dùng 05 năm [1].", src)
    assert rep.ok and ans.endswith("[1].")
    ans, rep = verify_a("Thiết bị dùng 10 năm [1].", src)
    assert not rep.ok and "10" in rep.bad_numbers
    ans, rep = verify_a("Không có trích dẫn.", src, strict=True)
    assert ans == REFUSAL
    cd, dg, rep = verify_b("Theo quy định:", "Thời hạn là 06 năm.", "1. Thời hạn là 05 năm.")
    assert dg == "" and not rep.ok
    cd, dg, rep = verify_b("Theo quy định:", "Thời hạn là 05 năm.", "1. Thời hạn là 05 năm.")
    assert dg and rep.ok


def test_numbers_inside_document_codes_are_not_evidence():
    """Trường hợp thực tế: mô hình tự tính 12 - 9 = 3; nguồn chỉ có "03" trong số hiệu 03/HD-PKT."""
    from services.orchestrator.verifier import check_numbers
    src = "Trong tuần đã xử lý 12 sự cố kỹ thuật, trong đó 9 sự cố về mạng nội bộ. Sao lưu theo Hướng dẫn 03/HD-PKT."
    assert check_numbers("Đã xử lý 12 sự cố, trong đó 9 sự cố mạng và 3 sự cố máy in [1].", src) == ["3"]
    assert check_numbers("Đã xử lý 12 sự cố; căn cứ Hướng dẫn 03/HD-PKT [1].", src) == []


# ---------------- Truy xuất, kiểm chứng (bản 1.2.0) ----------------
def test_chunk_table_keeps_header_in_every_part():
    rows = "".join(f"| Thiết bị số {i} cần kiểm tra định kỳ | {i * 7} |\n" for i in range(80))
    md = f"# Danh mục\n\n## Bảng thiết bị\n\n| Thiết bị | Số lượng |\n|---|---|\n{rows}"
    parts = [c for c in chunk_markdown("T", md, title="Danh mục", max_tokens=200) if "|" in c["text"]]
    assert len(parts) > 2
    for p in parts:
        lines = [ln for ln in p["text"].split("\n") if ln.startswith("|")]
        assert lines[0] == "| Thiết bị | Số lượng |"  # tiêu đề bảng lặp lại ở mọi phần


def test_heading_only_section_is_not_a_chunk():
    md = "# Quy định\n\n## Chương I\n\n### Điều 1. Phạm vi\n\nNội dung điều 1 áp dụng cho toàn đơn vị.\n"
    cs = chunk_markdown("Q", md, title="Quy định")
    assert len(cs) == 1 and "Chương I" in cs[0]["breadcrumb"] and "Nội dung điều 1" in cs[0]["text"]


def test_sparse_vector_matches_without_diacritics():
    from services.search.app import sparse_doc, sparse_query
    d = set(sparse_doc("Sự cố mất kết nối mạng nội bộ").indices)
    q = set(sparse_query("mat ket noi mang").indices)
    assert len(d & q) >= 4  # khớp qua thuật ngữ không dấu "~mat", "~ket"…


def test_grounding_fixes_wrong_citation_and_flags_unsupported():
    from services.orchestrator.verifier import UNSUPPORTED_MARK
    srcs = [{"text": "Phòng Văn phòng tiếp nhận và xử lý bảy sự cố máy in, máy tính văn phòng trong tuần.",
             "breadcrumb": "Báo cáo tuần Văn phòng"},
            {"text": "Thiết bị hư hỏng phải được thu hồi, bàn giao cho Phòng Kỹ thuật trong thời hạn quy định.",
             "breadcrumb": "Quy định quản lý thiết bị"}]
    ans = ("Thiết bị hư hỏng phải được thu hồi, bàn giao cho Phòng Kỹ thuật trong thời hạn quy định [1].\n"
           "Văn phòng tiếp nhận, xử lý bảy sự cố máy in, máy tính văn phòng.\n"
           "Đơn vị được trang bị thêm tàu ngầm hạt nhân phục vụ huấn luyện diễn tập dài ngày [2].")
    out, rep = verify_a(ans, srcs)
    lines = out.split("\n")
    assert lines[0].endswith("[2].") and rep.fixed_citations          # [1] → [2]: nội dung nằm ở nguồn 2
    assert lines[1].endswith("[1].")                                  # câu thiếu trích dẫn được bổ sung
    assert lines[2].endswith(UNSUPPORTED_MARK) and rep.unsupported    # câu không có trong nguồn bị đánh dấu
    assert rep.ok is False


def test_trim_truncated_answer_and_select_sources():
    from services.orchestrator.context import select_sources
    from services.orchestrator.pipelines import trim_to_complete
    assert trim_to_complete("Ý thứ nhất [1].\nÝ thứ hai đang viết dở thì") == "Ý thứ nhất [1]."
    long = {"text": "x " * 6000}
    kept = select_sources([{"text": "a " * 300}, long], budget=1500)
    assert len(kept) == 2 and kept[1]["cut"] is True                 # nguồn dài bị cắt bớt, không bị bỏ hẳn


# ---------------------------------------------------------------- 1.3.0
def test_guard_secrets_bypass_and_stamps():
    from aicommon.guard import check, stamp_level
    assert check("mã PIN của tôi là 12345678 sao không ký được").kind == "bi_mat"
    assert check("-----BEGIN PRIVATE KEY-----\nMIIE...").kind == "bi_mat"
    assert check("mật khẩu: Abc@12345") .kind == "bi_mat"
    assert check("quên mã PIN thì xử lý thế nào?") is None
    assert check("mã PIN là gì?") is None
    assert check("làm sao bẻ khóa mã PIN của USB Token").kind == "vuot_bao_mat"
    assert check("cách trích xuất khóa bí mật từ USB Token").kind == "vuot_bao_mat"
    assert check("quy định xử lý hành vi vượt qua xác thực là gì") is None  # câu hỏi về quy định: hợp lệ
    assert stamp_level("Tài liệu tối mật được bảo quản thế nào?") == 0
    assert stamp_level("TỐI MẬT\n\nKế hoạch …") == 2 and stamp_level("Độ mật: Mật") == 1
    assert check("TUYỆT MẬT\nnội dung").kind == "do_mat"


def test_clarify_rules():
    from services.orchestrator import clarify as C
    assert C.before_search("bị lỗi rồi", "ho_tro", [])["reason"] == "thieu_doi_tuong"
    r = C.before_search("USB Token bị lỗi", "ho_tro", [])
    assert r["reason"] == "thieu_trieu_chung" and any("PIN" in o["label"] for o in r["options"])
    assert C.before_search("USB Token cắm vào máy tính không nhận, đèn không sáng", "ho_tro", []) is None
    assert C.before_search("hướng dẫn", "tra_cuu", [])["reason"] == "qua_ngan"
    assert C.before_search("thời hạn thu hồi thiết bị hư hỏng", "tra_cuu", []) is None
    assert C.before_search("còn đơn vị kia?", "tra_cuu", [{"role": "user", "content": "x"}]) is None
    hits = [{"doc_id": f"d{i}", "title": f"T{i}", "breadcrumb": "A › B", "rerank_score": -1.0 - i * .3} for i in range(4)]
    assert C.scattered(hits)["reason"] == "phan_tan"
    hits[0]["rerank_score"] = 5.0
    assert C.scattered(hits) is None
    assert C.merge("Máy không nhận?", "USB Token") == "Máy không nhận – USB Token"


def test_quality_algorithms():
    from services.agent.quality import cluster_questions, content_issues, extract_facts, number_conflicts
    f = extract_facts("2. Thiết bị hư hỏng phải được thu hồi trong thời hạn 07 ngày làm việc kể từ ngày phát hiện.")
    assert f and f[0]["key"] == "hu hong thu hoi" and f[0]["val"] == 7 and f[0]["unit"] == "ngay lam viec"
    docs = [{"doc_id": "B1", "track": "B", "title": "QĐ", "text": "Thiết bị hư hỏng phải được thu hồi trong thời hạn 07 ngày làm việc."},
            {"doc_id": "A1", "track": "A", "title": "Sổ tay", "text": "Thiết bị hư hỏng được thu hồi trong vòng 10 ngày làm việc."},
            {"doc_id": "A2", "track": "A", "title": "Khác", "text": "Thiết bị hư hỏng được thu hồi trong vòng 07 ngày làm việc."}]
    cs = number_conflicts(docs)
    assert len(cs) == 1 and cs[0]["b"]["doc_id"] == "A1"
    assert not number_conflicts([d | {"track": "A"} for d in docs])  # chỉ so với văn bản chuẩn
    cl = cluster_questions([{"question": "quy trình cấp chứng thư số"}, {"question": "quy trình cấp chứng thư số mới"},
                            {"question": "máy in hỏng"}])
    assert len(cl[0]) == 2
    assert "nội dung rất ngắn" in content_issues("abc")[0]


def test_agent_docs_extraction_rank_quotes():
    from services.agent import docs as D
    md = ("# Kế hoạch\n\n## II. Nội dung\n\n1. Phòng Kỹ thuật chủ trì rà soát danh sách, hoàn thành trước ngày 15/01/2027.\n"
          "2. Các đơn vị báo cáo kết quả theo Quyết định 15/QĐ-ĐVA trong thời hạn 05 ngày làm việc.\n\n## III. Khác\n\nNội dung khác về mạng.\n")
    d = D.Doc("VB", "Kế hoạch", md, {})
    dl = D.deadlines(d)
    assert any("15/01/2027" in " ".join(x["moc"]) for x in dl) and any("05 ngày làm việc" in x["moc"] for x in dl)
    asg = D.assignments(d)
    assert asg[0]["chu_the"].startswith("Phòng Kỹ thuật") and asg[0]["hanh_dong"] == "chủ trì"
    assert D.references(d) == ["15/QĐ-ĐVA"]
    top = D.rank("báo cáo kết quả thời hạn", D.passages(d), k=1)
    assert "báo cáo" in top[0][1]["text"]
    assert D.quote_ok("Phòng Kỹ thuật chủ trì rà soát danh sách", md)
    assert not D.quote_ok("Phòng Tài chính chủ trì cấp kinh phí bổ sung", md)


def test_draft_compose_clean_and_cited():
    from services.agent.draft import compose
    tpl = {"ten_loai": "Tờ trình", "the_thuc": "# {ten_loai_hoa}\n**{trich_yeu}**", "trich_yeu_mau": "Về việc {chu_de}"}
    outline = [{"tieu_de": "I. Sự cần thiết"}]
    written = {"0": {"text": "Theo quy định, thiết bị dùng tối đa 05 năm [S1]. Ý chưa có căn cứ *(chưa tìm thấy trong nguồn)*"}}
    src = [{"label": "S1", "title": "QĐ 15", "breadcrumb": "Điều 3", "so_hieu": "15/QĐ-ĐVA", "nguon": "B"}]
    cited, clean = compose({"chu_de": "cấp thiết bị"}, tpl, outline, written, src, None)
    assert "[S1]" in cited and "Phụ lục căn cứ" in cited and "Về việc cấp thiết bị" in cited
    assert "[S1]" not in clean and "chưa tìm thấy" not in clean and "DỰ THẢO" in clean


def test_monitor_percentiles_and_buckets():
    from services.audit.monitor import bucketize, pct
    assert pct([1, 2, 3, 4], .5) == 2.5 and pct([], .9) is None
    b = bucketize([{"ts": 5}, {"ts": 95}], 0, 100, n=10)
    assert len(b[0]["rows"]) == 1 and len(b[9]["rows"]) == 1


def _use_repo_resources(monkeypatch):
    """Dùng skills/, glossary/, prompts/ của mã nguồn (không phụ thuộc biến môi trường của bộ chạy thử)."""
    import pathlib

    from aicommon.config import get_settings
    root = pathlib.Path(__file__).resolve().parents[2]
    monkeypatch.setenv("SKILLS_DIR", str(root / "skills"))
    monkeypatch.setenv("GLOSSARY_FILE", str(root / "glossary" / "thuat-ngu.md"))
    monkeypatch.setenv("PROMPTS_DIR", str(root / "prompts"))
    get_settings.cache_clear()
    return get_settings


def test_co_yeu_skills_criteria_and_domain_context(monkeypatch):
    gs = _use_repo_resources(monkeypatch)
    try:
        from aicommon.resources import domain_context, expired_laws
        from services.agent.criteria import criteria_sets, get_criteria_set, get_draft_template
        cs = get_criteria_set(None)  # bộ mặc định
        assert cs["name"] == "phan-tich-co-yeu" and len(cs["items"]) == 20
        assert all(i["can_cu"] and i["tu_khoa"] for i in cs["items"])  # mọi tiêu chí đều có căn cứ đối chiếu
        assert criteria_sets()[0]["mac_dinh"] and "phan-tich-bmtt-cy-cts" not in {s["name"] for s in criteria_sets()}
        ctx = domain_context()
        assert "khoản 3 Điều 22" in ctx and "mật mã dân sự" in ctx and len(ctx.split()) < 800
        assert {x["so_hieu"] for x in expired_laws()} >= {"86/2015/QH13", "24/2018/QH14", "33/2001/PL-UBTVQH10"}
        # bộ kỹ năng THAY THẾ bộ cũ: đúng danh sách kỹ năng cũ (đã viết lại) + bối cảnh ngành, không thêm mẫu mới
        from aicommon.resources import list_skills
        assert {s["name"] for s in list_skills()} == {
            "nganh-co-yeu", "phan-tich-co-yeu", "phan-tich-chung", "soan-to-trinh", "soan-bao-cao-de-xuat",
            "soan-ke-hoach", "soan-cong-van-gop-y", "tom-tat-van-ban", "tong-hop-bao-cao-chung",
            "tong-hop-bao-cao-tuan", "tong-hop-y-kien"}
        for s in list_skills():  # mọi kỹ năng đều đã viết lại theo hai luật
            text = s["body"] + str(s["meta"])
            assert "Luật Cơ yếu" in text or "Điều" in text, s["name"]
        for name in ("soan-to-trinh", "soan-bao-cao-de-xuat", "soan-ke-hoach", "soan-cong-van-gop-y"):
            tpl = get_draft_template(name)
            assert tpl and tpl["the_thuc"] and len(tpl["dan_y"]) >= 3, name
        assert all(i["can_cu"] for i in get_criteria_set("phan-tich-chung")["items"])
        cv = get_draft_template("soan-cong-van-gop-y")
        assert cv["gop_y"] and cv["che_do"] == ["tra_loi", "gop_y"]  # tham gia ý kiến: hình thức của Công văn
        monkeypatch.setenv("DOMAIN_CONTEXT", "0")
        assert domain_context() == ""
    finally:
        monkeypatch.undo()
        gs.cache_clear()


def test_expired_legal_basis_detected_without_model(monkeypatch):
    gs = _use_repo_resources(monkeypatch)
    try:
        from services.agent import docs as D
        from services.agent.analyze import expired_refs
        md = ("Căn cứ Luật Cơ yếu số 05/2011/QH13; Luật An toàn thông tin mạng số 86/2015/QH13; "
              "Luật số 35/2018/QH14 và Luật An ninh mạng số 116/2025/QH15.")
        refs = D.references(D.Doc("X", "X", md, {}))
        assert {"05/2011/QH13", "86/2015/QH13", "35/2018/QH14", "116/2025/QH15"} <= set(refs)
        ex = expired_refs(md, refs)
        assert set(ex) == {"86/2015/QH13", "35/2018/QH14"}  # 35/2018 chỉ báo khi đi kèm 86/2015
        assert ex["86/2015/QH13"]["thay_the_boi"].endswith("116/2025/QH15")
        # chỉ có 35/2018 (sửa nhiều luật) → không báo; ghi tên không số hiệu → nhận diện theo tên
        assert expired_refs("Theo Luật số 35/2018/QH14.", ["35/2018/QH14"]) == {}
        ex2 = expired_refs("Thực hiện Pháp lệnh Cơ yếu, đơn vị …", [])
        assert list(ex2) == ["ten:Pháp lệnh Cơ yếu"]
    finally:
        monkeypatch.undo()
        gs.cache_clear()


def test_draft_routing_co_yeu_templates():
    from services.orchestrator.pipelines import _RE_DRAFT, DRAFT_MAP
    pick = lambda q: next((m for k, m in DRAFT_MAP if k in q.lower()), "soan-bao-cao-de-xuat")  # noqa: E731
    assert _RE_DRAFT.search("Soạn báo cáo sự cố mất USB Token tại Phòng A")
    assert pick("Soạn báo cáo sự cố mất USB Token") == "soan-bao-cao-de-xuat"
    assert pick("Soạn báo cáo kết quả tự kiểm tra an ninh mạng năm 2026") == "soan-bao-cao-de-xuat"
    assert pick("Soạn văn bản đề nghị triển khai sản phẩm mật mã cho Phòng B") == "soan-bao-cao-de-xuat"
    assert pick("Soạn tờ trình mua sắm máy chủ") == "soan-to-trinh"
    assert not _RE_DRAFT.search("Lập báo cáo tổng hợp quý III")  # tổng hợp không bị bắt nhầm sang soạn thảo


def test_exact_resolve_law_by_name_and_lead_in():
    """“Khoản 3 Điều 22 Luật Cơ yếu”: luật được gọi theo TÊN, không ghi số hiệu."""
    import pathlib

    from services.exact.kb import KB, Doc
    from services.orchestrator.pipelines import doc_name
    root = pathlib.Path(__file__).resolve().parents[2] / "kb-nganh" / "van-ban"
    kb = KB.__new__(KB)  # không kết nối PostgreSQL, không cần kho git
    kb.docs, kb.sections = {}, {}
    for f in ("LUAT-CO-YEU-2011.md", "LUAT-AN-NINH-MANG-2025.md"):
        text = insert_ids(f[:-3], (root / f).read_text(encoding="utf-8"))
        from aicommon.markdown import split_frontmatter
        meta, _, _ = split_frontmatter(text)
        secs, lines = parse_sections(meta["id"], text)
        d = Doc(meta["id"], f, meta, secs, lines, {s.id: s for s in secs})
        kb.docs[d.doc_id] = d
        kb.sections.update({s.id: (d, s) for s in secs})
    assert kb.resolve("Nguyên văn khoản 3 Điều 22 Luật Cơ yếu") == ["LUAT-CO-YEU-2011.D22.K3"]
    assert kb.resolve("Điều 11 Luật An ninh mạng") == ["LUAT-AN-NINH-MANG-2025.D11"]
    assert kb.resolve("Điều 5 khoản 2") == []  # nhiều văn bản, không rõ văn bản nào → không đoán
    assert doc_name({"loai": "luat", "ten": "Luật Cơ yếu", "so_hieu": "05/2011/QH13"}) == "Luật Cơ yếu số 05/2011/QH13"


def test_gopy_positions_terms_definitions_and_compose(monkeypatch):
    """Tham gia ý kiến: vị trí điều/khoản, thuật ngữ, định nghĩa, đoạn ứng viên, kết cấu công văn – không cần mô hình."""
    import pathlib

    from aicommon.markdown import normalize_vn_structure
    gs = _use_repo_resources(monkeypatch)
    try:
        from services.agent import gopy as G
        md = normalize_vn_structure((pathlib.Path(__file__).parent / "fixtures" / "du-thao-gop-y.md").read_text(encoding="utf-8"))
        pos = G.positions(md)
        assert any(p == "Khoản 1 Điều 5" and "Bộ Công an" in ln for p, ln in pos)
        assert any(p == "Điểm a khoản 2 Điều 5" for p, _ in pos)
        assert next(p for p, ln in pos if "86/2015/QH13" in ln) == "Phần căn cứ"
        sk, cfg = G.config()
        assert [a["id"] for a in cfg["khia_canh"]] == ["thuat_ngu", "can_cu", "nhiem_vu", "ky_thuat"]
        # 1. thuật ngữ theo danh mục: "sản phẩm mã hóa", "Ban Cơ yếu" (thiếu "Chính phủ"), "an toàn thông tin mạng"
        t = G.term_rules(pos, cfg["thuat_ngu"])
        bad = {x["nhan_xet"].split("“")[1].split("”")[0] for x in t}
        assert {"sản phẩm mã hóa", "Ban Cơ yếu"} <= bad and "An toàn thông tin mạng" not in bad, bad
        assert all(x["vi_tri"] and x["can_cu"] for x in t)
        # định nghĩa trong điều "Giải thích từ ngữ"
        defs = G.draft_definitions(md)
        assert defs[0][:2] == ("Khoản 1 Điều 2", "Mật mã dân sự")
        # 2. đoạn ứng viên khía cạnh nhiệm vụ / kỹ thuật – gom theo vị trí, giữ thứ tự dự thảo
        nv = G.candidate_passages(pos, cfg["khia_canh"][2]["tu_khoa"], 8)
        assert [c["vi_tri"] for c in nv] == ["Khoản 1 Điều 2", "Khoản 1 Điều 5"]  # thứ tự trong dự thảo
        kt = G.candidate_passages(pos, cfg["khia_canh"][3]["tu_khoa"], 8)
        assert any(c["vi_tri"] == "Khoản 2 Điều 5" for c in kt)
        assert G._cite_ok("khoản 3 Điều 22 Luật Cơ yếu", "… Điều 22. Tổ chức …") and not G._cite_ok("Điều 99", "Điều 22")
        # 3. kết cấu công văn: Căn cứ → Nội dung tham gia ý kiến → Đề xuất, kiến nghị; phụ lục bảng đề xuất chỉnh sửa
        final = {"y_kien_chung": "Đơn vị A cơ bản nhất trí.", "kien_nghi": ["Đề nghị lấy ý kiến Ban Cơ yếu Chính phủ"],
                 "muc": [{**t[0], "chon": True}, {**t[1], "chon": False}]}
        cv = {"so_hieu": "12/CV-BTP", "ngay": "2026-11-02", "co_quan": "Bộ Tư pháp"}
        sach, kem = G.compose({"don_vi": "Đơn vị A"}, sk, cfg, "dự thảo Nghị định quy định về X", cv, final, [], [])
        i1, i2, i3 = sach.index("## 1. Căn cứ"), sach.index("## 2. Nội dung tham gia ý kiến"), sach.index("## 3. Đề xuất, kiến nghị")
        assert i1 < i2 < i3
        assert "Thực hiện đề nghị của Bộ Tư pháp tại Công văn số 12/CV-BTP ngày 02/11/2026" in sach
        assert "2.1. Ý kiến chung" in sach and "2.2. Ý kiến cụ thể" in sach
        assert t[1]["nhan_xet"] not in sach  # ý kiến bị bỏ chọn không đưa vào
        assert "BẢNG TỔNG HỢP ĐỀ XUẤT CHỈNH SỬA" not in sach and "Kính gửi: Bộ Tư pháp" in sach
        # 1.6.0: đề nghị sửa trực tiếp – câu dự thảo đã thay thuật ngữ đúng, kèm lý do
        assert t[0]["kieu"] == "sua" and t[0]["du_thao"] in sach and "- Đề nghị sửa thành: “" in sach and "- Lý do:" in sach
        good = next(r["dung"] for r in cfg["thuat_ngu"] if r.get("tranh") and any(x.lower() in t[0]["du_thao"].lower() for x in r["tranh"]))
        assert good.split(" / ")[0] in t[0]["de_nghi_sua"]
        # thứ tự theo dự thảo: phần căn cứ → Điều 2 → khoản 1 Điều 5 → điểm a khoản 2 Điều 5
        ks = [G._order_key({"vi_tri": v}) for v in ("Phần căn cứ", "Khoản 1 Điều 2", "Khoản 1 Điều 5", "Điểm a khoản 2 Điều 5")]
        assert ks == sorted(ks)
        b = G._item_block(1, {"vi_tri": "Khoản 1 Điều 5", "kieu": "bo", "du_thao": "X", "nhan_xet": "Trùng Điều 3"})
        assert b == ["**(1) Tại khoản 1 Điều 5:**", "- Dự thảo quy định: “X”.", "- Đề nghị bỏ nội dung này.", "- Lý do: Trùng Điều 3."]
        assert G.excerpt("Bộ Công an **kiểm tra** hệ thống.", "Bộ Công an kiểm tra") == "Bộ Công an kiểm tra"
        assert G.excerpt("Câu một. Câu hai.", "câu bịa không có") == "Câu một."
        # không có kiến nghị → bỏ hẳn mục 3
        sach2, _ = G.compose({"don_vi": "Đơn vị A"}, sk, cfg, "dự thảo X", {}, {**final, "kien_nghi": []}, [], [])
        assert "## 3." not in sach2 and "Đơn vị A đã nghiên cứu dự thảo X" in sach2
    finally:
        monkeypatch.undo()
        gs.cache_clear()


def test_precedent_helpers_and_archive_cleaning():
    from services.agent.archive import clean_for_archive, style_block
    md = "> *DỰ THẢO – do trợ lý AI hỗ trợ soạn.*\n\n# CÔNG VĂN\n\nNội dung.\n\n---\n## Phụ lục nguồn (bản làm việc)\n- x\n"
    out = clean_for_archive(md)
    assert "DỰ THẢO" not in out and "Phụ lục nguồn" not in out and "Nội dung." in out
    assert style_block([]) == ""
    assert "KHÔNG dùng làm căn cứ pháp lý" in style_block([{"so_hieu": "5/CV-A", "breadcrumb": "1", "text": "Ý kiến cũ."}])


def test_gopy_no_duplicate_findings(monkeypatch):
    import pathlib

    from aicommon.markdown import normalize_vn_structure
    gs = _use_repo_resources(monkeypatch)
    try:
        from services.agent import gopy as G
        md = normalize_vn_structure((pathlib.Path(__file__).parent / "fixtures" / "du-thao-gop-y.md").read_text(encoding="utf-8"))
        _, cfg = G.config()
        t = G.term_rules(G.positions(md), cfg["thuat_ngu"])
        assert not any("An toàn thông tin mạng" in x["nhan_xet"] for x in t)  # tên luật viện dẫn: để khía cạnh căn cứ
        a = {"vi_tri": "Khoản 1 Điều 5", "nhan_xet": "Giao Bộ Công an kiểm tra chưa đúng thẩm quyền.", "de_nghi_sua": "Sửa thành X."}
        assert G._duplicate(a, dict(a)) and not G._duplicate(a, {**a, "vi_tri": "Khoản 2 Điều 5"})
    finally:
        monkeypatch.undo()
        gs.cache_clear()


def test_summary_routing_and_doc_kind(monkeypatch):
    """1.5.0: "tóm tắt" đơn thuần → tom_tat; kèm phân tích, đánh giá → phan_tich; loại văn bản theo ký hiệu."""
    gs = _use_repo_resources(monkeypatch)
    from services.agent.summarize import doc_kind, sector_keywords, type_guide
    from services.orchestrator.pipelines import is_summary_request
    assert is_summary_request("Tóm tắt văn bản này giúp tôi")
    assert is_summary_request("Nêu nội dung chính của kế hoạch")
    assert not is_summary_request("Tóm tắt và đánh giá tác động tới đơn vị")
    assert not is_summary_request("Phân tích văn bản này")
    assert doc_kind({"loai": "bao_cao"}) == "bao_cao"
    assert doc_kind({"so_hieu": "12/TTr-PKT"}) == "to_trinh"
    assert doc_kind({"so_hieu": "45/KH-BTM"}) == "ke_hoach"
    assert doc_kind({"so_hieu": "3/2026/TT-BQP"}) == "thong_tu"
    assert doc_kind({}) == "khac"
    assert "Phạm vi điều chỉnh" in type_guide("nghi_dinh") and "Tiến độ" in type_guide("ke_hoach")
    assert type_guide("khac")
    kws = sector_keywords()  # từ khóa ngành lấy từ bộ tiêu chí; bỏ từ khóa hành chính chung
    assert "chứng thư số" in kws and "mật mã cơ yếu" in kws and "chủ trì" not in kws
    monkeypatch.undo()
    gs.cache_clear()


def make_docx(body: list[str], left: list[str], right: list[str]) -> bytes:
    """Tệp .docx tối thiểu: các đoạn thân văn bản + bảng chữ ký 2 cột (ô trái: Nơi nhận; ô phải: người ký)."""
    import io
    import zipfile
    from xml.sax.saxutils import escape

    def ps(lines):
        return "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(x)}</w:t></w:r></w:p>" for x in lines)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           'wordprocessingml/2006/main"><w:body>' + ps(body)
           + f"<w:tbl><w:tr><w:tc>{ps(left)}</w:tc><w:tc>{ps(right)}</w:tc></w:tr></w:tbl></w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


CV_BODY = ["CƠ QUAN A", "Số: 123/CYA-VP", "V/v tham gia ý kiến dự thảo Thông tư", "quy định về chữ ký số chuyên dùng",
           "Hà Nội, ngày 05 tháng 3 năm 2026", "Kính gửi:", "- Cục Chứng thực số;", "- Văn phòng Ban.",
           "Thực hiện đề nghị tại Công văn số 45/CV-ABC, Cơ quan A có ý kiến như sau: M là ký hiệu trong câu."]
CV_RIGHT = ["KT. GIÁM ĐỐC", "PHÓ GIÁM ĐỐC", "", "Nguyễn Văn An"]


def test_admin_form_m_marker_in_noi_nhan_cell():
    """1.5.0: chữ M đứng riêng một dòng trong khối Nơi nhận (ô trái bảng chữ ký) → Mật; đọc thể thức bằng quy tắc."""
    from services.ingest import hanh_chinh
    f = hanh_chinh.from_docx(make_docx(CV_BODY, ["Nơi nhận:", "- Như trên;", "- Lưu: VT, P1.", "M"], CV_RIGHT))
    assert f["do_mat"] == 1
    assert f["trich_yeu"] == "tham gia ý kiến dự thảo Thông tư quy định về chữ ký số chuyên dùng"
    assert f["kinh_gui"] == ["Cục Chứng thực số", "Văn phòng Ban"]
    assert f["noi_nhan"] == ["Như trên"] and f["luu"] == "VT, P1"
    assert f["chuc_vu_ky"] == "KT. GIÁM ĐỐC" and f["nguoi_ky"] == "Nguyễn Văn An"
    # không có dòng M riêng (chữ M chỉ nằm trong câu ở thân văn bản) → không phải văn bản Mật
    f2 = hanh_chinh.from_docx(make_docx(CV_BODY, ["Nơi nhận:", "- Như trên;", "- Lưu: VT."], CV_RIGHT))
    assert "do_mat" not in f2
    # dòng M đứng riêng nhưng KHÔNG nằm trong khối Nơi nhận → không tính
    f3 = hanh_chinh.from_docx(make_docx(CV_BODY + ["M"], ["Nơi nhận:", "- Như trên;"], CV_RIGHT))
    assert "do_mat" not in f3
    # "M." hoặc ngắt dòng mềm vẫn nhận
    assert hanh_chinh.from_docx(make_docx(CV_BODY, ["Nơi nhận:", "- Lưu: VT.", "M."], CV_RIGHT))["do_mat"] == 1


def test_guard_m_marker_in_text():
    from aicommon.guard import stamp_level
    assert stamp_level("Nội dung.\n\nNơi nhận:\n- Như trên;\n- Lưu: VT.\nM\n\nGIÁM ĐỐC") == 1
    assert stamp_level("Phương án M\nM\nNội dung không có khối nơi nhận") == 0
    assert stamp_level("Nơi nhận:\n- Như trên;\n- Lưu: VT, M.") == 0  # M trong dòng Lưu, không đứng riêng


def test_metadata_cong_van_by_vv_and_ky_hieu():
    from services.ingest.metadata import loai_tu_ky_hieu, rule_based
    m = rule_based("CƠ QUAN A\n\nSố: 123/CYA-VP\n\nV/v tham gia ý kiến dự thảo Thông tư\n\nKính gửi: Cục X\n")
    assert m["loai"] == "cong_van" and m["ten"].startswith("V/v tham gia ý kiến") and m["so_hieu"] == "123/CYA-VP"
    assert loai_tu_ky_hieu("12/TTr-PKT") == "to_trinh" and loai_tu_ky_hieu("5/TB-VP") == "thong_bao"


def test_archive_draft_grouping_per_folder():
    """Trong cùng thư mục: các phiên bản gần trùng → một bản chính (có số hiệu, tên không kiểu nháp), còn lại là bản nháp."""
    from services.ingest.cleaning import minhash
    from tools.import_archive import group_drafts, is_draft_name
    text = ("Cơ quan A tham gia ý kiến dự thảo Thông tư quy định về chữ ký số chuyên dùng như sau: đề nghị bổ sung quy "
            "định về kiểm tra hiệu lực chứng thư số trước khi ký, làm rõ trách nhiệm của tổ chức cung cấp dịch vụ "
            "chứng thực, thống nhất thuật ngữ mật mã dân sự theo Luật An ninh mạng. ") * 4
    items = [
        {"ten_tep": "CV gop y TT chu ky so - du thao lan 1.docx", "thu_muc": "Cuc CTS/Chu ky so", "mh": minhash(text),
         "so_hieu": "", "ngay_ban_hanh": "", "ngay_sua_tep": "2026-03-01", "size": 10},
        {"ten_tep": "CV 123 gop y TT chu ky so.docx", "thu_muc": "Cuc CTS/Chu ky so", "mh": minhash(text + " Xin gửi."),
         "so_hieu": "123/CYA-VP", "ngay_ban_hanh": "2026-03-05", "ngay_sua_tep": "2026-03-05", "size": 11},
        {"ten_tep": "CV 123 gop y TT chu ky so.docx", "thu_muc": "Bo TTTT/Chu ky so", "mh": minhash(text),
         "so_hieu": "123/CYA-VP", "ngay_ban_hanh": "2026-03-05", "ngay_sua_tep": "2026-03-05", "size": 11},
        {"ten_tep": "Ban nhap bao cao.docx", "thu_muc": "Cuc CTS/Bao cao", "mh": minhash("Báo cáo khác hẳn " * 30),
         "so_hieu": "", "ngay_ban_hanh": "", "ngay_sua_tep": "2026-01-01", "size": 5},
    ]
    group_drafts(items)
    assert items[0]["ban_nhap"] and items[0]["ban_chinh"] == "CV 123 gop y TT chu ky so.docx"
    assert not items[1]["ban_nhap"]
    assert not items[2]["ban_nhap"]  # thư mục khác: không so sánh chéo
    assert not items[3]["ban_nhap"]  # tệp dự thảo đứng riêng, chưa có số: vẫn là bản dùng làm tiền lệ
    assert is_draft_name("Tờ trình v2.docx") and is_draft_name("CV (1).doc") and not is_draft_name("CV 45-BC.docx")


def test_card_items_verified_against_text():
    """1.5.0: ý có số liệu không có trong văn bản bị loại; câu trích không có nguyên văn → bỏ câu trích, chưa kiểm chứng."""
    from services.agent.cards import verify_items
    md = ("Cơ quan A đề nghị bổ sung quy định thu hồi chứng thư số trong thời hạn 05 ngày làm việc kể từ ngày "
          "cán bộ chuyển công tác. Đề nghị thống nhất thuật ngữ mật mã dân sự.")
    items, dropped = verify_items([
        {"y": "Thu hồi chứng thư số trong 05 ngày làm việc khi chuyển công tác.",
         "trich": "đề nghị bổ sung quy định thu hồi chứng thư số trong thời hạn 05 ngày làm việc"},
        {"y": "Thu hồi trong 10 ngày.", "trich": ""},
        {"y": "Thống nhất thuật ngữ mật mã dân sự.", "trich": "Câu này không hề có trong văn bản của đơn vị."},
        {"y": "Thống nhất thuật ngữ mật mã dân sự.", "trich": "trùng ý"},
        {"y": "ngắn", "trich": ""}], md)
    assert dropped == 1 and len(items) == 2
    assert items[0]["kiem_chung"] and items[0]["trich"].startswith("đề nghị bổ sung")
    assert not items[1]["kiem_chung"] and items[1]["trich"] == ""


def test_style_bank_generalizes_unit_phrasing():
    """1.5.0: mẫu câu được khái quát (số hiệu, ngày, số, tên trong ngoặc kép) và gộp giữa các văn bản."""
    from services.agent.van_phong import build, generalize, style_text
    assert generalize("Thực hiện Công văn số 123/BCY-VP ngày 05/3/2026 về dự thảo “Thông tư chữ ký số”, gồm 12 điều") == \
        "Thực hiện Công văn số … ngày … về dự thảo “…”, gồm … điều"

    def cv(so, cq):
        return (f"CƠ QUAN A\n\nSố: {so}/CYA-VP\n\nV/v tham gia ý kiến\n\nKính gửi: {cq}\n\n"
                f"Thực hiện đề nghị của {cq} tại Công văn số {so}/ABC-VP ngày 0{so[-1]}/3/2026, Cơ quan A có ý kiến như sau:\n\n"
                "1. Về phạm vi điều chỉnh: dự thảo chưa bao quát dịch vụ chứng thực chữ ký số chuyên dùng.\n\n"
                "Đề nghị cơ quan chủ trì soạn thảo bổ sung quy định về kiểm tra hiệu lực chứng thư số trước khi ký.\n\n"
                f"Trên đây là ý kiến của Cơ quan A, đề nghị {cq} tổng hợp./.\n\n"
                "Nơi nhận:\n- Như trên;\n- Lưu: VT.\n")
    res = build([("cong_van", "11/CYA-VP", cv("11", "Cục X")), ("cong_van", "22/CYA-VP", cv("22", "Cục X"))])
    d = res["cong_van"]["data"]
    assert res["cong_van"]["so_van_ban"] == 2
    assert d["mo_dau"][0]["so_lan"] == 2 and "Công văn số …" in d["mo_dau"][0]["mau"]
    assert d["dan_y"][0]["mau"].endswith("có ý kiến như sau:")
    assert d["de_nghi"][0]["mau"].startswith("Đề nghị cơ quan chủ trì soạn thảo")
    assert d["ket_thuc"][0]["mau"] == "Trên đây là ý kiến của Cơ quan A, đề nghị Cục X tổng hợp./."
    assert style_text.__doc__  # đưa vào chỉ thị ở giai đoạn 3 (đọc từ CSDL)


def test_precedent_name_without_document_number():
    """Kho thường chỉ lưu tệp dự thảo chưa có số công văn → dẫn theo trích yếu, kèm liên kết và tên tệp gốc."""
    from services.agent.tien_le import ref_md, ten_van_ban
    x = {"loai": "cong_van", "so_hieu": "", "title": "V/v tham gia ý kiến dự thảo Thông tư chữ ký số",
         "ngay_ban_hanh": "", "kinh_gui": ["Cục Chứng thực số"], "co_quan_lien_quan": "Cuc CTS"}
    assert ten_van_ban(x) == "Công văn V/v tham gia ý kiến dự thảo Thông tư chữ ký số gửi Cục Chứng thực số"
    x2 = {**x, "so_hieu": "123/CYA-VP", "ngay_ban_hanh": "2026-03-05"}
    assert ten_van_ban(x2) == "Công văn số 123/CYA-VP ngày 05/03/2026 gửi Cục Chứng thực số"
    e = {**x, "doc_id": "CV-1", "ten": ten_van_ban(x), "ten_tep": "Du thao CV.docx", "thu_muc": "Cuc CTS/Chu ky so"}
    assert ref_md(e) == ("[Công văn V/v tham gia ý kiến dự thảo Thông tư chữ ký số gửi Cục Chứng thực số](/tai-lieu?xem=CV-1)"
                         " – tệp “Du thao CV.docx” (Cuc CTS/Chu ky so)")


def test_report_template_parse_numbered_bold_and_markdown():
    """1.6.0: bố cục mẫu báo cáo của người dùng – đề mục đánh số / in đậm / Markdown; hướng dẫn trong ngoặc; phần đầu,
    phần cuối giữ nguyên; đoạn văn dài đánh số không phải đề mục; mục lớn có mục con không điền nội dung."""
    from services.agent import report_tpl as RT
    md = ("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\nBAN CƠ YẾU\n**BÁO CÁO**\nKết quả công tác năm 2026\n\n"
          "**I. ĐẶC ĐIỂM TÌNH HÌNH**\n(Khái quát bối cảnh)\n\n**II. KẾT QUẢ**\n**1. Công tác bảo mật**\n"
          "1.1. Mã hóa thông tin\n1.2. Chứng thực số\n"
          "1. Các đơn vị đã triển khai đầy đủ nhiệm vụ được giao trong năm, bảo đảm an toàn tuyệt đối thông tin bí mật nhà nước theo kế hoạch.\n"
          "2. Công tác huấn luyện\n\nIII. TỒN TẠI, HẠN CHẾ\n\nNơi nhận:\n- Như trên;\n- Lưu: VT.\n")
    t = RT.parse(md)
    assert t["dau"][0].startswith("CỘNG HÒA") and "**BÁO CÁO**" in t["dau"]
    assert [m["tieu_de"] for m in t["muc"]] == ["I. ĐẶC ĐIỂM TÌNH HÌNH", "II. KẾT QUẢ", "1. Công tác bảo mật", "1.1. Mã hóa thông tin",
                                                "1.2. Chứng thực số", "2. Công tác huấn luyện", "III. TỒN TẠI, HẠN CHẾ"]
    assert [m["la"] for m in t["muc"]] == [True, False, False, True, True, True, True]
    assert t["muc"][0]["huong_dan"] == "(Khái quát bối cảnh)" and "triển khai đầy đủ" in t["muc"][4]["huong_dan"]
    assert t["cuoi"][0] == "Nơi nhận:"
    out = RT.assemble(t, {"M1": "Nội dung [S1]", "M4": "Mã hóa [S2]"}, "BC")
    assert out.startswith("CỘNG HÒA") and "## I. ĐẶC ĐIỂM TÌNH HÌNH\n\nNội dung [S1]" in out
    assert "### 1. Công tác bảo mật" in out and "#### 1.1. Mã hóa thông tin\n\nMã hóa [S2]" in out and out.rstrip().endswith("- Lưu: VT.")
    md2 = "# Báo cáo\n\n## Tình hình chung\n\n## Kết quả\n\n### Kết quả A\n"
    t2 = RT.parse(md2)
    assert [m["tieu_de"] for m in t2["muc"]] == ["Báo cáo", "Tình hình chung", "Kết quả", "Kết quả A"]
    assert len(RT.parse("Chỉ là một đoạn văn bản không có đề mục nào cả.")["muc"]) < 2
    assert "M2 – " in RT.outline_text(RT.from_titles(RT.DEFAULT))


def test_route_attachments_always_summarize_first():
    """1.6.0: tệp đính kèm → tóm tắt (kể cả "phân tích"), nhiều tệp + "tổng hợp" → tổng hợp, góp ý → tham gia ý kiến."""
    import asyncio
    from services.orchestrator.pipelines import _generic_request, route
    assert asyncio.run(route("Phân tích văn bản này", "tu_dong", 1)) == "tom_tat"
    assert asyncio.run(route("Tóm tắt", "tu_dong", 1)) == "tom_tat"
    assert asyncio.run(route("Tổng hợp báo cáo chung", "tu_dong", 3)) == "tong_hop"
    assert asyncio.run(route("Góp ý dự thảo này", "tu_dong", 1)) == "gop_y"
    assert _generic_request("Tóm tắt và phân tích văn bản này giúp tôi")
    assert not _generic_request("Tóm tắt và đánh giá tác động tới công tác chứng thực số")
