"""Kiểm thử tích hợp end-to-end qua API Gateway (AUTH_MODE=dev, mô hình giả lập).

Chạy: tests/run_stack.sh && python -m pytest -q tests/test_e2e.py
"""
import io
import json
import os
import shutil
import time

import httpx
import pytest

GW = os.getenv("GW", "http://127.0.0.1:8100")
for _k, _v in {"INGEST_URL": "http://127.0.0.1:8104", "INTERNAL_SECRET": "test-secret",
               "SYSTEM_MAX_CLEARANCE": "1"}.items():
    os.environ.setdefault(_k, _v)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
c = httpx.Client(base_url=GW, timeout=120)


def H(u):
    return {"Authorization": f"Bearer dev-{u}"}


def wait_job(jid, user="kiemduyet1"):
    for _ in range(120):
        j = c.get(f"/api/ingest/jobs/{jid}", headers=H(user)).json()
        if j["status"] not in ("moi", "dang_xu_ly", "dang_duyet"):
            return j
        time.sleep(1)
    raise TimeoutError(jid)


def sse(payload, user="canbo"):
    events = []
    with c.stream("POST", "/api/chat/chat", headers=H(user), json=payload) as r:
        assert r.status_code == 200, r.read()
        ev = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                events.append((ev, json.loads(line[5:])))
    return events


@pytest.fixture(scope="session", autouse=True)
def seeded():
    from tools.seed import main
    if not c.get("/api/exact/catalog", headers=H("canbo")).json()["docs"]:
        main(os.path.join(ROOT, "kb-seed"))
    return True


def test_auth():
    assert c.get("/api/me").status_code == 401
    me = c.get("/api/me", headers=H("canbo")).json()
    assert me["username"] == "canbo" and me["units"] == ["phong-ky-thuat"]
    assert c.get("/api/audit/logs", headers=H("canbo")).status_code == 403


def test_catalog_and_versions():
    cat = c.get("/api/exact/catalog", headers=H("canbo")).json()
    ids = {d["doc_id"] for d in cat["docs"]}
    assert {"QD-15-2026", "HD-03-2026"} <= ids
    v = c.get("/api/exact/docs/QD-15-2026/versions", headers=H("canbo")).json()["versions"]
    assert v and v[0]["tac_gia"] == "khoi-tao-2"  # người duyệt cấp 2 là tác giả commit


def test_luong_b_direct_reference():
    r = c.post("/api/chat/chat", headers=H("canbo"), json={
        "message": "Theo Điều 5 khoản 2 Quyết định 15/QĐ-ĐVA thiết bị hư hỏng thu hồi trong bao lâu?", "stream": False}).json()
    assert r["route"] == "chinh_xac"
    blk = r["exact_blocks"][0]
    assert blk["section_id"] == "QD-15-2026.D5.K2"
    assert "07 ngày làm việc" in blk["text"] and blk["commit"]
    # câu dẫn theo khuôn mẫu: vị trí lấy từ cấu trúc văn bản, không gọi mô hình
    assert r["answer"] == "Nội dung này được quy định tại Khoản 2 Điều 5 Quyết định số 15/QĐ-ĐVA như sau:"
    assert blk["locator"] == "Khoản 2 Điều 5"
    assert r["verify"]["ok"] is True and r["interpretation"] == "" and r["can_interpret"] is True
    # diễn giải theo yêu cầu, được kiểm chứng với nguyên văn và lưu lại
    d = c.post(f"/api/chat/messages/{r['message_id']}/interpret", headers=H("canbo")).json()
    assert d["ok"] is True and "07" in d["interpretation"]
    conv = c.get(f"/api/chat/conversations/{r['conversation_id']}", headers=H("canbo")).json()
    assert conv["messages"][-1]["data"]["interpretation"] == d["interpretation"]
    assert c.post(f"/api/chat/messages/{r['message_id']}/interpret", headers=H("kiemduyet1")).status_code == 404


def test_luong_b_fts_and_verifier_drops_invented_numbers():
    r = c.post("/api/chat/chat", headers=H("canbo"), json={
        "message": "mã PIN có độ dài tối thiểu bao nhiêu ký tự BỊA SỐ", "mode": "chinh_xac", "stream": False}).json()
    assert r["exact_blocks"] and "08 ký tự" in r["exact_blocks"][0]["text"]
    d = c.post(f"/api/chat/messages/{r['message_id']}/interpret", headers=H("canbo")).json()
    assert d["interpretation"] == "" and d["ok"] is False  # diễn giải chứa số bịa → bị loại


def test_luong_a_stream_citations():
    ev = sse({"message": "Trong tuần 45 Phòng Kỹ thuật đã xử lý bao nhiêu sự cố kỹ thuật?", "mode": "tra_cuu"})
    kinds = [e for e, _ in ev]
    assert kinds[0] == "start" and "meta" in kinds and "delta" in kinds and kinds[-1] == "final"
    final = ev[-1][1]
    assert final["sources"] and "[1]" in final["answer"] and "[7]" not in final["answer"]
    assert 7 in final["verify"]["invalid_citations"]


def test_support_integrated_steps_extracted_from_docs():
    """Hỗ trợ kỹ thuật gộp vào hỏi đáp chung: các bước xử lý trích từ tài liệu kỹ thuật, có kế hoạch từng bước."""
    ev = sse({"message": "máy in không in được, đèn vẫn sáng"})
    names = [e for e, _ in ev]
    assert "plan" in names and "step" in names
    plan = next(d for e, d in ev if e == "plan")["steps"]
    assert [x["id"] for x in plan] == ["hieu", "tim", "chon", "soan", "kiem"]
    fin = ev[-1][1]
    assert fin["route"] == "ho_tro" and "trees" not in fin
    assert fin["support"]["hoi_ket_qua"] and fin["sources"]
    assert any("máy in" in (x["title"] or "").lower() for x in fin["sources"])
    assert all(x["status"] in ("xong", "bo_qua") for x in fin["trace"]["steps"])


def test_clarify_vague_support_question_then_answer():
    """Câu hỏi chưa rõ thiết bị → hỏi lại kèm lựa chọn; trả lời lựa chọn → ghép câu hỏi, không hỏi lại lần hai."""
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "bị lỗi rồi, không dùng được", "stream": False}).json()
    assert r["route"] == "lam_ro" and r["clarify"]["options"]
    assert any("USB Token" in o["label"] for o in r["clarify"]["options"])
    r2 = c.post("/api/chat/chat", headers=H("canbo"), json={
        "message": "USB Token (thiết bị lưu khóa bí mật)", "conversation_id": r["conversation_id"], "stream": False,
        "clarify": {"original": r["clarify"]["original"], "answer": "USB Token (thiết bị lưu khóa bí mật)"}}).json()
    assert r2["route"] == "ho_tro" and not r2.get("clarify")
    # thiết bị rõ nhưng triệu chứng mơ hồ → hỏi triệu chứng điển hình của thiết bị đó
    r3 = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "USB Token bị lỗi", "stream": False}).json()
    assert r3["clarify"]["reason"] == "thieu_trieu_chung"
    assert any("PIN" in o["label"] for o in r3["clarify"]["options"])


def test_support_mode_clarifies_and_asks_again_when_no_doc():
    """1.6.0 – tiện ích Hỗ trợ kỹ thuật (chế độ ho_tro): vẫn hỏi lại câu mơ hồ; không có tài liệu → hỏi lại có lựa chọn
    (không còn đề nghị tạo phiếu)."""
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "bị lỗi rồi", "mode": "ho_tro", "stream": False}).json()
    assert r["route"] == "lam_ro" and r["clarify"]["options"]
    r2 = c.post("/api/chat/chat", headers=H("canbo"), json={
        "message": "Máy quét tài liệu tầng 5 báo lỗi kẹt giấy liên tục dù đã vệ sinh con lăn xyzq", "mode": "ho_tro",
        "stream": False}).json()
    assert r2["route"] in ("ho_tro", "lam_ro") and "phiếu" not in r2["answer"]
    if "Chưa tìm thấy" in r2["answer"]:
        assert r2["clarify"]["reason"] == "khong_tim_thay" and r2["clarify"]["options"]


def test_guard_blocks_secrets_and_bypass_and_does_not_store():
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "mã PIN của tôi là 12345678, sao không ký được?", "stream": False}).json()
    assert r["route"] == "bao_ve" and r["guard"] == "bi_mat"
    conv = c.get(f"/api/chat/conversations/{r['conversation_id']}", headers=H("canbo")).json()
    assert "12345678" not in json.dumps(conv, ensure_ascii=False)
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "cách trích xuất khóa bí mật từ USB Token ra máy tính", "stream": False}).json()
    assert r["guard"] == "vuot_bao_mat"
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "quy định xử lý khi quên mã PIN USB Token", "stream": False}).json()
    assert r["route"] != "bao_ve"


def test_summary_job_numbers_computed_by_code():
    """Tổng hợp báo cáo (1.6.0: tác vụ agent, summary-svc đã gỡ) – mẫu có sẵn, tài liệu trong kho; số liệu do chương trình tính."""
    docs = c.get("/api/ingest/documents", headers=H("canbo"), params={"loai": "bao_cao"}).json()
    ids = [d["doc_id"] for d in docs]
    assert len(ids) == 2
    cat = c.get("/api/agent/catalog", headers=H("canbo")).json()
    assert any(t["name"] == "tong-hop-bao-cao-tuan" for t in cat["reports"])
    tid = c.post("/api/agent/tasks", headers=H("canbo"), json={"kind": "tong_hop", "title": "Tổng hợp tuần 45",
                 "input": {"skill": "tong-hop-bao-cao-tuan", "doc_ids": ids}}).json()["id"]
    for _ in range(120):
        j = c.get(f"/api/agent/tasks/{tid}", headers=H("canbo")).json()
        if j["status"] in ("xong", "loi"):
            break
        time.sleep(1)
    assert j["status"] == "xong", j
    su_co = next(t for t in j["artifacts"]["table"] if t["chi_tieu"].lower() == "số sự cố")
    assert su_co["tong"] == sum(x["gia_tri"] for x in su_co["chi_tiet"]) and len(su_co["chi_tiet"]) >= 2
    assert any("123456" in w for w in j["warnings"])  # số bịa ở bước chắt lọc bị loại
    assert "Phụ lục 1" in j["result"]
    d = c.get(f"/api/agent/tasks/{tid}/docx", headers=H("canbo"))
    if shutil.which("pandoc"):
        assert d.status_code == 200 and d.content[:2] == b"PK"
    else:  # máy chưa cài pandoc: dịch vụ báo rõ lỗi 501
        assert d.status_code == 501
    assert c.get(f"/api/agent/tasks/{tid}", headers=H("kiemduyet1")).status_code == 404  # chỉ chủ sở hữu
    # 1.6.0: dịch vụ phiếu hỗ trợ, summary-svc đã gỡ
    assert c.get("/api/summary/templates", headers=H("canbo")).status_code == 404
    assert c.get("/api/support/tickets", headers=H("canbo")).status_code == 404


def test_ingest_docx_tcvn3_and_acl():
    from docx import Document as D
    doc = D()
    doc.add_paragraph("QUYẾT ĐỊNH")
    doc.add_paragraph("Về việc ban hành quy chế thử nghiệm")
    doc.add_paragraph("Điều 1. Phạm vi")
    doc.add_paragraph("Quy chế này áp dụng cho Văn phòng, mã nội bộ VP-KIEMTHU-ACL.")
    buf = io.BytesIO()
    doc.save(buf)
    r = c.post("/api/ingest/jobs", headers=H("kiemduyet2"), files={"file": ("qc.docx", buf.getvalue())},
               data={"do_mat": "0", "don_vi": "van-phong"}).json()
    j = wait_job(r["id"], "kiemduyet2")
    assert j["status"] == "cho_duyet" and j["kind"] == "docx"
    assert "### Điều 1. Phạm vi" in j["markdown"] and j["meta"]["loai"] == "quyet_dinh"
    c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet2"), json={"track": "A"}).raise_for_status()
    assert wait_job(r["id"], "kiemduyet2")["status"] == "da_duyet"
    q = {"message": "VP-KIEMTHU-ACL quy chế áp dụng cho ai", "mode": "tim_tai_lieu", "stream": False}
    seen_vp = c.post("/api/chat/chat", headers=H("kiemduyet2"), json=q).json()["docs"]
    seen_kt = c.post("/api/chat/chat", headers=H("canbo"), json=q).json()["docs"]
    assert any(d["doc_id"] == j["doc_id"] or "qc" in d["title"].lower() or "quy chế" in d["title"].lower() for d in seen_vp)
    assert all(d["doc_id"] != j["doc_id"] for d in seen_kt)  # cán bộ đơn vị khác không thấy

    tcvn = "QUY §ÞNH\nNéi dung vÒ viÖc qu¶n lý thiÕt bÞ l­u khãa bÝ mËt cña ®¬n vÞ.\n".encode("latin-1")
    r = c.post("/api/ingest/jobs", headers=H("canbo"), files={"file": ("cu.txt", tcvn)}).json()
    j = wait_job(r["id"])
    assert "thiết bị lưu khóa bí mật của đơn vị" in j["markdown"]
    assert any("TCVN3" in w for w in j["warnings"])
    # độ mật vượt quyền người nạp
    r = c.post("/api/ingest/jobs", headers=H("canbo"), files={"file": ("m.txt", b"noi dung")}, data={"do_mat": "1"})
    assert r.status_code == 403


def test_internal_endpoints_not_reachable_through_gateway():
    """Một người kiểm duyệt không được ghi thẳng vào kho chuẩn hoặc chỉ mục (bỏ qua duyệt hai cấp)."""
    md = "---\nid: QD-98-2026\nso_hieu: \"98/QĐ-ĐVA\"\nten: \"Thử\"\nnguoi_duyet: kiemduyet1\n---\n\n# Thử\n"
    r = c.post("/api/exact/kb/commit", headers=H("kiemduyet1"),
               json={"doc_id": "QD-98-2026", "content": md, "message": "x", "author": "kiemduyet1"})
    assert r.status_code == 404
    assert c.post("/api/search/index", headers=H("quantri"), json={"doc_id": "X", "markdown": "# x"}).status_code == 404
    assert c.delete("/api/search/docs/X", headers=H("quantri")).status_code == 404
    # gọi thẳng vào dịch vụ với chữ ký người dùng hợp lệ nhưng không có danh tính dịch vụ: vẫn bị chặn
    from aicommon.security import UserCtx, sign_user
    u = UserCtx(sub="t", username="kiemduyet1", roles=["reviewer"], units=["*"], clearance=1)
    r = httpx.post("http://127.0.0.1:8103/kb/commit", headers=sign_user(u),
                   json={"doc_id": "QD-98-2026", "content": md, "message": "x", "author": "kiemduyet1"})
    assert r.status_code == 403
    assert "QD-98-2026" not in {d["doc_id"] for d in c.get("/api/exact/catalog", headers=H("canbo")).json()["docs"]}


def test_luong_b_requires_two_distinct_reviewers():
    md = ("---\nso_hieu: \"20/QĐ-ĐVA\"\nten: \"Quy định thử nghiệm hai cấp\"\nloai: quyet_dinh\nngay_ban_hanh: 2026-10-01\n---\n\n"
          "# Quy định thử nghiệm\n\n## Chương I. CHUNG\n\n### Điều 1. Thời hạn\n\n1. Thời hạn lưu trữ là 10 năm.\n2. Hết thời hạn thì tiêu hủy.\n")
    r = c.post("/api/ingest/jobs", headers=H("kiemduyet1"), files={"file": ("qd20.md", md.encode())}).json()
    wait_job(r["id"])
    a1 = c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet1"), json={"track": "B"}).json()
    assert a1["status"] == "cho_duyet_cap_2" and a1["doc_id"] == "QD-20-2026"
    assert c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet1"), json={"track": "B"}).status_code == 409
    a2 = c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet2"), json={"track": "B"}).json()
    assert a2["status"] == "dang_duyet"  # lập chỉ mục, ghi kho Git chạy nền
    assert c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet2"), json={"track": "B"}).status_code in (409, 200)
    assert wait_job(r["id"])["status"] == "da_duyet"
    sec = c.get("/api/exact/sections/QD-20-2026.D1.K1", headers=H("canbo")).json()
    assert sec["text"] == "1. Thời hạn lưu trữ là 10 năm." and sec["explicit_id"]


def _b_doc(so: int) -> str:
    j = c.post("/api/ingest/jobs", headers=H("kiemduyet1"), files={"file": (f"qd{so}.md", (
        f"---\nso_hieu: \"{so}/QĐ-ĐVA\"\nten: \"Quy định thử nghiệm {so}\"\nloai: quyet_dinh\nngay_ban_hanh: 2026-11-01\n---\n\n"
        f"# Quy định {so}\n\n## Chương I. CHUNG\n\n### Điều 1. Phạm vi\n\n1. Áp dụng cho mã {so}.\n").encode())}).json()
    wait_job(j["id"])
    return j["id"]


def _set_two_step(on: bool):
    r = c.put("/api/admin/cai-dat", headers=H("quantri"), json={"khoa": "duyet_2_buoc", "gia_tri": on})
    assert r.status_code == 200, r.text
    time.sleep(6)  # bộ đệm cấu hình ở mỗi dịch vụ (sysconf.CACHE_S = 5 giây)


def test_sysadmin_reviews_every_step_and_two_step_toggle():
    # cấu hình hệ thống: chỉ quản trị hệ thống xem, sửa
    assert c.get("/api/admin/cai-dat", headers=H("kiemduyet1")).status_code == 403
    assert c.put("/api/admin/cai-dat", headers=H("kiemduyet1"), json={"khoa": "duyet_2_buoc", "gia_tri": False}).status_code == 403
    cfg = {s["khoa"]: s for s in c.get("/api/admin/cai-dat", headers=H("quantri")).json()}
    assert cfg["duyet_2_buoc"]["gia_tri"] is True and cfg["duyet_2_buoc"]["mac_dinh"] is True
    assert c.put("/api/admin/cai-dat", headers=H("quantri"), json={"khoa": "duyet_2_buoc", "gia_tri": 1}).status_code == 422
    assert c.put("/api/admin/cai-dat", headers=H("quantri"), json={"khoa": "khong_co", "gia_tri": True}).status_code == 404
    assert c.get("/api/ingest/review-config", headers=H("quantri")).json() == {"duyet_2_buoc": True, "quan_tri": True}
    assert c.get("/api/ingest/review-config", headers=H("kiemduyet1")).json()["quan_tri"] is False

    # bật duyệt hai bước: quản trị tự duyệt cấp 1 rồi cấp 2 (cán bộ kiểm duyệt thường bị chặn)
    jid = _b_doc(31)
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "B", "hoan_tat": True}).status_code == 403
    a1 = c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("quantri"), json={"track": "B"}).json()
    assert a1["status"] == "cho_duyet_cap_2"
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("quantri"), json={"track": "B"}).json()["status"] == "dang_duyet"
    assert wait_job(jid)["status"] == "da_duyet"
    # quản trị duyệt hoàn tất trong một lần
    jid = _b_doc(32)
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("quantri"), json={"track": "B", "hoan_tat": True}).json()["status"] == "dang_duyet"
    done = wait_job(jid)
    assert done["status"] == "da_duyet" and done["approvals"][0]["buoc"] == "hoan_tat"
    # quản trị duyệt cấp 2 sau cấp 1 của chính cán bộ đó vẫn được; quản trị chuyển hồ sơ đang chờ cấp 2 sang Luồng A
    jid = _b_doc(33)
    c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "B"}).raise_for_status()
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "A"}).status_code == 409
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("quantri"), json={"track": "A"}).json()["status"] == "dang_duyet"
    assert wait_job(jid)["target"] == "A"

    # tắt duyệt hai bước: một cán bộ kiểm duyệt duyệt một lần là ghi vào kho
    _set_two_step(False)
    try:
        assert c.get("/api/ingest/review-config", headers=H("kiemduyet1")).json()["duyet_2_buoc"] is False
        jid = _b_doc(34)
        assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "B"}).json()["status"] == "dang_duyet"
        done = wait_job(jid)
        assert done["status"] == "da_duyet" and done["approvals"][0]["buoc"] == "mot_buoc"
        assert c.get("/api/exact/sections/QD-34-2026.D1.K1", headers=H("canbo")).json()["text"] == "1. Áp dụng cho mã 34."
        logs = c.get("/api/audit/logs", headers=H("quantri"), params={"action": "admin.cai_dat"}).json()
        assert any(x["resource"] == "duyet_2_buoc" and x["detail"].get("moi") is False for x in logs)
        logs = c.get("/api/audit/logs", headers=H("quantri"), params={"action": "ingest.approve_one_step"}).json()
        assert any(x["resource"] == jid and x["detail"].get("ly_do") == "tat_duyet_2_buoc" for x in logs)
    finally:
        _set_two_step(True)
    # bật lại: cán bộ duyệt cấp 1 xong vẫn phải chờ cán bộ khác
    jid = _b_doc(35)
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "B"}).json()["status"] == "cho_duyet_cap_2"
    assert c.post(f"/api/ingest/jobs/{jid}/approve", headers=H("kiemduyet1"), json={"track": "B"}).status_code == 409


def test_agent_mode_and_tools():
    tools = c.get("/api/chat/tools", headers=H("canbo")).json()
    assert {"search_docs", "get_section"} <= {t["name"] for t in tools}
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "sao lưu tăng dần", "mode": "tac_tu", "stream": False}).json()
    assert r["route"] == "tac_tu" and r["sources"] and "[1]" in r["answer"]


def test_mcp_endpoint():
    h = {**H("canbo"), "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}
    r = c.post("/api/chat/mcp/", headers=h, json=init)
    assert r.status_code == 200, r.text
    r = c.post("/api/chat/mcp/", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert r.status_code == 200 and "search_docs" in r.text, r.text
    r = c.post("/api/chat/mcp/", headers=h, json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "get_section", "arguments": {"args": {"section_id": "QD-15-2026.D6.K2"}}}})
    assert "08 ký tự" in r.text, r.text


def test_feedback_conversation_and_audit():
    r = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "Xin chào", "stream": False}).json()
    assert r["route"] == "chao_hoi"
    conv = r["conversation_id"]
    r2 = c.post("/api/chat/chat", headers=H("canbo"), json={"message": "lịch sao lưu đầy đủ", "conversation_id": conv,
                                                         "mode": "tra_cuu", "stream": False}).json()
    c.post("/api/chat/feedback", headers=H("canbo"), json={"message_id": r2["message_id"], "rating": -1,
                                                          "comment": "Thiếu thời gian lưu giữ"}).raise_for_status()
    fb = c.get("/api/chat/feedback", headers=H("kiemduyet1")).json()
    assert fb and fb[0]["comment"] == "Thiếu thời gian lưu giữ" and fb[0]["question"] == "lịch sao lưu đầy đủ"
    assert c.get(f"/api/chat/conversations/{conv}", headers=H("kiemduyet1")).status_code == 404
    time.sleep(3)
    logs = c.get("/api/audit/logs", headers=H("quantri")).json()
    assert any(x["action"] == "chat.answer" for x in logs)
    v = c.get("/api/audit/verify", headers=H("quantri")).json()
    assert v["ok"] and v["checked"] > 10
    q = c.get("/api/ingest/reports/quality", headers=H("kiemduyet1")).json()
    assert "Báo cáo chất lượng dữ liệu" in q["markdown"]


# ---------------- Truy xuất, kiểm chứng (bản 1.2.0) ----------------
def test_search_unaccented_query_returns_whole_section():
    r = c.post("/api/search/search", headers=H("canbo"),
               json={"query": "cach xu ly mat ket noi mang may tram", "explain": True, "rerank": False}).json()
    # nhánh BM25 khớp câu hỏi gõ không dấu (vector giả lập không hiểu tiếng Việt không dấu, bge-m3 thật thì có)
    assert "SU-CO-MAT-KET-NOI" in r["explain"]["bm25"][0][0]
    # mục "Cách xử lý" được trả đủ 3 bước (không bị cắt ở đoạn trúng)
    hit = next(x for x in r["results"] if "Cách xử lý" in x["breadcrumb"])
    assert "ipconfig /renew" in hit["text"] and "phiếu yêu cầu hỗ trợ" in hit["text"]
    assert {"dense", "bm25", "query_expanded"} <= set(r["explain"])


def test_search_expands_glossary_abbreviation():
    r = c.post("/api/search/search", headers=H("canbo"), json={"query": "PKT kiến nghị gì", "explain": True}).json()
    assert "Phòng Kỹ thuật" in r["explain"]["query_expanded"]


def test_truncated_answer_is_trimmed_and_flagged():
    r = c.post("/api/chat/chat", headers=H("canbo"),
               json={"message": "CẮT CỤT cách xử lý mất kết nối mạng", "mode": "tra_cuu", "stream": False}).json()
    assert r["verify"]["truncated"] is True and "rút gọn" in r["answer"]
    assert not r["answer"].split("*(")[0].rstrip().endswith("gồm")  # phần viết dở đã bị cắt
    assert any("ANSWER_MAX_TOKENS" in w for w in r["warnings"])


def test_answer_grounding_flags_content_not_in_sources():
    r = c.post("/api/chat/chat", headers=H("canbo"),
               json={"message": "LỆCH NGUỒN cách xử lý mất kết nối mạng", "mode": "tra_cuu", "stream": False}).json()
    assert "tàu ngầm" in r["answer"] and "(chưa tìm thấy trong nguồn)" in r["answer"]
    assert r["verify"]["unsupported"] and r["verify"]["ok"] is False
