"""ingest-svc – thu nhận, kiểm duyệt (có con người tham gia), lưu trữ và lập chỉ mục tài liệu."""
import hashlib
import json
from datetime import date
from pathlib import Path

from fastapi import Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from aicommon import sysconf
from aicommon.app import create_app
from aicommon.audit import emit
from aicommon.config import get_settings
from aicommon.db import init_db, session, utcnow
from aicommon.internal import ServiceError, SyncSvc, as_http
from aicommon.markdown import dump_frontmatter, insert_ids, slugify, split_frontmatter
from aicommon.authz import category
from aicommon.security import UserCtx, can_access, current_user, require

from . import batch as BT
from .models import (CHO_DUYET, CHO_DUYET_CAP_2, DA_DUYET, DANG_DUYET, LOI, MOI, TU_CHOI, Batch, Document, Job)
from .registry import DOCS

app = create_app("ingest")
S = get_settings()
ORIG = Path(S.data_dir) / "originals"
# Kho Mật (1.6.0): tệp gốc của tài liệu Mật lưu thư mục RIÊNG (sao lưu, phân quyền hệ điều hành, xóa có thể tách riêng)
ORIG_MAT = Path(S.data_dir) / "mat" / "originals"
search_svc = SyncSvc(S.search_url)
exact_svc = SyncSvc(S.exact_url)
# Nhóm tài liệu (trường "nhom"): phân biệt kho văn bản đơn vị đã ban hành với tài liệu tham khảo khác
NHOM = {"van_ban_di": "Văn bản đơn vị đã ban hành", "van_ban_den": "Văn bản đến", "tai_lieu": "Tài liệu tham khảo"}
# Thông tin bổ sung khi nạp hàng loạt kho văn bản (1.5.0): thư mục cấp 1 = cơ quan nhận/gửi, cấp 2 = chủ đề;
# ban_nhap: bản nháp, bản trung gian (không dùng làm tiền lệ); _chi_quy_tac: trích metadata không gọi mô hình
THEM_KEYS = {"co_quan_lien_quan", "chu_de", "thu_muc", "ten_tep", "ngay_sua_tep", "ban_nhap", "_chi_quy_tac", "lo", "de_xuat_luong"}
LOAI_PREFIX = {"quyet_dinh": "QD", "thong_tu": "TT", "nghi_dinh": "ND", "quy_dinh": "QyD", "huong_dan": "HD",
               "ke_hoach": "KH", "bao_cao": "BC", "cong_van": "CV", "to_trinh": "TTr", "bien_ban": "BB",
               "su_co": "SC", "tai_lieu_ky_thuat": "TLKT", "luat": "LUAT", "phap_lenh": "PL"}


@app.on_event("startup")
def _startup():
    ORIG.mkdir(parents=True, exist_ok=True)
    ORIG_MAT.mkdir(parents=True, exist_ok=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    init_db()


def _enqueue(job_id: str):
    from .worker import process
    process.delay(job_id)


def _job_out(j: Job, full: bool = False) -> dict:
    d = {"id": j.id, "filename": j.filename, "kind": j.kind, "status": j.status, "uploader": j.uploader,
         "size": j.size, "sha256": j.sha256, "meta": {k: v for k, v in (j.meta or {}).items() if not k.startswith("_")}, "quality": j.quality, "warnings": j.warnings, "duplicates": j.duplicates,
         "target": j.target, "approvals": j.approvals, "doc_id": j.doc_id, "error": j.error,
         "reject_reason": j.reject_reason, "created_at": j.created_at, "updated_at": j.updated_at}
    if full:
        d["markdown"] = j.markdown
    return d


def upload_category(meta: dict) -> str:
    """Danh mục đích của tài liệu nạp lên (để kiểm tra quyền nạp theo danh mục)."""
    return category("B" if meta.get("de_xuat_luong") == "B" else "A", meta.get("nhom", ""), meta.get("loai", ""))


def _check_meta(meta: dict, user: UserCtx):
    dm = int(meta.get("do_mat", 0) or 0)
    if dm > S.system_max_clearance:
        raise HTTPException(422, "Độ mật vượt cấp độ hệ thống được phép xử lý – không được nạp")
    if dm > user.effective_clearance:
        raise HTTPException(403, "Không được nạp tài liệu có độ mật cao hơn cấp độ được cấp (cần quyền truy cập kho Mật)")
    cat = upload_category(meta)
    if not user.nap_ok(cat):
        raise HTTPException(403, "Tài khoản không được cấp quyền nạp tài liệu vào danh mục này")


def _visible_job(j: Job, user: UserCtx) -> bool:
    """Tác vụ nạp xem được: độ mật không vượt cấp độ hiệu lực (kể cả của chính người nạp – văn bản bị nâng độ mật khi
    phát hiện ký hiệu M); cán bộ kiểm duyệt: thêm điều kiện đơn vị, danh mục."""
    m = j.meta or {}
    if int(m.get("do_mat", 0) or 0) > user.effective_clearance:
        return False
    if j.uploader == user.username:
        return True
    return user.has("reviewer", "admin") and can_access(user, int(m.get("do_mat", 0) or 0), m.get("don_vi")) \
        and user.cat_ok(upload_category(m))


# ---------------- Tác vụ nạp ----------------
@app.post("/jobs")
async def upload(file: UploadFile = File(...), do_mat: int = Form(0), don_vi: str = Form("chung"),
                 loai: str = Form(""), nhom: str = Form(""), them: str = Form(""),
                 user: UserCtx = Depends(current_user)):
    """nhom: "van_ban_di" – văn bản đơn vị đã ban hành (tờ trình, công văn góp ý…), dùng làm tiền lệ khi tham mưu.
    them: JSON thông tin bổ sung khi nạp hàng loạt kho văn bản (tools.import_archive) – chỉ nhận các khóa THEM_KEYS."""
    data = await file.read()
    if len(data) > S.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"Tệp vượt quá {S.max_upload_mb} MB")
    if not data:
        raise HTTPException(400, "Tệp rỗng")
    meta = {"do_mat": do_mat, "don_vi": [u.strip() for u in don_vi.split(",") if u.strip()] or ["chung"]}
    if loai:
        meta["loai"] = loai
    if nhom:
        if nhom not in NHOM:
            raise HTTPException(422, f"Nhóm tài liệu không hợp lệ: {nhom}")
        meta["nhom"] = nhom
    if them:
        try:
            extra = json.loads(them)
        except ValueError:
            raise HTTPException(422, "Trường 'them' không phải JSON hợp lệ")
        meta.update({k: v for k, v in (extra or {}).items() if k in THEM_KEYS and v not in (None, "", [])})
    _check_meta(meta, user)
    sha = hashlib.sha256(data).hexdigest()
    name = Path(file.filename or "tai-lieu").name[:200]
    with session() as s:
        if meta.get("lo"):  # tệp của lô nạp cả thư mục (1.6.0): lô phải của người nạp, đang tải lên
            b = s.get(Batch, str(meta["lo"]))
            if not b or b.uploader != user.username or b.status != "dang_tai":
                raise HTTPException(409, "Lô nạp không tồn tại hoặc đã kết thúc tải lên")
            # trùng hoàn toàn với tài liệu/tệp đã nạp → bỏ qua (chạy lại cả thư mục an toàn, như tools.import_archive)
            old = s.scalars(select(Job).where(Job.sha256 == sha, Job.status.not_in((TU_CHOI, LOI)))).first()
            if old:
                return {"id": old.id, "status": "bo_qua", "trung": old.doc_id or old.filename, "sha256": sha}
        dup = s.scalars(select(Document).where(Document.sha256 == sha)).first()
        job = Job(filename=name, sha256=sha, size=len(data), uploader=user.username, uploader_units=user.units,
                  meta=meta, warnings=[f"Tệp trùng hoàn toàn với tài liệu đã có: {dup.doc_id}"] if dup else [])
        s.add(job)
        s.flush()
        p = (ORIG_MAT if int(meta.get("do_mat", 0) or 0) >= 1 else ORIG) / f"{job.id}{Path(name).suffix.lower()}"
        p.write_bytes(data)
        job.original_path = str(p)
        jid = job.id
    _enqueue(jid)
    emit(user.username, "ingest.upload", jid, {"filename": name, "sha256": sha, "size": len(data)})
    return {"id": jid, "status": MOI, "sha256": sha}


class MdJob(BaseModel):
    filename: str = "de-xuat.md"
    markdown: str
    meta: dict = Field(default_factory=dict)


@app.post("/jobs/from-markdown")
def from_markdown(req: MdJob, user: UserCtx = Depends(current_user)):
    """Tạo tác vụ từ nội dung Markdown (ví dụ: đề xuất mục tri thức từ phiếu hỗ trợ)."""
    meta = {"do_mat": 0, "don_vi": ["chung"], **req.meta, "_markdown_input": True}
    _check_meta(meta, user)
    with session() as s:
        job = Job(filename=req.filename, sha256=hashlib.sha256(req.markdown.encode()).hexdigest(),
                  size=len(req.markdown), uploader=user.username, uploader_units=user.units,
                  markdown=req.markdown, meta=meta)
        s.add(job)
        s.flush()
        jid = job.id
    _enqueue(jid)
    emit(user.username, "ingest.from_markdown", jid, {})
    return {"id": jid, "status": MOI}


# ---------------- Lô nạp cả thư mục (1.6.0) ----------------
class BatchNew(BaseModel):
    ten: str = Field("", max_length=300)
    nhom: str = "van_ban_di"
    duyet: bool = False
    nguong_nhap: float = Field(0.8, ge=0.5, le=1.0)


class BatchDone(BaseModel):
    bo_qua: list[dict] = Field(default_factory=list)   # [{tep, ly_do}] tệp trình duyệt bỏ qua, trùng, lỗi tải lên


@app.post("/batches")
def batch_new(req: BatchNew, user: UserCtx = Depends(current_user)):
    """Mở lô: giao diện tải lần lượt từng tệp của thư mục (POST /jobs, them.lo = mã lô), rồi gọi /batches/{id}/xong."""
    if req.nhom not in NHOM:
        raise HTTPException(422, f"Nhóm tài liệu không hợp lệ: {req.nhom}")
    duyet = req.duyet and user.has("reviewer", "admin")  # cán bộ thường: văn bản chờ kiểm duyệt như nạp từng tệp
    with session() as s:
        b = Batch(uploader=user.username, user=user.model_dump(), ten=req.ten,
                  options={"nhom": req.nhom, "duyet": duyet, "nguong_nhap": req.nguong_nhap})
        s.add(b)
        s.flush()
        out = {"id": b.id, "status": b.status, "options": b.options}
    emit(user.username, "ingest.batch_new", out["id"], {"ten": req.ten, "nhom": req.nhom, "duyet": duyet})
    return out


def _own_batch(s, lo: str, user: UserCtx) -> Batch:
    b = s.get(Batch, lo)
    if not b or (b.uploader != user.username and not user.has("reviewer", "admin")):
        raise HTTPException(404, "Không tìm thấy lô nạp")
    return b


@app.post("/batches/{lo}/xong")
def batch_done(lo: str, req: BatchDone, user: UserCtx = Depends(current_user)):
    """Kết thúc tải lên: tiến trình nền chờ xử lý xong cả lô → đánh dấu bản nháp → duyệt cả lô (nếu chọn)."""
    with session() as s:
        b = _own_batch(s, lo, user)
        if b.status != "dang_tai":
            raise HTTPException(409, "Lô đã kết thúc tải lên")
        b.status = "dang_xu_ly"
        b.skipped = [{"tep": str(x.get("tep", ""))[:500], "ly_do": str(x.get("ly_do", ""))[:300]} for x in req.bo_qua[:20000]]
    from .worker import batch_check
    batch_check.delay(lo)
    return {"id": lo, "status": "dang_xu_ly"}


@app.get("/batches")
def batches(user: UserCtx = Depends(current_user)):
    with session() as s:
        q = select(Batch).order_by(Batch.created_at.desc()).limit(30)
        if not user.has("reviewer", "admin"):
            q = q.where(Batch.uploader == user.username)
        return [{k: v for k, v in BT.summary(s, b).items() if k != "rows"} for b in s.scalars(q)]


@app.get("/batches/{lo}")
def batch_get(lo: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        return BT.summary(s, _own_batch(s, lo, user))


@app.get("/batches/{lo}/csv", response_class=PlainTextResponse)
def batch_csv(lo: str, user: UserCtx = Depends(current_user)):
    """Báo cáo lô (mở bằng Excel): từng tệp, trạng thái, thông tin trích được, bản nháp, lý do."""
    import csv
    import io
    with session() as s:
        d = BT.summary(s, _own_batch(s, lo, user))
    buf = io.StringIO()
    cols = ["tep", "trang_thai", "co_quan", "chu_de", "loai", "so_hieu", "ten", "do_mat", "ban_nhap", "ly_do", "doc_id", "job_id"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(d["rows"])
    w.writerows({"tep": x["tep"], "trang_thai": "bo_qua", "ly_do": x["ly_do"]} for x in d["bo_qua"])
    return PlainTextResponse("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="lo-nap-{lo[:8]}.csv"'})


@app.get("/jobs")
def jobs(status: str | None = None, mine: bool = False, user: UserCtx = Depends(current_user)):
    with session() as s:
        q = select(Job).order_by(Job.created_at.desc()).limit(300)
        if status:
            q = q.where(Job.status == status)
        if mine or not user.has("reviewer", "admin"):
            q = q.where(Job.uploader == user.username)
        return [_job_out(j) for j in s.scalars(q) if _visible_job(j, user)]


def _get_job(s, jid: str, user: UserCtx) -> Job:
    j = s.get(Job, jid)
    if not j or not _visible_job(j, user):
        raise HTTPException(404, "Không tìm thấy tác vụ")
    return j


@app.get("/jobs/{jid}")
def job(jid: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        return _job_out(_get_job(s, jid, user), full=True)


@app.get("/jobs/{jid}/original")
def original(jid: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        j = _get_job(s, jid, user)
        if not j.original_path or not Path(j.original_path).exists():
            raise HTTPException(404, "Không có tệp gốc")
        return FileResponse(j.original_path, filename=j.filename)


class JobEdit(BaseModel):
    markdown: str | None = None
    meta: dict | None = None


@app.put("/jobs/{jid}")
def edit(jid: str, req: JobEdit, user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        j = _get_job(s, jid, user)
        if j.status not in (CHO_DUYET, CHO_DUYET_CAP_2):
            raise HTTPException(409, "Chỉ sửa được tác vụ đang chờ duyệt")
        if req.meta is not None:
            meta = {**j.meta, **req.meta}
            _check_meta(meta, user)
            j.meta = meta
        if req.markdown is not None and req.markdown != j.markdown:
            j.markdown = req.markdown
            if j.approvals:  # nội dung thay đổi sau khi duyệt cấp 1 → phải duyệt lại
                j.approvals, j.status = [], CHO_DUYET
        emit(user.username, "ingest.edit", jid, {})
        return _job_out(j, full=True)


@app.post("/jobs/{jid}/normalize-ids", response_class=PlainTextResponse)
def normalize_ids(jid: str, user: UserCtx = Depends(require("reviewer", "admin"))):
    """Xem trước bản Markdown đã chèn mã định danh mục (phục vụ Luồng B)."""
    with session() as s:
        j = _get_job(s, jid, user)
        return insert_ids(_doc_id_b(j.meta, j.id), j.markdown)


def _doc_id_b(meta: dict, jid: str) -> str:
    if meta.get("id"):
        return slugify(str(meta["id"]))
    so = str(meta.get("so_hieu", "")).split("/")[0].strip()
    year = str(meta.get("ngay_ban_hanh", ""))[:4] or str(date.today().year)
    pre = LOAI_PREFIX.get(meta.get("loai", ""), "VB")
    return slugify(f"{pre}-{so}-{year}") if so else slugify(f"{pre}-{jid[:8]}")


_doc_id_a = BT.doc_id_a


class Approve(BaseModel):
    track: str = Field(pattern="^(A|B)$")
    doc_id: str | None = None
    # Quản trị hệ thống: duyệt hoàn tất văn bản chuẩn trong một lần (gộp cấp 1 và cấp 2) khi đang bật duyệt hai bước
    hoan_tat: bool = False


def is_sysadmin(user: UserCtx) -> bool:
    """Quản trị hệ thống (quyền "quan_tri") được duyệt tài liệu ở mọi bước."""
    return user.can("quan_tri")


@app.get("/review-config")
def review_config(user: UserCtx = Depends(current_user)):
    """Quy trình duyệt hiện hành – giao diện kiểm duyệt hiển thị nút phù hợp."""
    return {"duyet_2_buoc": bool(sysconf.get("duyet_2_buoc")), "quan_tri": is_sysadmin(user)}


@app.post("/jobs/{jid}/approve")
def approve(jid: str, req: Approve, user: UserCtx = Depends(require("reviewer", "admin"))):
    """Duyệt tài liệu. Kiểm tra quyền, điều kiện duyệt ngay tại đây; phần nặng (sinh vector, lập chỉ mục, ghi kho
    Git văn bản chuẩn) chạy ở tiến trình nền (worker.approve_job) – trạng thái chuyển "dang_duyet", giao diện thăm dò
    tới khi "da_duyet" hoặc báo lỗi. Tránh giữ yêu cầu HTTP hàng phút với tài liệu dài trên CPU (hết thời gian chờ,
    kết nối bị ngắt giữa chừng).

    Văn bản chuẩn (Luồng B): bật duyệt hai bước (cấu hình duyet_2_buoc trên Quản trị) → cấp 1 rồi cấp 2 do hai cán bộ
    khác nhau; tắt → duyệt một lần. Quản trị hệ thống được duyệt ở mọi bước (kể cả cấp 2 sau khi tự duyệt cấp 1, hoặc
    hoan_tat để gộp hai cấp), mọi lượt duyệt của quản trị ghi kiểm toán."""
    admin = is_sysadmin(user)
    two = bool(sysconf.get("duyet_2_buoc"))
    with session() as s:
        j = _get_job(s, jid, user)
        if j.status == DANG_DUYET:
            raise HTTPException(409, "Tài liệu đang được ghi vào kho, vui lòng chờ")
        if j.status not in (CHO_DUYET, CHO_DUYET_CAP_2):
            raise HTTPException(409, f"Tác vụ ở trạng thái {j.status}, không duyệt được")
        if req.hoan_tat and not admin:
            raise HTTPException(403, "Chỉ quản trị hệ thống được duyệt hoàn tất trong một lần")
        meta = {k: v for k, v in j.meta.items() if not k.startswith("_")}
        if req.track == "A":
            if j.status == CHO_DUYET_CAP_2 and not admin:
                raise HTTPException(409, "Tài liệu đang chờ duyệt cấp 2 Luồng B")
            doc_id = req.doc_id or j.doc_id or _doc_id_a(meta, j.id)
            md = dump_frontmatter({"id": doc_id, **meta, "nguoi_duyet": user.username}, split_frontmatter(j.markdown)[1])
            pending = {"track": "A", "doc_id": doc_id, "md": md, "meta": meta, "from": j.status}
        else:
            if int(meta.get("do_mat", 0) or 0) >= 1:
                raise HTTPException(422, "Tài liệu Mật lưu tại kho Mật (duyệt Luồng A), không đưa vào kho Git văn bản chuẩn")
            # Luồng B: bắt buộc duyệt hai cấp bởi hai cán bộ khác nhau
            missing = [k for k in ("so_hieu", "ten") if not meta.get(k)]
            if missing:
                raise HTTPException(422, f"Văn bản chuẩn cần đủ thông tin: {', '.join(missing)}")
            if j.status == CHO_DUYET:
                one_shot = not two or req.hoan_tat
                j.approvals = [{"user": user.username, "at": utcnow().isoformat(), "track": "B",
                                **({"buoc": "hoan_tat" if two else "mot_buoc"} if one_shot else {})}]
                j.doc_id = req.doc_id or j.doc_id or _doc_id_b(meta, j.id)
                if not one_shot:
                    j.status, j.target = CHO_DUYET_CAP_2, "B"
                    emit(user.username, "ingest.approve_l1", jid, {"track": "B", "doc_id": j.doc_id})
                    return _job_out(j)
                emit(user.username, "ingest.approve_one_step", jid,
                     {"track": "B", "doc_id": j.doc_id, "ly_do": "quan_tri_hoan_tat" if two else "tat_duyet_2_buoc"})
            elif two and any(a["user"] == user.username for a in j.approvals):
                if not admin:
                    raise HTTPException(409, "Duyệt cấp 2 phải do cán bộ khác với người duyệt cấp 1 thực hiện")
                emit(user.username, "ingest.approve_admin_l2", jid, {"track": "B", "doc_id": j.doc_id})
            doc_id = j.doc_id or _doc_id_b(meta, j.id)
            fm = {"id": doc_id, "so_hieu": meta.get("so_hieu"), "ten": meta.get("ten"), "loai": meta.get("loai", "khac"),
                  "co_quan_ban_hanh": meta.get("co_quan_ban_hanh", ""), "ngay_ban_hanh": meta.get("ngay_ban_hanh", ""),
                  "hieu_luc_tu": meta.get("hieu_luc_tu", ""), "trang_thai": meta.get("trang_thai", "con_hieu_luc"),
                  "thay_the_boi": meta.get("thay_the_boi"), "do_mat": int(meta.get("do_mat", 0) or 0),
                  "don_vi": meta.get("don_vi") or ["chung"], "don_vi_quan_ly": meta.get("don_vi_quan_ly", ""),
                  "nguoi_soan": j.approvals[0]["user"], "nguoi_duyet": user.username, "sha256_ban_goc": j.sha256}
            md = dump_frontmatter(fm, insert_ids(doc_id, split_frontmatter(j.markdown)[1]))
            pending = {"track": "B", "doc_id": doc_id, "md": md, "meta": {**meta, **fm}, "from": j.status,
                       "message": f"Duyệt văn bản {fm['so_hieu']} – {fm['ten']} (soạn: {fm['nguoi_soan']}, duyệt: {user.username})"}
        pending["user"] = user.model_dump()
        j.meta = {**j.meta, "_approve": pending}
        j.status, j.target, j.doc_id, j.error = DANG_DUYET, req.track, doc_id, ""
        out = _job_out(j)
    from .worker import approve as approve_task
    approve_task.delay(jid)
    return out


class Reject(BaseModel):
    ly_do: str = Field(min_length=3)


@app.post("/jobs/{jid}/reject")
def reject(jid: str, req: Reject, user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        j = _get_job(s, jid, user)
        if j.status == DA_DUYET:
            raise HTTPException(409, "Tác vụ đã duyệt; thu hồi tài liệu tại danh mục tài liệu")
        j.status, j.reject_reason = TU_CHOI, req.ly_do
    emit(user.username, "ingest.reject", jid, {"ly_do": req.ly_do})
    return {"ok": True}


@app.post("/jobs/{jid}/retry")
def retry(jid: str, user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        j = _get_job(s, jid, user)
        if j.status not in (LOI, TU_CHOI, CHO_DUYET):
            raise HTTPException(409, "Không xử lý lại được ở trạng thái hiện tại")
        j.status, j.approvals = MOI, []
    _enqueue(jid)
    return {"ok": True}


# ---------------- Sổ đăng ký tài liệu ----------------
def _doc_visible(d: Document, user: UserCtx) -> bool:
    return can_access(user, d.do_mat, d.don_vi)


@app.get("/documents")
def documents(q: str = "", loai: str = "", track: str = "", nhom: str = "", mat: int = -1,
              user: UserCtx = Depends(current_user)):
    """loai: một hoặc nhiều loại, phân cách dấu phẩy. nhom (1.6.0, Kho dữ liệu theo danh mục): van_ban_di – kho văn bản
    tham mưu; khac – mọi tài liệu không thuộc kho văn bản tham mưu."""
    nhom_col = func.coalesce(Job.meta["nhom"].as_string(), "")
    with session() as s:
        stmt = select(Document, nhom_col).outerjoin(Job, Job.id == Document.job_id) \
            .order_by(Document.updated_at.desc()).limit(500)
        if loai:
            stmt = stmt.where(Document.loai.in_([x.strip() for x in loai.split(",") if x.strip()]))
        if track:
            stmt = stmt.where(Document.track == track)
        if nhom == "khac":
            stmt = stmt.where(nhom_col != "van_ban_di")
        elif nhom:
            stmt = stmt.where(nhom_col == nhom)
        if mat == 1:  # kho Mật (1.6.0)
            stmt = stmt.where(Document.do_mat >= 1)
        elif mat == 0:
            stmt = stmt.where(Document.do_mat == 0)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(Document.title.ilike(like) | Document.so_hieu.ilike(like) | Document.doc_id.ilike(like))
        return [{"doc_id": d.doc_id, "track": d.track, "title": d.title, "so_hieu": d.so_hieu, "loai": d.loai,
                 "do_mat": d.do_mat, "don_vi": d.don_vi, "ngay_ban_hanh": d.ngay_ban_hanh, "nhom": n or "",
                 "trang_thai": d.trang_thai, "version": d.version, "commit": d.commit, "updated_at": d.updated_at}
                for d, n in s.execute(stmt) if _doc_visible(d, user) and user.cat_ok(category(d.track, n or "", d.loai))]


@app.get("/documents/{doc_id}/markdown", response_class=PlainTextResponse)
def doc_markdown(doc_id: str, user: UserCtx = Depends(current_user)):
    with session() as s:
        d = s.get(Document, doc_id)
        j = s.get(Job, d.job_id) if d and d.job_id else None
        if not d or not _doc_visible(d, user) or \
                not user.cat_ok(category(d.track, ((j.meta if j else {}) or {}).get("nhom", ""), d.loai)):
            raise HTTPException(404, "Không tìm thấy tài liệu hoặc không có quyền truy cập")
        return Path(d.path).read_text(encoding="utf-8")


@app.delete("/documents/{doc_id}")
def revoke(doc_id: str, user: UserCtx = Depends(require("admin"))):
    """Thu hồi tài liệu đồng bộ ở mọi kho (chỉ mục vector, kho chuẩn, sổ đăng ký)."""
    with session() as s:
        d = s.get(Document, doc_id)
        if not d:
            raise HTTPException(404, "Không tìm thấy tài liệu")
        try:
            search_svc.call("DELETE", f"/docs/{doc_id}", user)
            if d.track == "B":
                exact_svc.call("POST", "/kb/commit", user, json={"doc_id": doc_id, "content": "", "delete": True,
                                                                 "author": user.username,
                                                                 "message": f"Thu hồi văn bản {d.so_hieu or doc_id}"})
        except ServiceError as e:
            raise as_http(e)
        Path(d.path).unlink(missing_ok=True)
        s.delete(d)
    emit(user.username, "document.revoke", doc_id, {})
    return {"deleted": doc_id}


# ---------------- Báo cáo chất lượng dữ liệu ----------------
@app.get("/reports/quality")
def quality_report(user: UserCtx = Depends(require("reviewer", "admin"))):
    with session() as s:
        by_status = dict(s.execute(select(Job.status, func.count()).group_by(Job.status)).all())
        by_kind = dict(s.execute(select(Job.kind, func.count()).group_by(Job.kind)).all())
        docs_by_loai = dict(s.execute(select(Document.loai, func.count()).group_by(Document.loai)).all())
        docs_by_track = dict(s.execute(select(Document.track, func.count()).group_by(Document.track)).all())
        recent = s.scalars(select(Job).where(Job.quality != None).order_by(Job.created_at.desc()).limit(500)).all()  # noqa: E711
        scores = [j.quality.get("diem") for j in recent if j.quality and j.quality.get("diem") is not None]
        low = [{"id": j.id, "filename": j.filename, "diem": j.quality.get("diem"), "canh_bao": j.warnings}
               for j in recent if j.quality and (j.quality.get("diem") or 100) < 70][:30]
        dups = [{"id": j.id, "filename": j.filename, "trung_voi": j.duplicates} for j in recent if j.duplicates][:30]
        ocr = sum(1 for j in recent if j.quality and j.quality.get("ocr"))
        legacy = sum(1 for j in recent if j.quality and j.quality.get("thong_ke", {}).get("bang_ma"))
        hieu_luc = [{"doc_id": d.doc_id, "so_hieu": d.so_hieu, "trang_thai": d.trang_thai}
                    for d in s.scalars(select(Document).where(Document.trang_thai != "con_hieu_luc"))]
    avg = round(sum(scores) / len(scores), 1) if scores else None
    md = [f"# Báo cáo chất lượng dữ liệu ({date.today().isoformat()})", "",
          "## Thống kê", f"- Tác vụ theo trạng thái: {by_status}", f"- Theo định dạng: {by_kind}",
          f"- Tài liệu theo loại: {docs_by_loai}", f"- Tài liệu theo luồng: {docs_by_track}",
          "", "## Chất lượng", f"- Điểm chất lượng trung bình (500 tác vụ gần nhất): {avg}",
          f"- Số tài liệu dùng OCR: {ocr}", f"- Số tài liệu chuyển mã từ bảng mã cũ: {legacy}",
          f"- Số tài liệu điểm dưới 70: {len(low)}", "", "## Trùng lặp", f"- Số tác vụ có tài liệu gần trùng: {len(dups)}",
          "", "## Hiệu lực", f"- Văn bản không còn hiệu lực trong sổ đăng ký: {len(hieu_luc)}"]
    return {"markdown": "\n".join(md), "by_status": by_status, "by_kind": by_kind, "docs_by_loai": docs_by_loai,
            "docs_by_track": docs_by_track, "avg_score": avg, "low_quality": low, "duplicates": dups,
            "ocr": ocr, "legacy_encoding": legacy, "khong_con_hieu_luc": hieu_luc}
