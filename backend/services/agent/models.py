"""Bảng dữ liệu của agent-svc: tác vụ dài (agent), tệp đính kèm tạm, lượt và kết quả giám định dữ liệu."""
import uuid

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from aicommon.db import Base, utcnow

# Trạng thái tác vụ
CHO, DANG_CHAY, CHO_XAC_NHAN, XONG, LOI, DA_HUY = "cho", "dang_chay", "cho_xac_nhan", "xong", "loi", "da_huy"
ACTIVE = (CHO, DANG_CHAY)
# gop_y: tác vụ bản 1.4.0 – nay "tham gia ý kiến dự thảo" là hình thức của Công văn trong phân hệ soạn thảo
KINDS = {"tom_tat": "Tóm tắt văn bản", "tom_tat_nhieu": "Tóm tắt, so sánh nhiều văn bản", "phan_tich": "Phân tích văn bản", "soan_thao": "Soạn văn bản tham mưu", "gop_y": "Soạn văn bản tham mưu",
         "tong_hop": "Tổng hợp báo cáo"}


def _id() -> str:
    return uuid.uuid4().hex


class Task(Base):
    """Một tác vụ dài, xử lý theo kế hoạch nhiều bước; tiến trình từng bước hiển thị cho người dùng."""
    __tablename__ = "agt_task"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    kind: Mapped[str] = mapped_column(String(24), index=True)          # tom_tat | phan_tich | soan_thao | tong_hop
    title: Mapped[str] = mapped_column(String(300))
    owner_sub: Mapped[str] = mapped_column(String(128), index=True)
    owner: Mapped[dict] = mapped_column(JSON, default=dict)            # UserCtx: tác vụ nền gọi dịch vụ với đúng quyền
    status: Mapped[str] = mapped_column(String(16), default=CHO, index=True)
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    # Kế hoạch: [{id, name, status, detail, sub: [i, n], started, ended, ms}]
    plan: Mapped[list] = mapped_column(JSON, default=list)
    current: Mapped[str] = mapped_column(String(40), default="")
    progress: Mapped[int] = mapped_column(Integer, default=0)          # 0–100
    note: Mapped[str] = mapped_column(String(300), default="")         # dòng trạng thái tức thời
    state: Mapped[dict] = mapped_column(JSON, default=dict)            # kết quả trung gian, phục vụ chạy tiếp sau xác nhận
    result: Mapped[str] = mapped_column(Text, default="")              # Markdown kết quả cuối
    artifacts: Mapped[dict] = mapped_column(JSON, default=dict)        # kết quả có cấu trúc (phát hiện, dàn ý, bảng số liệu…)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    log: Mapped[list] = mapped_column(JSON, default=list)              # [{t, msg}] – nhật ký ngắn của tác vụ
    error: Mapped[str] = mapped_column(Text, default="")
    conversation_id: Mapped[str] = mapped_column(String(32), default="")
    created_at = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    started_at = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at = mapped_column(DateTime(timezone=True), nullable=True)


class Upload(Base):
    """Tệp người dùng đính kèm để phân tích/tổng hợp. Không nạp vào kho tri thức; tự xóa sau AGENT_UPLOAD_TTL_H."""
    __tablename__ = "agt_upload"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    owner_sub: Mapped[str] = mapped_column(String(128), index=True)
    filename: Mapped[str] = mapped_column(String(500))
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    do_mat: Mapped[int] = mapped_column(Integer, default=0)
    path: Mapped[str] = mapped_column(String(500))
    created_at = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class QaRun(Base):
    """Một lượt giám định chất lượng dữ liệu."""
    __tablename__ = "qa_run"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_id)
    trigger: Mapped[str] = mapped_column(String(16), default="lich")   # lich | thu_cong
    mode: Mapped[str] = mapped_column(String(16), default="heuristic")  # heuristic | llm
    status: Mapped[str] = mapped_column(String(16), default=DANG_CHAY)
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    plan: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at = mapped_column(DateTime(timezone=True), nullable=True)


class QaFinding(Base):
    """Một phát hiện về chất lượng dữ liệu. fingerprint giúp không tạo trùng giữa các lượt chạy."""
    __tablename__ = "qa_finding"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    severity: Mapped[str] = mapped_column(String(12), default="trung_binh")  # cao | trung_binh | thap
    title: Mapped[str] = mapped_column(String(500))
    detail: Mapped[str] = mapped_column(Text, default="")
    doc_ids: Mapped[list] = mapped_column(JSON, default=list)
    data: Mapped[dict] = mapped_column(JSON, default=dict)     # bằng chứng, đề xuất sửa (fix)
    status: Mapped[str] = mapped_column(String(16), default="moi", index=True)  # moi | da_xu_ly | bo_qua
    verified: Mapped[str] = mapped_column(String(16), default="")  # "" | xac_nhan | bac_bo (kết quả kiểm tra chéo bằng mô hình)
    resolution: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(128), default="")
    run_id: Mapped[str] = mapped_column(String(32), default="")
    first_seen = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# ---------------------------------------------------------------- 1.5.0: thẻ tri thức kho văn bản tham mưu
# Trạng thái thẻ
THE_CHO, THE_XONG, THE_LOI, THE_BO_QUA = "cho", "xong", "loi", "bo_qua"


class KnowledgeCard(Base):
    """THẺ TRI THỨC của một văn bản trong kho văn bản đã ban hành (nhóm van_ban_di): vấn đề được xử lý, quan điểm,
    ý kiến và đề xuất, kiến nghị của đơn vị (mỗi ý kèm câu trích nguyên văn đã kiểm chứng), căn cứ đã viện dẫn.
    Trích bằng mô hình khi hệ thống rảnh (agent/cards.py); cán bộ xem, sửa, loại khỏi tiền lệ (khong_dung).
    Sổ đăng ký tài liệu (ing_document) là nguồn gốc: thẻ tự trích lại khi văn bản có phiên bản mới."""
    __tablename__ = "agt_card"
    doc_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    doc_version: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default=THE_CHO, index=True)
    reason: Mapped[str] = mapped_column(String(300), default="")          # lý do bỏ qua / lỗi
    # thông tin văn bản (chép từ sổ đăng ký, metadata do chương trình trích khi nạp)
    title: Mapped[str] = mapped_column(String(500), default="")
    so_hieu: Mapped[str] = mapped_column(String(120), default="", index=True)
    loai: Mapped[str] = mapped_column(String(40), default="khac", index=True)
    ngay_ban_hanh: Mapped[str] = mapped_column(String(10), default="", index=True)
    do_mat: Mapped[int] = mapped_column(Integer, default=0)
    don_vi: Mapped[list] = mapped_column(JSON, default=list)
    co_quan_lien_quan: Mapped[str] = mapped_column(String(300), default="", index=True)
    chu_de: Mapped[str] = mapped_column(String(300), default="", index=True)
    kinh_gui: Mapped[list] = mapped_column(JSON, default=list)
    nguoi_ky: Mapped[str] = mapped_column(String(120), default="")
    ban_nhap: Mapped[bool] = mapped_column(default=False)
    # tệp gốc trong kho của đơn vị (kho thường chỉ có tệp dự thảo, chưa có số công văn → dẫn theo trích yếu và tệp)
    ten_tep: Mapped[str] = mapped_column(String(300), default="")
    thu_muc: Mapped[str] = mapped_column(String(500), default="")
    # tri thức trích được
    tom_tat: Mapped[str] = mapped_column(Text, default="")
    van_de: Mapped[list] = mapped_column(JSON, default=list)              # ["…"]
    quan_diem: Mapped[list] = mapped_column(JSON, default=list)           # [{y, trich, kiem_chung}]
    kien_nghi: Mapped[list] = mapped_column(JSON, default=list)           # [{y, trich, kiem_chung}]
    can_cu: Mapped[list] = mapped_column(JSON, default=list)              # số hiệu văn bản được viện dẫn
    khong_dung: Mapped[bool] = mapped_column(default=False)               # cán bộ loại khỏi tiền lệ (quan điểm đã thay đổi…)
    edited_by: Mapped[str] = mapped_column(String(128), default="")
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, index=True)


class StyleBank(Base):
    """BỘ VĂN PHONG theo loại văn bản – mẫu câu mở đầu, câu dẫn ý kiến, câu kết đơn vị hay dùng, thống kê bằng chương
    trình từ kho văn bản đã ban hành (agent/van_phong.py). Cán bộ ghi chú, chọn mẫu ưu tiên (ghi_chu, an)."""
    __tablename__ = "agt_style"
    loai: Mapped[str] = mapped_column(String(40), primary_key=True)
    so_van_ban: Mapped[int] = mapped_column(Integer, default=0)
    data: Mapped[dict] = mapped_column(JSON, default=dict)     # {mo_dau|dan_y|de_nghi|ket_thuc: [{mau, vi_du, so_lan, an}]}
    ghi_chu: Mapped[str] = mapped_column(Text, default="")
    updated_at = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
