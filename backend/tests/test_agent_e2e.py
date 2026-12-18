"""Kiểm thử tích hợp 1.3.0: tác vụ dài (agent-svc), giám định dữ liệu, giám sát – mô hình giả lập.

Chạy sau tests/run_stack.py (hoặc run_stack.sh):  python -m pytest -q tests/test_agent_e2e.py
"""
import json
import time

from tests.test_e2e import H, c, seeded, sse, wait_job  # noqa: F401  (seeded: fixture nạp dữ liệu mẫu)

NEW_DOC = """KẾ HOẠCH
Triển khai cấp phát chứng thư số năm 2027

Số: 45/KH-BTM

## I. MỤC ĐÍCH, YÊU CẦU

Bảo đảm cán bộ được cấp chứng thư số đúng đối tượng, đúng quy định.

## II. NỘI DUNG

1. Phòng Kỹ thuật chủ trì rà soát danh sách cán bộ đề nghị cấp chứng thư số, hoàn thành trước ngày 15/01/2027.
2. Các đơn vị phải báo cáo số lượng thiết bị USB Token hư hỏng trong thời hạn 10 ngày làm việc.
3. Thiết bị hư hỏng được thu hồi trong vòng 10 ngày làm việc kể từ ngày phát hiện.

## III. TỔ CHỨC THỰC HIỆN

Văn phòng phối hợp tổng hợp, báo cáo kết quả theo Quyết định 15/QĐ-ĐVA và Hướng dẫn 88/HD-XYZ.
"""


def upload(name: str, text: str, user="canbo") -> str:
    r = c.post("/api/agent/uploads", headers=H(user), files={"file": (name, text.encode("utf-8"), "text/markdown")})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def wait_task(tid: str, until=("xong", "loi", "cho_xac_nhan", "da_huy"), user="canbo", timeout=180) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        t = c.get(f"/api/agent/tasks/{tid}", headers=H(user)).json()
        if t["status"] in until:
            return t
        time.sleep(1)
    raise TimeoutError(tid)


def test_analyze_uploaded_document_report_with_verified_quotes():
    uid = upload("ke-hoach-cts.md", NEW_DOC)
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "phan_tich", "input": {
        "upload_id": uid, "yeu_cau": "Đơn vị phải làm gì với thiết bị hư hỏng?"}}).json()
    t = wait_task(t["id"])
    assert t["status"] == "xong", t
    assert [p["id"] for p in t["plan"]] == ["tiep_nhan", "cau_truc", "tom_tat", "doi_chieu", "tieu_chi", "nhan_dinh",
                                            "bao_cao", "kiem_chung"]
    assert all(p["status"] == "xong" for p in t["plan"]) and t["progress"] == 100
    a = t["artifacts"]
    # trích xuất bằng chương trình: thời hạn, nhiệm vụ, văn bản viện dẫn
    assert any("15/01/2027" in " ".join(d["moc"]) for d in a["deadlines"])
    assert any("Phòng Kỹ thuật" in x["chu_the"] for x in a["assignments"])
    refs = {r["so_hieu"]: r for r in a["refs"]}
    assert refs["15/QĐ-ĐVA"]["co_trong_kho"] and not refs["88/HD-XYZ"]["co_trong_kho"]
    # tiêu chí: trích dẫn bịa của mô hình bị loại, trích dẫn thật được giữ
    yes = [r for r in a["results"] if r["de_cap"]]
    assert yes and all("bịa" not in q for r in yes for q in r["trich_dan"])
    assert a["results"][0]["id"] == "yc"  # câu hỏi riêng của người dùng là tiêu chí đầu tiên
    assert any(not r["goi_mo_hinh"] for r in a["results"])  # tiêu chí không liên quan: không gọi mô hình
    md = t["result"]
    for h in ("## I. Tóm tắt", "## II. Nhận định chung", "## III. Vấn đề trọng tâm và đề xuất", "## IV. Nhiệm vụ, thời hạn",
              "## V. Đối chiếu", "## VI. Điểm cần lưu ý", "## Phụ lục A. Kết quả rà soát theo bộ tiêu chí", "88/HD-XYZ"):
        assert h in md, h
    assert any("trích dẫn không có trong văn bản" in w for w in t["warnings"])
    # 1.5.0: nhận định tổng hợp – nhãn bịa (L9) bị loại, số liệu bịa được đánh dấu; nhãn thật dẫn tới điều luật
    nd = a["nhan_dinh"]
    assert nd["nhan_dinh_chung"] and nd["van_de"][0]["ten"] == "Rà soát cấp chứng thư số"
    assert "L9" not in nd["van_de"][0]["can_cu"] and "[L9]" not in md
    assert "8888 ngày. *(số liệu cần đối chiếu)*" in md
    assert any("nhãn không có trong nguồn" in w for w in t["warnings"])
    if a["law"]:
        assert "L1" in nd["van_de"][0]["can_cu"] and "## Phụ lục B" in md
    # chủ sở hữu mới xem được
    assert c.get(f"/api/agent/tasks/{t['id']}", headers=H("kiemduyet1")).status_code == 404


def test_chat_with_attachment_summarizes_then_analyzes():
    """1.6.0: "Phân tích văn bản này" → tóm tắt trước, tóm tắt xong tự phân tích (câu lệnh chung: không có câu hỏi riêng)."""
    uid = upload("van-ban-moi.md", NEW_DOC)
    ev = sse({"message": "Phân tích văn bản này giúp tôi", "attachments": [uid]})
    fin = ev[-1][1]
    assert fin["route"] == "tom_tat" and fin["task"]["kind"] == "tom_tat"
    t = wait_task(fin["task"]["id"], until=("xong", "loi"))
    assert t["status"] == "xong" and t["conversation_id"] == fin["conversation_id"]
    for _ in range(20):
        t = c.get(f"/api/agent/tasks/{t['id']}", headers=H("canbo")).json()
        if (t["artifacts"].get("phan_tich") or {}).get("task_id"):
            break
        time.sleep(1)
    a = wait_task(t["artifacts"]["phan_tich"]["task_id"], until=("xong", "loi"))
    assert a["status"] == "xong" and a["input"]["yeu_cau"] == "" and a["conversation_id"] == fin["conversation_id"]


def test_summary_task_deep_with_short_sector_section():
    """1.5.0: chỉ yêu cầu tóm tắt → tác vụ tom_tat (không chạy bộ tiêu chí); đoạn cuối về nội dung liên quan đến ngành."""
    uid = upload("ke-hoach-tom-tat.md", NEW_DOC)
    ev = sse({"message": "Tóm tắt văn bản này giúp tôi", "attachments": [uid]})
    fin = ev[-1][1]
    assert fin["route"] == "tom_tat" and fin["task"]["kind"] == "tom_tat"
    t = wait_task(fin["task"]["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    assert [p["id"] for p in t["plan"]] == ["tiep_nhan", "cau_truc", "doc_phan", "tom_tat", "nganh", "hoan_thien"]
    a, md = t["artifacts"], t["result"]
    assert a["kind_vb"] == "ke_hoach"
    assert "## I. Tóm tắt nội dung" in md and "Nội dung liên quan đến ngành" in md
    assert "Tiêu đề mô hình tự thêm" not in md                      # bố cục do chương trình dựng
    assert "777" not in md                                           # ý có số bịa ở bước đọc phần bị loại
    assert "123456 thiết bị được cấp phát. *(số liệu cần đối chiếu)*" in md  # số bịa ở bản tóm tắt được đánh dấu
    assert "chứng thực số" in a["sector"]["text"] and a["sector"]["vi_tri"]
    assert "## II. Các vấn đề liên quan" not in md and "Phụ lục. Tiêu chí" not in md  # không có báo cáo tiêu chí
    assert any("Phòng Kỹ thuật" in x["chu_the"] for x in a["assignments"])
    assert any("số liệu" in w for w in t["warnings"])


def test_summary_without_sector_content_skips_model():
    doc = ("CÔNG VĂN\nVề việc tổ chức hội nghị tổng kết công tác năm\n\nSố: 12/CV-VP\n\n"
           "Văn phòng đề nghị các phòng chuẩn bị báo cáo tổng kết công tác năm, gửi về Văn phòng trước ngày 20/12/2026 "
           "để tổng hợp. Hội nghị tổ chức tại hội trường cơ quan, thành phần gồm lãnh đạo các phòng.\n")
    uid = upload("cv-hoi-nghi.md", doc)
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "tom_tat", "input": {"upload_id": uid}}).json()
    assert t["kind_label"] == "Tóm tắt văn bản" and t["title"].startswith("Tóm tắt:")
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    assert t["artifacts"]["kind_vb"] == "cong_van"
    assert "không có nội dung liên quan trực tiếp" in t["artifacts"]["sector"]["text"]


def test_draft_outline_confirm_then_write():
    r = c.post("/api/chat/chat", headers=H("canbo"), json={
        "message": "Soạn tờ trình về việc cấp bổ sung thiết bị lưu khóa bí mật USB Token", "stream": False}).json()
    assert r["route"] == "soan_thao" and r["task"]["kind"] == "soan_thao"
    t = wait_task(r["task"]["id"])
    assert t["status"] == "cho_xac_nhan" and t["awaiting"] == "dan_y"
    phan = t["confirm"]["phan"]
    assert [p["tieu_de"] for p in phan][:2] == ["I. Sự cần thiết", "II. Nội dung đề nghị"]
    phan[0]["y"].append("Bổ sung: căn cứ Quyết định 15/QĐ-ĐVA")
    assert c.post(f"/api/agent/tasks/{t['id']}/confirm", headers=H("canbo"), json={"phan": phan}).json()["ok"]
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    a = t["artifacts"]
    assert "TỜ TRÌNH" in t["result"] and "DỰ THẢO" in t["result"]
    assert "[S" in a["ban_can_cu"] and "[S" not in t["result"]  # bản sạch không có chỉ số căn cứ
    assert "Phụ lục căn cứ" in a["ban_can_cu"]
    assert any(s["nguon"] == "B" for s in a["sources"])  # có căn cứ từ văn bản chuẩn


def test_synthesis_from_uploaded_reports_numbers_by_code():
    u1 = upload("bc-don-vi-1.md", "# Báo cáo tuần Đơn vị 1\n\nTrong tuần xử lý 5 sự cố, cấp phát 12 thiết bị.\n")
    u2 = upload("bc-don-vi-2.md", "# Báo cáo tuần Đơn vị 2\n\nTrong tuần xử lý 3 sự cố, cấp phát 4 thiết bị.\n")
    ev = sse({"message": "Tổng hợp báo cáo chung từ các báo cáo này", "attachments": [u1, u2]})
    fin = ev[-1][1]
    assert fin["route"] == "tong_hop" and fin["task"]["kind"] == "tong_hop"
    t = wait_task(fin["task"]["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    tbl = {(r["chi_tieu"], r["don_vi_tinh"]): r["tong"] for r in t["artifacts"]["table"]}
    assert tbl[("Số sự cố", "sự cố")] == 8 and tbl[("Số thiết bị", "thiết bị")] == 16
    assert any("123456" in w for w in t["warnings"])  # số liệu bịa của mô hình bị loại


def test_cancel_and_retry():
    uid = upload("dai.md", NEW_DOC * 3)
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "phan_tich", "input": {"upload_id": uid}}).json()
    assert c.post(f"/api/agent/tasks/{t['id']}/cancel", headers=H("canbo")).json()["ok"]
    t2 = wait_task(t["id"], until=("da_huy",))
    assert t2["status"] == "da_huy"
    assert c.post(f"/api/agent/tasks/{t['id']}/retry", headers=H("canbo")).json()["ok"]
    # hàng đợi agent chạy 1 tiến trình: chờ lâu hơn khi các bài kiểm thử trước còn tác vụ trong hàng đợi
    assert wait_task(t["id"], until=("xong", "loi"), timeout=480)["status"] == "xong"


def test_quality_agent_detects_conflict_missing_reference_and_gap():
    code = f"{int(time.time()) % 9000 + 100}/HD-ABC"  # mã viện dẫn chưa có trong kho (khác nhau mỗi lần chạy)
    # tài liệu tham khảo có thời hạn thu hồi khác văn bản chuẩn 15/QĐ-ĐVA (07 ngày làm việc)
    r = c.post("/api/ingest/jobs", headers=H("canbo"), files={"file": ("so-tay-token.md", (
        f"---\nten: \"Sổ tay sử dụng thiết bị lưu khóa\"\nso_hieu: \"{int(time.time())}/ST-PKT\"\nloai: tai_lieu_ky_thuat\n---\n\n# Sổ tay sử dụng thiết bị lưu khóa\n\n"
        "## Thu hồi\n\nThiết bị hư hỏng được thu hồi trong vòng 10 ngày làm việc.\n\n"
        f"Thực hiện theo Hướng dẫn {code}.\n").encode("utf-8"), "text/markdown")}, data={"do_mat": "0", "don_vi": "chung"}).json()
    j = wait_job(r["id"])
    c.post(f"/api/ingest/jobs/{j['id']}/approve", headers=H("kiemduyet1"), json={"track": "A"}).raise_for_status()
    assert wait_job(j["id"])["status"] == "da_duyet"
    # lỗ hổng tri thức: câu hỏi không có căn cứ
    c.post("/api/chat/chat", headers=H("canbo"), json={"message": "KHÔNG TRÍCH quy định về tàu ngầm hạt nhân", "mode": "tra_cuu", "stream": False})
    assert c.post("/api/agent/quality/runs", headers=H("canbo")).status_code == 403
    rid = c.post("/api/agent/quality/runs", headers=H("kiemduyet1")).json()["id"]
    for _ in range(120):
        sm = c.get("/api/agent/quality/summary", headers=H("kiemduyet1")).json()
        run = next(x for x in sm["runs"] if x["id"] == rid)
        if run["status"] != "dang_chay":
            break
        time.sleep(1)
    assert run["status"] == "xong", run
    assert run["mode"] == "llm"  # QA_LLM_MODE=on trong chế độ kiểm thử: tầng 2 kiểm tra chéo
    f = c.get("/api/agent/quality/findings", headers=H("kiemduyet1")).json()
    mt = [x for x in f if x["kind"] == "mau_thuan" and "hu hong thu hoi" in x["data"].get("key", "")]
    assert mt and mt[0]["verified"] == "xac_nhan" and mt[0]["severity"] == "cao"
    assert any(x["kind"] == "vien_dan" and code in x["title"] for x in f)
    assert any(x["kind"] == "lo_hong" for x in f)
    # đánh dấu bỏ qua → lượt sau không mở lại
    assert c.post(f"/api/agent/quality/findings/{mt[0]['id']}", headers=H("kiemduyet1"),
                  json={"status": "bo_qua", "resolution": "Sổ tay cũ, sẽ thu hồi"}).json()["ok"]
    rid2 = c.post("/api/agent/quality/runs", headers=H("kiemduyet1")).json()["id"]
    for _ in range(120):
        run = next(x for x in c.get("/api/agent/quality/summary", headers=H("kiemduyet1")).json()["runs"] if x["id"] == rid2)
        if run["status"] != "dang_chay":
            break
        time.sleep(1)
    again = c.get("/api/agent/quality/findings", headers=H("kiemduyet1"), params={"status": "bo_qua"}).json()
    assert any(x["id"] == mt[0]["id"] for x in again)


def test_monitor_overview_logs_and_queue():
    c.post("/api/chat/chat", headers=H("canbo"), json={"message": "Xin chào", "stream": False})
    assert c.get("/api/audit/monitor/overview", headers=H("canbo")).status_code == 403
    o = c.get("/api/audit/monitor/overview", headers=H("quantri"), params={"hours": 1}).json()
    assert o["kpi"]["cau_hoi"] >= 1 and o["kpi"]["nguoi_dung"] >= 1 and len(o["series"]) == 24
    assert o["kpi"]["goi_mo_hinh"] >= 1 and any(r["route"] == "chao_hoi" for r in o["routes"])
    assert any(t["kind"] == "phan_tich" for t in o["tasks"])
    assert "cpu_count" in o["system"]
    lg = c.get("/api/audit/monitor/logs", headers=H("quantri")).json()
    assert any(r.get("event") == "guard.block" or r.get("event") == "agent.create" for r in lg["rows"])
    h = c.get("/api/audit/monitor/health", headers=H("quantri")).json()
    assert {x["name"] for x in h["services"]} >= {"orchestrator", "agent", "mo-hinh"}
    q = c.get("/api/agent/queue", headers=H("quantri")).json()
    assert "by_status" in q and "interactive" in q


CY_DOC = """HƯỚNG DẪN
Bảo đảm an toàn thông tin trên hệ thống thông tin của đơn vị

Số: 12/HD-CY

Căn cứ Luật Cơ yếu số 05/2011/QH13; Luật An toàn thông tin mạng số 86/2015/QH13.

## I. YÊU CẦU

1. Thông tin bí mật nhà nước truyền đưa trên mạng máy tính phải được mã hóa bằng mật mã cơ yếu.
2. Phòng Kỹ thuật chủ trì đề nghị tổ chức cơ yếu cấp trên triển khai sản phẩm mật mã, hoàn thành trước ngày 30/6/2027.
"""


def test_analyze_co_yeu_criteria_cite_legal_basis_and_flag_expired_law():
    uid = upload("huong-dan-cy.md", CY_DOC)
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "phan_tich", "input": {"upload_id": uid}}).json()
    t = wait_task(t["id"])
    assert t["status"] == "xong", t
    a = t["artifacts"]
    assert a["criteria"]["name"] == "phan-tich-co-yeu"
    assert all(r.get("can_cu") for r in a["results"])
    # căn cứ hết hiệu lực: chương trình phát hiện, không cần mô hình
    refs = {r["so_hieu"]: r for r in a["refs"]}
    assert refs["86/2015/QH13"]["het_hieu_luc"] and not refs["05/2011/QH13"].get("het_hieu_luc")
    md = t["result"]
    assert "Hết hiệu lực từ 2026-07-01" in md and "116/2025/QH15" in md
    assert any("hết hiệu lực" in w for w in t["warnings"])


# ================================================================ 1.4.0: kho văn bản đã ban hành, tham gia ý kiến
PREC = """---
ten: "Công văn tham gia ý kiến dự thảo Nghị định về an toàn thông tin cơ quan nhà nước"
so_hieu: "{so}"
loai: cong_van
---

# Tham gia ý kiến dự thảo Nghị định về an toàn thông tin

Đơn vị đề nghị bổ sung quy định thông tin bí mật nhà nước truyền qua mạng phải được mã hóa bằng mật mã cơ yếu;
đề nghị cơ quan chủ trì lấy ý kiến Ban Cơ yếu Chính phủ đối với nội dung về mật mã.
"""


def _archive_precedent() -> str:
    so = f"{int(time.time()) % 9000 + 100}/CV-ĐVA"
    r = c.post("/api/ingest/jobs", headers=H("canbo"), data={"nhom": "van_ban_di"},
               files={"file": ("cv-gop-y-cu.md", PREC.format(so=so).encode(), "text/markdown")}).json()
    j = wait_job(r["id"])
    assert j["meta"]["nhom"] == "van_ban_di", j
    c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet1"), json={"track": "A"}).raise_for_status()
    assert wait_job(r["id"])["status"] == "da_duyet"
    return so


def test_ingest_rejects_unknown_group():
    r = c.post("/api/ingest/jobs", headers=H("canbo"), data={"nhom": "linh_tinh"},
               files={"file": ("x.md", b"# X\n\nNoi dung thu nghiem du dai.\n", "text/markdown")})
    assert r.status_code == 422


def test_gop_y_structure_aspects_confirm_and_archive():
    import pathlib
    so_cu = _archive_precedent()
    fx = (pathlib.Path(__file__).parent / "fixtures" / "du-thao-gop-y.md").read_text(encoding="utf-8")
    uid = upload("du-thao-nghi-dinh.md", fx)
    # tham gia ý kiến = hình thức "gop_y" của mẫu Công văn trong phân hệ Soạn văn bản tham mưu
    cat = c.get("/api/agent/catalog", headers=H("canbo")).json()
    cv = next(d for d in cat["drafts"] if d["name"] == "soan-cong-van-gop-y")
    assert [m["id"] for m in cv["che_do"]] == ["tra_loi", "gop_y"]
    assert all(not d["che_do"] for d in cat["drafts"] if d["name"] != "soan-cong-van-gop-y")
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "che_do": "gop_y",
        "upload_id": uid, "cv_co_quan": "Bộ Tư pháp", "cv_so_hieu": "12/CV-BTP", "cv_ngay": "2026-11-02",
        "don_vi": "Ban Cơ yếu Đơn vị A", "nguoi_ky": "TRƯỞNG BAN – Nguyễn Văn A"}}).json()
    assert t["kind"] == "soan_thao" and t["title"].startswith("Công văn: Tham gia ý kiến"), t
    t = wait_task(t["id"])
    assert t["status"] == "cho_xac_nhan" and t["awaiting"] == "tong_hop" and t["che_do"] == "gop_y", t
    assert "confirm_sources" not in t  # không phải màn hình duyệt dàn ý
    assert t["title"] == "Công văn: Tham gia ý kiến dự thảo Nghị định quy định về bảo đảm an toàn thông tin trong cơ quan nhà nước"
    assert [p["id"] for p in t["plan"]] == ["tiep_nhan", "thuat_ngu", "can_cu", "nhiem_vu", "ky_thuat", "tong_hop", "hoan_thien"]
    cf = t["confirm"]
    by = {}
    for m in cf["muc"]:
        by.setdefault(m["khia_canh"], []).append(m)
    # thuật ngữ (chương trình): danh mục cách viết cần tránh
    assert any("sản phẩm mã hóa" in m["nhan_xet"] for m in by["thuat_ngu"])
    # căn cứ (chương trình): hết hiệu lực; thiếu Luật Cơ yếu, Luật Giao dịch điện tử; 15/QĐ-ĐVA có trong kho → không góp ý
    cc = " ".join(m["nhan_xet"] + m["de_nghi_sua"] for m in by["can_cu"])
    assert "86/2015/QH13" in cc and "116/2025/QH15" in cc and "Luật Cơ yếu" in cc and "20/2023/QH15" in cc
    assert "15/QĐ-ĐVA" not in cc
    assert cc.count("116/2025/QH15") == 1  # đề nghị thay căn cứ hết hiệu lực, không lặp "chưa viện dẫn"
    keys = [(m["vi_tri"], m["nhan_xet"]) for m in cf["muc"]]
    assert len(keys) == len(set(keys))  # không trùng ý kiến giữa các khía cạnh
    # nhiệm vụ (mô hình): đúng vị trí; căn cứ không có trong quy định tra được → "(cần đối chiếu)"
    nv = by["nhiem_vu"][0]
    assert nv["vi_tri"] == "Khoản 1 Điều 5" and nv["can_cu"].endswith("(cần đối chiếu)")
    assert any(m["vi_tri"] == "Khoản 2 Điều 5" for m in by["ky_thuat"])
    assert not any(m["vi_tri"] == "Khoản 1 Điều 5" for m in by["ky_thuat"])
    assert cf["kien_nghi"] and cf["y_kien_chung"].startswith("Ban Cơ yếu Đơn vị A cơ bản nhất trí")
    assert any(p["so_hieu"] == so_cu for p in cf["tien_le"])  # ý kiến đơn vị đã tham gia trước đây
    # người dùng bỏ một ý kiến, sửa kiến nghị
    muc = [{**m, "chon": m is not by["thuat_ngu"][0]} for m in cf["muc"]]
    bo = by["thuat_ngu"][0]["nhan_xet"]
    r = c.post(f"/api/agent/tasks/{t['id']}/confirm", headers=H("canbo"), json={"gop_y": {
        "y_kien_chung": cf["y_kien_chung"], "muc": muc, "kien_nghi": ["Đề nghị lấy ý kiến Ban Cơ yếu Chính phủ"]}})
    assert r.status_code == 200, r.text
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    md = t["result"]
    i1, i2, i3 = md.index("## 1. Căn cứ"), md.index("## 2. Nội dung tham gia ý kiến"), md.index("## 3. Đề xuất, kiến nghị")
    assert i1 < i2 < i3
    assert "Thực hiện đề nghị của Bộ Tư pháp tại Công văn số 12/CV-BTP ngày 02/11/2026" in md
    assert "2.2. Ý kiến cụ thể" in md and "BẢNG TỔNG HỢP ĐỀ XUẤT CHỈNH SỬA" not in md
    assert bo not in md and "Tại khoản 1 Điều 5:**" in md
    # 1.6.0: sửa trực tiếp – câu chữ dự thảo mô hình trích phải có nguyên văn; trích sai → lấy câu đầu của đoạn
    assert "- Dự thảo quy định: “Bộ Công an”." in md and "- Đề nghị sửa thành: “Ban Cơ yếu Chính phủ chủ trì" in md
    assert "câu không có trong dự thảo xyz" not in md
    assert md.index("Tại phần căn cứ") < md.index("Tại khoản 1 Điều 5") < md.index("Tại khoản 2 Điều 5")
    assert "Phụ lục nguồn" in t["artifacts"]["ban_can_cu"] and "Phụ lục nguồn" not in md
    # đưa văn bản đã ban hành vào kho → tác vụ nạp nhóm van_ban_di chờ kiểm duyệt
    r = c.post(f"/api/agent/tasks/{t['id']}/archive", headers=H("canbo"), json={"so_hieu": "99/CV-ĐVA"}).json()
    j = wait_job(r["job_id"], user="canbo")
    assert j["meta"]["nhom"] == "van_ban_di" and j["meta"]["so_hieu"] == "99/CV-ĐVA" and j["status"] == "cho_duyet"
    assert c.post(f"/api/agent/tasks/{t['id']}/archive", headers=H("canbo"), json={}).status_code == 409


def test_chat_gop_y_routes_with_and_without_attachment():
    ev = sse({"message": "Soạn công văn tham gia ý kiến vào dự thảo Thông tư về chữ ký số"})
    fin = ev[-1][1]
    assert fin["route"] == "gop_y" and "đính kèm tệp dự thảo" in fin["answer"]
    uid = upload("du-thao-tt.md", "# DỰ THẢO THÔNG TƯ\n\n### Điều 1. Phạm vi\n\nThông tư quy định về chữ ký số chuyên dùng.\n")
    ev = sse({"message": "Tham gia ý kiến dự thảo này", "attachments": [uid]})
    fin = ev[-1][1]
    assert fin["route"] == "gop_y" and fin["task"]["kind"] == "soan_thao"
    t = c.get(f"/api/agent/tasks/{fin['task']['id']}", headers=H("canbo")).json()
    assert t["che_do"] == "gop_y" and t["input"]["mau"] == "soan-cong-van-gop-y"


def test_gop_y_mode_alias_autodetect_and_validation():
    uid = upload("du-thao-a.md", "# DỰ THẢO QUY CHẾ\n\n### Điều 1. Phạm vi\n\nQuy chế quy định sử dụng chữ ký số.\n")
    # kind "gop_y" của bản 1.4.0 → tác vụ soạn thảo, hình thức gop_y
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "gop_y", "input": {"upload_ids": [uid]}}).json()
    assert t["kind"] == "soan_thao"
    assert c.get(f"/api/agent/tasks/{t['id']}", headers=H("canbo")).json()["che_do"] == "gop_y"
    c.post(f"/api/agent/tasks/{t['id']}/cancel", headers=H("canbo"))
    # Công văn + tệp + chủ đề "tham gia ý kiến" → tự chọn hình thức gop_y
    uid = upload("du-thao-b.md", "# DỰ THẢO QUY CHẾ\n\n### Điều 1. Phạm vi\n\nQuy chế quy định sử dụng chữ ký số.\n")
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "chu_de": "Tham gia ý kiến dự thảo Quy chế chữ ký số", "upload_ids": [uid]}}).json()
    assert c.get(f"/api/agent/tasks/{t['id']}", headers=H("canbo")).json()["che_do"] == "gop_y"
    c.post(f"/api/agent/tasks/{t['id']}/cancel", headers=H("canbo"))
    # hình thức gop_y với mẫu không có cấu hình tham gia ý kiến → từ chối; thiếu dự thảo → từ chối
    r = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-to-trinh", "che_do": "gop_y", "upload_ids": [uid]}})
    assert r.status_code == 400
    r = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "che_do": "gop_y"}})
    assert r.status_code == 400 and "dự thảo" in r.text


def _docx(path, body: list[str], noi_nhan: list[str]):
    """Văn bản .docx kiểu Nghị định 30: thân văn bản + bảng chữ ký (ô trái Nơi nhận, ô phải người ký)."""
    from docx import Document as Docx
    d = Docx()
    for x in body:
        d.add_paragraph(x)
    t = d.add_table(rows=1, cols=2)
    left, right = t.rows[0].cells
    left.text = noi_nhan[0]
    for x in noi_nhan[1:]:
        left.add_paragraph(x)
    right.text = "KT. GIÁM ĐỐC"
    for x in ("PHÓ GIÁM ĐỐC", "", "Nguyễn Văn An"):
        right.add_paragraph(x)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(path))


def test_import_archive_folders_drafts_and_m_marker(tmp_path):
    """1.5.0: nạp kho theo thư mục <cơ quan>/<chủ đề>; bản nháp được đánh dấu, không làm tiền lệ; ký hiệu M → Mật."""
    from tools.import_archive import main
    tag = str(int(time.time()))
    _test_import_archive(_archive(tmp_path, tag), tmp_path / "bao-cao.csv", tag, main)


def _archive(tmp_path, tag: str):
    """Kho mẫu: một công văn tham gia ý kiến (có ký hiệu M) và bản dự thảo của nó trong cùng thư mục chủ đề."""
    root = tmp_path / "kho"
    body = ["CƠ QUAN A", f"Số: {tag[-4:]}/CYA-VP", "V/v tham gia ý kiến dự thảo Thông tư về chữ ký số chuyên dùng",
            "Kính gửi: Cục Chứng thực số",
            f"Cơ quan A đề nghị bổ sung quy định kiểm tra hiệu lực chứng thư số trước khi ký (mã lô {tag}). "
            "Đề nghị thống nhất thuật ngữ mật mã dân sự theo Luật An ninh mạng; làm rõ trách nhiệm của tổ chức "
            "cung cấp dịch vụ chứng thực chữ ký số chuyên dùng đối với thuê bao là cơ quan nhà nước.",
            "Về Điều 5 dự thảo: đề nghị quy định rõ thời hạn thu hồi chứng thư số khi cán bộ chuyển công tác, nghỉ hưu "
            "hoặc thiết bị lưu khóa bí mật bị mất, hư hỏng; bổ sung trách nhiệm báo cáo của cơ quan quản lý thuê bao.",
            "Về Điều 9 dự thảo: đề nghị bổ sung yêu cầu thiết bị lưu khóa bí mật phải được kiểm định, đánh giá trước khi "
            "đưa vào sử dụng và được quản lý thống nhất theo quy định của Ban Cơ yếu Chính phủ."]
    _docx(root / "Cuc Chung thuc so" / "Chu ky so" / "CV gop y - du thao.docx", body[:1] + body[2:],
          ["Nơi nhận:", "- Như trên;", "- Lưu: VT."])
    _docx(root / "Cuc Chung thuc so" / "Chu ky so" / "CV gop y chu ky so.docx", body + ["Trân trọng."],
          ["Nơi nhận:", "- Như trên;", "- Lưu: VT, P1.", "M"])
    # tệp dự thảo đứng riêng, chưa có số công văn (kiểu phổ biến trong kho của đơn vị) → vẫn dùng làm tiền lệ
    _docx(root / "Cuc Chung thuc so" / "Ke hoach" / "Du thao CV gop y ke hoach.docx",
          ["CƠ QUAN A", "Số:      /CYA-VP", "V/v tham gia ý kiến dự thảo Kế hoạch triển khai chữ ký số chuyên dùng",
           "Kính gửi: Cục Chứng thực số",
           f"Cơ quan A nhất trí với dự thảo Kế hoạch (mã {tag}); đề nghị bổ sung nhiệm vụ tập huấn sử dụng chữ ký số "
           "cho cán bộ làm công tác văn thư và phân công rõ đơn vị chủ trì hướng dẫn kỹ thuật tại từng cơ quan."],
          ["Nơi nhận:", "- Như trên;", "- Lưu: VT."])
    (root / "Cuc Chung thuc so" / "Chu ky so" / "~$CV tam.docx").write_bytes(b"x")
    (root / "Cuc Chung thuc so" / "ghi-chu.pdf").write_bytes(b"%PDF-1.4")
    return root


def _test_import_archive(root, report, tag, main) -> tuple[str, str]:
    """Nạp kho mẫu, kiểm tra báo cáo, độ mật, bản nháp, bộ lọc tìm kiếm. Trả (doc_id bản chính, doc_id bản nháp)."""
    import csv
    assert main([str(root), "--duyet", "--bao-cao", str(report)]) == 0
    rows = {r["tep"].replace("\\", "/"): r for r in csv.DictReader(report.open(encoding="utf-8-sig"))}
    final, draft = rows["Cuc Chung thuc so/Chu ky so/CV gop y chu ky so.docx"], rows["Cuc Chung thuc so/Chu ky so/CV gop y - du thao.docx"]
    assert final["trang_thai"] == "da_duyet" and draft["trang_thai"] == "da_duyet"
    assert final["co_quan_lien_quan"] == "Cuc Chung thuc so" and final["chu_de"] == "Chu ky so"
    assert final["do_mat"] == "1" and final["ban_nhap"] == "" and final["loai"] == "cong_van"
    assert final["kinh_gui"] == "Cục Chứng thực số" and final["nguoi_ky"] == "Nguyễn Văn An"
    assert draft["ban_nhap"] == "có" and draft["ban_chinh"] == "CV gop y chu ky so.docx"
    single = rows["Cuc Chung thuc so/Ke hoach/Du thao CV gop y ke hoach.docx"]
    assert single["trang_thai"] == "da_duyet" and single["ban_nhap"] == "" and single["so_hieu"] == ""
    assert single["chu_de"] == "Ke hoach" and single["loai"] == "cong_van"
    assert rows["Cuc Chung thuc so/Chu ky so/~$CV tam.docx"]["trang_thai"] == "bo_qua"
    assert rows["Cuc Chung thuc so/ghi-chu.pdf"]["trang_thai"] == "bo_qua"  # mặc định chỉ nạp .docx, .doc
    j = c.get(f"/api/ingest/jobs/{final['job_id']}", headers=H("kiemduyet1")).json()
    assert any("chữ M trong khối Nơi nhận" in w for w in j["warnings"]) and j["meta"]["do_mat"] == 1
    # tiền lệ: bỏ bản nháp; văn bản Mật chỉ người có cấp độ Mật trở lên thấy
    q = {"query": f"kiểm tra hiệu lực chứng thư số trước khi ký {tag}", "top_k": 10,
         "filters": {"nhom": "van_ban_di", "bo_ban_nhap": True, "co_quan_lien_quan": "Cuc Chung thuc so"}}
    hits = c.post("/api/search/search", headers=H("kiemduyet1"), json=q).json()["results"]
    ids = {h["doc_id"] for h in hits}
    dj = c.get(f"/api/ingest/jobs/{draft['job_id']}", headers=H("kiemduyet1")).json()
    assert j["doc_id"] in ids and dj["doc_id"] not in ids
    q["filters"].pop("bo_ban_nhap")
    assert dj["doc_id"] in {h["doc_id"] for h in c.post("/api/search/search", headers=H("kiemduyet1"), json=q).json()["results"]}
    assert j["doc_id"] not in {h["doc_id"] for h in c.post("/api/search/search", headers=H("canbo"), json=q).json()["results"]}
    return j["doc_id"], dj["doc_id"]


def test_knowledge_cards_extracted_verified_and_style_bank(tmp_path):
    """1.5.0: thẻ tri thức – câu trích kiểm chứng nguyên văn, ý có số liệu bịa bị loại, bản nháp bỏ qua; bộ văn phong."""
    from tools.import_archive import main
    tag = str(int(time.time()) + 7)
    final_id, draft_id = _test_import_archive(_archive(tmp_path, tag), tmp_path / "bc.csv", tag, main)
    card = {}
    for _ in range(3):  # mỗi lượt tối đa CARD_BATCH thẻ; các bài trước có thể còn văn bản chờ
        assert c.post("/api/agent/cards/run", headers=H("kiemduyet1")).json()["ok"]
        t0 = time.time()
        while time.time() - t0 < 120:
            card = c.get(f"/api/agent/cards/{final_id}", headers=H("kiemduyet1")).json()
            if card.get("status") in ("xong", "loi"):
                break
            time.sleep(2)
        if card.get("status") == "xong":
            break
    assert card["status"] == "xong", card
    assert card["co_quan_lien_quan"] == "Cuc Chung thuc so" and card["do_mat"] == 1 and card["loai"] == "cong_van"
    qd = {x["y"]: x for x in card["quan_diem"]}
    assert qd["Cần kiểm tra hiệu lực chứng thư số trước khi ký."]["kiem_chung"]
    assert tag in qd["Cần kiểm tra hiệu lực chứng thư số trước khi ký."]["trich"]   # câu trích nguyên văn
    bad = qd["Dự thảo chưa thống nhất thuật ngữ mật mã dân sự."]
    assert not bad["kiem_chung"] and bad["trich"] == ""                              # câu trích bịa bị bỏ
    assert not any("999" in x["y"] for x in card["kien_nghi"]) and "Đã loại 1 ý" in card["reason"]
    assert c.get(f"/api/agent/cards/{draft_id}", headers=H("kiemduyet1")).json()["status"] == "bo_qua"
    assert c.get(f"/api/agent/cards/{final_id}", headers=H("canbo")).status_code == 404   # thẻ văn bản Mật
    lst = c.get("/api/agent/cards", headers=H("kiemduyet1"), params={"co_quan": "Cuc Chung thuc so", "status": "xong"}).json()
    assert final_id in {x["doc_id"] for x in lst["items"]}
    st = c.get("/api/agent/cards/stats", headers=H("kiemduyet1")).json()
    assert st["trang_thai"].get("xong", 0) >= 1 and st["trang_thai"].get("bo_qua", 0) >= 1
    # cán bộ sửa thẻ, loại khỏi tiền lệ; câu trích không có nguyên văn → chưa kiểm chứng
    r = c.put(f"/api/agent/cards/{final_id}", headers=H("kiemduyet1"), json={
        "khong_dung": True, "quan_diem": [{"y": "Ý cán bộ bổ sung về thuê bao", "trich": "câu không có trong văn bản gốc nào cả"}]}).json()
    assert r["khong_dung"] and r["edited_by"] == "kiemduyet1" and not r["quan_diem"][0]["kiem_chung"]
    assert c.put(f"/api/agent/cards/{final_id}", headers=H("canbo"), json={"khong_dung": False}).status_code == 403
    # bộ văn phong: mẫu câu khái quát, không còn số liệu của văn bản gốc
    c.put(f"/api/agent/cards/{final_id}", headers=H("kiemduyet1"), json={"khong_dung": False})
    assert "cong_van" in c.post("/api/agent/style/rebuild", headers=H("kiemduyet1")).json()["loai"]
    sty = {x["loai"]: x for x in c.get("/api/agent/style", headers=H("kiemduyet1")).json()["items"]}
    de_nghi = sty["cong_van"]["data"].get("de_nghi") or []
    assert de_nghi and all(tag not in e["mau"] for e in de_nghi)
    assert any(e["mau"].startswith("Đề nghị thống nhất thuật ngữ") for e in de_nghi)


def test_analysis_and_gopy_use_knowledge_card_precedents(tmp_path):
    """1.5.0: phân tích, tham gia ý kiến dùng thẻ tri thức (quan điểm, kiến nghị kèm nguyên văn) làm tiền lệ."""
    from tools.import_archive import main
    tag = str(int(time.time()) + 13)
    final_id, _ = _test_import_archive(_archive(tmp_path, tag), tmp_path / "bc.csv", tag, main)
    def card_status():  # thẻ chưa có (lượt chạy nền chưa đồng bộ sổ đăng ký) → coi như đang chờ
        return c.get(f"/api/agent/cards/{final_id}", headers=H("kiemduyet1")).json().get("status", "cho")

    for _ in range(4):
        c.post("/api/agent/cards/run", headers=H("kiemduyet1"))
        t0 = time.time()
        while time.time() - t0 < 120 and card_status() == "cho":
            time.sleep(2)
        if card_status() == "xong":
            break
    assert card_status() == "xong"
    doc = (f"KẾ HOẠCH\nKiểm tra hiệu lực chứng thư số trước khi ký năm 2027\n\nSố: {tag[-3:]}/KH-BTM\n\n"
           "## I. NỘI DUNG\n\n1. Phòng Kỹ thuật chủ trì kiểm tra hiệu lực chứng thư số trước khi ký văn bản điện tử; "
           "thu hồi chứng thư số khi cán bộ chuyển công tác, thiết bị lưu khóa bí mật bị mất, hư hỏng.\n\n"
           f"2. Tổ chức cung cấp dịch vụ chứng thực chữ ký số chuyên dùng phối hợp thực hiện (mã {tag}).\n")
    r = c.post("/api/agent/uploads", headers=H("kiemduyet1"), files={"file": ("kh-cts.md", doc.encode(), "text/markdown")})
    uid = r.json()["id"]
    t = c.post("/api/agent/tasks", headers=H("kiemduyet1"), json={"kind": "phan_tich", "input": {"upload_id": uid}}).json()
    t = wait_task(t["id"], until=("xong", "loi"), user="kiemduyet1", timeout=300)
    assert t["status"] == "xong", t
    tl = t["artifacts"]["tien_le"]
    assert tl and any(x["kieu"] == "the" and x["items"] for x in tl), tl   # tiền lệ là thẻ tri thức, có ý quan điểm/kiến nghị
    assert "(tiền lệ)" in t["result"] and "## Phụ lục B" in t["result"] and "[T1]" in t["result"]
    assert "](/tai-lieu?xem=" in t["result"]                       # tiền lệ có liên kết mở toàn văn
    assert all(x.get("link") for x in tl) and any(x.get("ten_tep") for x in tl if x["kieu"] == "the")
    # người không đủ cấp độ: không thấy tiền lệ từ văn bản Mật
    uid2 = c.post("/api/agent/uploads", headers=H("canbo"), files={"file": ("kh-cts2.md", doc.encode(), "text/markdown")}).json()["id"]
    t2 = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "phan_tich", "input": {"upload_id": uid2}}).json()
    t2 = wait_task(t2["id"], until=("xong", "loi"), timeout=300)
    assert t2["status"] == "xong" and final_id not in {x["doc_id"] for x in t2["artifacts"]["tien_le"]}


# ---------------------------------------------------------------- 1.6.0
def test_summary_then_followup_analysis_reuses_summary():
    """Phân tích lồng vào tóm tắt: tóm tắt xong mới tạo phân tích; phân tích dùng lại kết quả tóm tắt; không tạo trùng."""
    uid = upload("ke-hoach-tiep.md", NEW_DOC)
    s = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "tom_tat", "input": {"upload_id": uid}}).json()
    assert c.post(f"/api/agent/tasks/{s['id']}/phan-tich", headers=H("canbo"), json={}).status_code in (409, 200)
    s = wait_task(s["id"], until=("xong", "loi"))
    assert s["status"] == "xong", s
    a = c.post(f"/api/agent/tasks/{s['id']}/phan-tich", headers=H("canbo"), json={"yeu_cau": ""}).json()
    assert a["kind"] == "phan_tich"
    again = c.post(f"/api/agent/tasks/{s['id']}/phan-tich", headers=H("canbo"), json={}).json()
    assert again["id"] == a["id"] and again["moi"] is False
    assert c.post(f"/api/agent/tasks/{s['id']}/phan-tich", headers=H("kiemduyet1"), json={}).status_code == 404
    t = wait_task(a["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    assert t["input"]["tu_tom_tat"] == s["id"]
    steps = {p["id"]: p for p in t["plan"]}
    assert "Dùng lại" in steps["tom_tat"]["out"] and "Dùng lại" in steps["tiep_nhan"]["out"]
    assert "Nhận định chung" in t["result"]
    s2 = c.get(f"/api/agent/tasks/{s['id']}", headers=H("canbo")).json()
    assert s2["artifacts"]["phan_tich"]["task_id"] == a["id"]


def test_chat_attachment_summarizes_and_auto_analyzes_when_asked():
    """Trò chuyện: tệp đính kèm luôn tóm tắt trước; yêu cầu có đánh giá → tóm tắt xong tự tạo phân tích; bỏ qua được."""
    uid = upload("ke-hoach-chat.md", NEW_DOC)
    fin = sse({"message": "Tóm tắt và đánh giá tác động tới công tác chứng thực số của đơn vị", "attachments": [uid]})[-1][1]
    assert fin["route"] == "tom_tat" and fin["task"]["kind"] == "tom_tat"
    s = wait_task(fin["task"]["id"], until=("xong", "loi"))
    assert s["status"] == "xong"
    for _ in range(20):
        s = c.get(f"/api/agent/tasks/{s['id']}", headers=H("canbo")).json()
        if (s["artifacts"].get("phan_tich") or {}).get("task_id"):
            break
        time.sleep(1)
    a = c.get(f"/api/agent/tasks/{s['artifacts']['phan_tich']['task_id']}", headers=H("canbo")).json()
    assert a["kind"] == "phan_tich" and "chứng thực số" in a["input"]["yeu_cau"]
    # chỉ tóm tắt → không tự phân tích; người dùng chọn "Không cần"
    uid2 = upload("ke-hoach-chat-2.md", NEW_DOC)
    fin2 = sse({"message": "Tóm tắt văn bản này", "attachments": [uid2]})[-1][1]
    s2 = wait_task(fin2["task"]["id"], until=("xong", "loi"))
    assert not s2["artifacts"].get("phan_tich")
    assert c.post(f"/api/agent/tasks/{s2['id']}/phan-tich/bo-qua", headers=H("canbo")).json()["ok"]
    assert c.get(f"/api/agent/tasks/{s2['id']}", headers=H("canbo")).json()["artifacts"]["phan_tich"]["bo_qua"]


TEMPLATE = """CƠ QUAN A
BÁO CÁO
Kết quả công tác tuần 46/2026

I. TÌNH HÌNH CHUNG
(Nêu khái quát tình hình trong tuần)

II. KẾT QUẢ THỰC HIỆN
1. Xử lý sự cố
(Số sự cố, kết quả xử lý của từng đơn vị)
2. Cấp phát thiết bị

III. KIẾN NGHỊ

Nơi nhận:
- Lãnh đạo Cục;
- Lưu: VT.
"""


def test_synthesis_with_user_template_sections_and_numbers():
    """Tổng hợp theo mẫu người dùng tải lên: giữ phần đầu, phần cuối, đề mục của mẫu; ý xếp vào mục lá; số liệu do
    chương trình tính; ý, số liệu bịa và mã mục lạ bị loại."""
    u1 = upload("bc-dv1.md", "# Báo cáo tuần Đơn vị 1\n\nTrong tuần xử lý 5 sự cố tại các phòng nghiệp vụ, cấp phát 12 thiết bị cho cán bộ mới.\n")
    u2 = upload("bc-dv2.md", "# Báo cáo tuần Đơn vị 2\n\nTrong tuần xử lý 3 sự cố mạng nội bộ, cấp phát 4 thiết bị lưu khóa bí mật.\n")
    m = upload("mau-bao-cao-tuan.md", TEMPLATE)
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "tong_hop", "title": "Báo cáo tổng hợp tuần 46",
               "input": {"upload_ids": [u1, u2], "mau_upload_id": m, "yeu_cau": "nêu rõ từng đơn vị"}}).json()
    assert "path" not in str(t)
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    a, r = t["artifacts"], t["result"]
    assert a["mau"] == "mau-bao-cao-tuan.md" and "path" not in str(t["input"])
    titles = [x["tieu_de"] for x in a["bo_cuc"]]
    assert titles == ["I. TÌNH HÌNH CHUNG", "II. KẾT QUẢ THỰC HIỆN", "1. Xử lý sự cố", "2. Cấp phát thiết bị", "III. KIẾN NGHỊ"]
    assert [x["la"] for x in a["bo_cuc"]] == [True, False, True, True, True]
    assert r.startswith("CƠ QUAN A") and "Nơi nhận:" in r and "[S1]" in r and "[S2]" in r
    assert "98765" not in r and "Mã mục không tồn tại" not in r
    tbl = {(x["chi_tieu"], x["don_vi_tinh"]): x["tong"] for x in a["table"]}
    assert tbl[("Số sự cố", "sự cố")] == 8 and tbl[("Số thiết bị", "thiết bị")] == 16
    assert any("123456" in w for w in t["warnings"]) and any("98765" in w for w in t["warnings"])


def test_folder_batch_upload_marks_drafts_and_approves(tmp_path):
    """Kho dữ liệu – nạp cả thư mục từ giao diện: lô, metadata thư mục, bản nháp trong cùng thư mục, tệp trùng bỏ qua,
    duyệt cả lô (cán bộ kiểm duyệt); lọc danh mục theo nhóm."""
    tag = str(int(time.time()) + 13)
    body = ["CƠ QUAN A", f"Số: {tag[-3:]}/CYA-KT", "V/v đề nghị cấp bổ sung thiết bị lưu khóa bí mật",
            "Kính gửi: Ban Cơ yếu Chính phủ",
            f"Cơ quan A đề nghị cấp bổ sung thiết bị lưu khóa bí mật cho cán bộ mới (mã lô {tag}); đồng thời đề nghị "
            "hướng dẫn quy trình bàn giao, thu hồi thiết bị khi cán bộ chuyển công tác, bảo đảm an toàn khóa bí mật."]
    files = {}
    for name, extra in (("CV de nghi.docx", ["Trân trọng."]), ("CV de nghi - ban nhap.docx", [])):
        p = tmp_path / name
        _docx(p, body + extra, ["Nơi nhận:", "- Như trên;", "- Lưu: VT."])
        files[name] = p.read_bytes()
    lo = c.post("/api/ingest/batches", headers=H("kiemduyet1"), json={"ten": "Kho thu", "nhom": "van_ban_di", "duyet": True}).json()
    assert lo["options"]["duyet"] is True
    for name, data in files.items():
        them = {"lo": lo["id"], "co_quan_lien_quan": "Ban Co yeu", "chu_de": "Thiet bi", "thu_muc": "Ban Co yeu/Thiet bi",
                "ten_tep": name, "ngay_sua_tep": "2026-12-01T00:00:00Z", "_chi_quy_tac": True}
        r = c.post("/api/ingest/jobs", headers=H("kiemduyet1"), files={"file": (name, data)},
                   data={"do_mat": "0", "don_vi": "chung", "nhom": "van_ban_di", "them": json.dumps(them)})
        assert r.status_code == 200, r.text
    dup = c.post("/api/ingest/jobs", headers=H("kiemduyet1"), files={"file": ("trung.docx", files["CV de nghi.docx"])},
                 data={"do_mat": "0", "nhom": "van_ban_di", "them": json.dumps({"lo": lo["id"]})}).json()
    assert dup["status"] == "bo_qua"
    assert c.post(f"/api/ingest/batches/{lo['id']}/xong", headers=H("kiemduyet1"),
                  json={"bo_qua": [{"tep": "Thumbs.db", "ly_do": "tệp tạm"}]}).json()["status"] == "dang_xu_ly"
    assert c.post(f"/api/ingest/batches/{lo['id']}/xong", headers=H("kiemduyet1"), json={}).status_code == 409
    b = None
    for _ in range(180):
        b = c.get(f"/api/ingest/batches/{lo['id']}", headers=H("kiemduyet1")).json()
        if b["status"] in ("xong", "loi"):
            break
        time.sleep(1)
    assert b["status"] == "xong", b
    assert b["stats"]["ban_nhap"] == 1 and b["so_tep"] == 2 and b["bo_qua"][0]["tep"] == "Thumbs.db"
    rows = {r["tep"]: r for r in b["rows"]}
    assert rows["Ban Co yeu/Thiet bi/CV de nghi - ban nhap.docx"]["ban_nhap"] is True
    assert rows["Ban Co yeu/Thiet bi/CV de nghi.docx"]["trang_thai"] == "da_duyet"
    assert c.get(f"/api/ingest/batches/{lo['id']}", headers=H("canbo")).status_code == 404
    docs = c.get("/api/ingest/documents", headers=H("kiemduyet1"), params={"nhom": "van_ban_di"}).json()
    assert rows["Ban Co yeu/Thiet bi/CV de nghi.docx"]["doc_id"] in {d["doc_id"] for d in docs}
    assert all(d["nhom"] == "van_ban_di" for d in docs)
    other = c.get("/api/ingest/documents", headers=H("kiemduyet1"), params={"nhom": "khac"}).json()
    assert all(d["nhom"] != "van_ban_di" for d in other)
    csv_txt = c.get(f"/api/ingest/batches/{lo['id']}/csv", headers=H("kiemduyet1")).text
    assert "ban_nhap" in csv_txt and "Thumbs.db" in csv_txt
    # cán bộ thường: không duyệt cả lô được (văn bản chờ kiểm duyệt)
    assert c.post("/api/ingest/batches", headers=H("canbo"), json={"nhom": "van_ban_di", "duyet": True}).json()["options"]["duyet"] is False


def test_multi_document_summary_and_comparison():
    """1.6.0: nhiều tệp + "so sánh" → tóm tắt từng văn bản rồi so sánh; nhãn lạ, ý chỉ một văn bản bị loại; số bịa đánh dấu."""
    u1 = upload("kh-a.md", NEW_DOC)
    u2 = upload("kh-b.md", NEW_DOC.replace("2027", "2028"))
    fin = sse({"message": "So sánh hai kế hoạch này", "attachments": [u1, u2]})[-1][1]
    assert fin["route"] == "tom_tat_nhieu" and fin["task"]["kind"] == "tom_tat_nhieu"
    t = wait_task(fin["task"]["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    md, a = t["result"], t["artifacts"]
    for h in ("## I. Các văn bản", "## II. Tóm tắt từng văn bản", "### [S1]", "### [S2]", "## III. Điểm giống nhau",
              "## IV. Điểm khác nhau", "| Khía cạnh | [S1] | [S2] |", "## V. Nhận xét chung"):
        assert h in md, h
    assert [g["noi_dung"] for g in a["so_sanh"]["giong"]] == ["Cùng đề cập công tác chứng thư số"]
    assert "Thời hạn của S1" in md and "777777 thiết bị *(số liệu cần đối chiếu)*" in md
    assert any("Đã loại 2 ý so sánh" in w for w in t["warnings"])
    assert c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "tom_tat_nhieu", "input": {"upload_ids": [u1]}}).status_code == 400


CV_DEN = """BỘ TƯ PHÁP
Số: 45/BTP-VP
V/v đề nghị cung cấp số liệu thiết bị lưu khóa bí mật

Kính gửi: Ban Cơ yếu Đơn vị A

Để tổng hợp báo cáo, Bộ Tư pháp đề nghị Quý cơ quan cung cấp số liệu thiết bị lưu khóa bí mật đã cấp phát, thu hồi
trong năm 2026 và đề xuất nhu cầu năm 2027, gửi về Bộ Tư pháp trước ngày 30/12/2026.
"""


def test_cong_van_gui_di_from_uploaded_letter_only():
    """1.6.0 – Xử lý công văn, hình thức gửi đi theo chủ đề: chỉ nạp văn bản cần xử lý; chủ đề, nơi nhận rút ra từ văn bản."""
    uid = upload("cv-den-btp.md", CV_DEN)
    ref = upload("tai-lieu-tham-khao.md", "# Số liệu thiết bị\n\nNăm 2026 đơn vị cấp phát 120 thiết bị lưu khóa bí mật.\n")
    assert c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "che_do": "tra_loi"}}).status_code == 400
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "che_do": "tra_loi", "chinh_ids": [uid], "ref_upload_ids": [ref], "auto_confirm": True}}).json()
    assert "path" not in str(t)
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    md, a = t["result"], t["artifacts"]
    assert "V/v " in md and "cung cấp số liệu thiết bị lưu khóa" in md
    for h in ("1. Căn cứ, tình hình", "2. Nội dung", "3. Đề nghị, kiến nghị"):
        assert h in md, h
    assert "văn bản cần xử lý" in a["ban_can_cu"] and t["title"].startswith("Công văn:")
    assert any(s["title"] for s in a["sources"] if s.get("chinh"))


def test_gop_y_multiple_drafts_and_reference():
    """1.6.0 – tham gia ý kiến nhiều dự thảo trong một công văn; công văn đề nghị tự nhận; tài liệu tham khảo thêm."""
    import pathlib
    fx = (pathlib.Path(__file__).parent / "fixtures" / "du-thao-gop-y.md").read_text(encoding="utf-8")
    d1 = upload("du-thao-nghi-dinh.md", fx)
    d2 = upload("du-thao-thong-tu.md", fx.replace("NGHỊ ĐỊNH", "THÔNG TƯ", 1))
    cv = upload("cv-de-nghi.md", "BỘ TƯ PHÁP\nSố: 12/CV-BTP\nV/v lấy ý kiến dự án Nghị định\n\nKính gửi: Đơn vị A\n\n"
                                 "Bộ Tư pháp đề nghị Quý cơ quan tham gia ý kiến đối với các văn bản gửi kèm.\n")
    ref = upload("tham-khao.md", "# Ghi chú\n\nHệ thống thông tin cơ yếu do Ban Cơ yếu Chính phủ quản lý, kiểm tra.\n")
    t = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "soan_thao", "input": {
        "mau": "soan-cong-van-gop-y", "che_do": "gop_y", "upload_ids": [d1, cv, d2], "ref_upload_ids": [ref],
        "auto_confirm": True}}).json()
    t = wait_task(t["id"], until=("xong", "loi"))
    assert t["status"] == "xong", t
    md = t["result"]
    assert "Công văn số 12/CV-BTP" in md and "*a) Đối với" in md and "*b) Đối với" in md
    assert {m.get("vb") for m in t["artifacts"]["muc"]} == {0, 1}
    assert "Phụ lục" not in md
