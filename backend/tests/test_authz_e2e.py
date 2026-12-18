"""Kiểm thử tích hợp 1.6.0: phân quyền theo phòng ban, vai trò (chức năng, phạm vi dữ liệu, cấp độ mật); kho Mật lưu riêng.

Chạy sau tests/run_stack.py:  python -m pytest -q tests/test_authz_e2e.py
"""
import time

from tests.test_e2e import H, c, seeded, wait_job  # noqa: F401


def _tag() -> str:
    return str(int(time.time() * 1000))[-8:]


def test_accounts_departments_roles_scope_and_lock():
    t = _tag()
    adm = H("quantri")  # tài khoản thử nghiệm kiểu cũ (vai trò admin) – quyền mặc định gồm quản lý tài khoản
    assert c.get("/api/admin/tai-khoan", headers=H("canbo")).status_code == 403
    meta = c.get("/api/admin/quyen", headers=adm).json()
    assert "kho_mat" in meta["quyen"] and "tham_muu" in meta["danh_muc"]
    # phòng ban: cây trực thuộc; chặn vòng lặp
    assert c.post("/api/admin/phong-ban", headers=adm, json={"ma": f"ban-{t}", "ten": "Ban thử"}).status_code == 200
    assert c.post("/api/admin/phong-ban", headers=adm, json={"ma": f"pkt-{t}", "ten": "Phòng KT", "ma_cha": f"ban-{t}"}).status_code == 200
    assert c.post("/api/admin/phong-ban", headers=adm, json={"ma": f"ban-{t}", "ten": "Ban thử", "ma_cha": f"pkt-{t}"}).status_code == 422
    # vai trò: chỉ trò chuyện + xem kho, chỉ danh mục tài liệu tham khảo; không nạp, không tác vụ
    r = c.post("/api/admin/vai-tro", headers=adm, json={"ma": f"chi_xem_{t}", "ten": "Chỉ xem", "quyen": ["tro_chuyen", "du_lieu_xem"],
                                                        "pham_vi": "phong_ban", "danh_muc": ["tham_khao"]})
    assert r.status_code == 200, r.text
    assert c.post("/api/admin/vai-tro", headers=adm, json={"ma": f"x_{t}", "ten": "Sai", "quyen": ["bay"]}).status_code == 422
    u = f"cb{t}"
    r = c.post("/api/admin/tai-khoan", headers=adm, json={"username": u, "ho_ten": "Cán bộ thử", "phong_ban": f"pkt-{t}",
                                                         "vai_tro": [f"chi_xem_{t}"], "cap_do": 1})
    assert r.status_code == 200, r.text
    assert c.post("/api/admin/tai-khoan", headers=adm, json={"username": u, "ho_ten": "Trùng"}).status_code == 409
    me = c.get("/api/me", headers=H(u)).json()
    assert set(me["perms"]) == {"tro_chuyen", "du_lieu_xem"} and me["cats"] == ["tham_khao"]
    assert me["units"] == [f"pkt-{t}"] and me["clearance"] == 0  # không có quyền kho Mật → cấp độ hiệu lực 0
    assert me["roles"] == ["user"]
    # chức năng ngoài quyền bị chặn
    assert c.post("/api/agent/tasks", headers=H(u), json={"kind": "tom_tat", "input": {"text": "x" * 100}}).status_code == 403
    assert c.post("/api/ingest/jobs", headers=H(u), files={"file": ("a.md", b"# A\n\nnoi dung")}).status_code == 403
    assert c.get("/api/agent/quality/summary", headers=H(u)).status_code == 403
    # phạm vi danh mục: không xem văn bản chuẩn, kho tham mưu
    assert c.get("/api/exact/catalog", headers=H(u)).status_code == 403
    docs = c.get("/api/ingest/documents", headers=H(u)).json()
    assert all(d["track"] != "B" and d["nhom"] != "van_ban_di" for d in docs)
    hits = c.post("/api/search/search", headers=H(u), json={"query": "quy định thu hồi thiết bị", "top_k": 10}).json()["results"]
    assert all(h.get("nguon") != "B" and h.get("nhom") != "van_ban_di" for h in hits)
    # mở rộng vai trò: phạm vi phòng ban trực thuộc
    c.post("/api/admin/phong-ban", headers=adm, json={"ma": f"to-{t}", "ten": "Tổ 1", "ma_cha": f"pkt-{t}"}).raise_for_status()
    c.put(f"/api/admin/tai-khoan/{u}", headers=adm, json={"vai_tro": [f"chi_xem_{t}", "kiem_duyet"]}).raise_for_status()
    time.sleep(16)  # bộ đệm hồ sơ quyền ở gateway (15 giây)
    me = c.get("/api/me", headers=H(u)).json()
    assert "du_lieu_duyet" in me["perms"] and "reviewer" in me["roles"] and set(me["units"]) == {f"pkt-{t}", f"to-{t}"}
    assert me["cats"] == []  # vai trò kiem_duyet xem mọi danh mục → hợp lại không giới hạn
    # an toàn: không tự khóa, không tự xóa; khóa tài khoản → chặn đăng nhập
    assert c.post("/api/admin/tai-khoan/quantri/khoa", headers=adm).status_code in (404, 409)
    c.post(f"/api/admin/tai-khoan/{u}/khoa", headers=adm).raise_for_status()
    time.sleep(16)
    assert c.get("/api/me", headers=H(u)).status_code == 403
    c.post(f"/api/admin/tai-khoan/{u}/khoa?mo=true", headers=adm).raise_for_status()
    # phòng ban còn tài khoản, vai trò đang dùng: không xóa được
    assert c.delete(f"/api/admin/phong-ban/pkt-{t}", headers=adm).status_code == 409
    assert c.delete(f"/api/admin/vai-tro/chi_xem_{t}", headers=adm).status_code == 409
    assert c.delete("/api/admin/vai-tro/quan_tri", headers=adm).status_code == 409
    c.delete(f"/api/admin/tai-khoan/{u}", headers=adm).raise_for_status()


def test_secret_store_separate_and_restricted():
    t = _tag()
    md = f"# Báo cáo mật thử nghiệm {t}\n\nNội dung mật về phương án bảo vệ hệ thống thông tin cơ yếu mã {t}.\n".encode()
    # cán bộ không có cấp độ Mật: không nạp được tài liệu Mật
    assert c.post("/api/ingest/jobs", headers=H("canbo"), files={"file": ("m.md", md)}, data={"do_mat": "1"}).status_code == 403
    r = c.post("/api/ingest/jobs", headers=H("kiemduyet1"), files={"file": (f"mat-{t}.md", md)},
               data={"do_mat": "1", "don_vi": "chung"}).json()
    j = wait_job(r["id"])
    assert j["status"] == "cho_duyet" and j["meta"]["do_mat"] == 1
    assert c.get(f"/api/ingest/jobs/{r['id']}", headers=H("canbo")).status_code == 404
    assert r["id"] not in {x["id"] for x in c.get("/api/ingest/jobs", headers=H("canbo")).json()}
    # kho Mật không vào kho Git văn bản chuẩn
    assert c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet1"), json={"track": "B"}).status_code == 422
    c.post(f"/api/ingest/jobs/{r['id']}/approve", headers=H("kiemduyet1"), json={"track": "A"}).raise_for_status()
    j = wait_job(r["id"])
    assert j["status"] == "da_duyet", j
    q = {"query": f"phương án bảo vệ hệ thống thông tin cơ yếu mã {t}", "top_k": 5, "rerank": False}
    found = c.post("/api/search/search", headers=H("kiemduyet1"), json=q).json()["results"]
    assert any(h["doc_id"] == j["doc_id"] and h["_col"].endswith("_mat") for h in found)
    assert all(h["doc_id"] != j["doc_id"] for h in c.post("/api/search/search", headers=H("canbo"), json=q).json()["results"])
    mats = {d["doc_id"] for d in c.get("/api/ingest/documents", headers=H("kiemduyet1"), params={"mat": 1}).json()}
    assert j["doc_id"] in mats
    assert j["doc_id"] not in {d["doc_id"] for d in c.get("/api/ingest/documents", headers=H("kiemduyet1"), params={"mat": 0}).json()}
    assert c.get(f"/api/ingest/documents/{j['doc_id']}/markdown", headers=H("canbo")).status_code == 404
    assert "bảo vệ hệ thống" in c.get(f"/api/ingest/documents/{j['doc_id']}/markdown", headers=H("kiemduyet1")).text
    st = c.get("/api/search/stats", headers=H("kiemduyet1")).json()
    assert st["kho_mat"]["points"] >= 1
