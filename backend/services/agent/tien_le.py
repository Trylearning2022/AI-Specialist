"""TIỀN LỆ có cấu trúc (bản 1.5.0): đơn vị đã từng nêu quan điểm, kiến nghị gì về vấn đề tương tự.

Thay cho "1–2 đoạn văn thô" của archive.precedents(): tìm văn bản đã ban hành gần nhất (tìm kiếm lai, bỏ bản nháp,
lọc theo quyền người dùng) rồi lấy THẺ TRI THỨC của văn bản đó (agent/cards.py) – các ý quan điểm, kiến nghị liên quan
nhất kèm câu trích nguyên văn đã kiểm chứng, số hiệu, ngày, nơi nhận. Văn bản chưa có thẻ (đang chờ trích) dùng đoạn
văn liên quan nhất như trước.

Nguyên tắc dùng (giữ như 1.4.0): tiền lệ là QUAN ĐIỂM, CÁCH LÀM của đơn vị – không phải căn cứ pháp lý; căn cứ pháp lý
lấy từ kho văn bản chuẩn (Luồng B). Không chép số liệu, thời hạn của văn bản cũ sang văn bản mới.
"""
import logging
import re

from aicommon.config import get_settings
from aicommon.internal import ServiceError, SyncSvc
from aicommon.security import UserCtx
from aicommon.text import truncate_tokens

from . import docs as D
from .cards import cards_for

log = logging.getLogger("agent.tien_le")
S = get_settings()
NHOM_DI = "van_ban_di"
LOAI_TEN = {"cong_van": "Công văn", "to_trinh": "Tờ trình", "bao_cao": "Báo cáo", "ke_hoach": "Kế hoạch",
            "thong_bao": "Thông báo", "quyet_dinh": "Quyết định", "huong_dan": "Hướng dẫn"}


def _vn_date(iso: str) -> str:
    p = (iso or "")[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 and all(p) else ""


def trich_yeu(title: str) -> str:
    """Trích yếu không kèm tiền tố "V/v", "Về việc"."""
    return re.sub(r"^\W*(v/v|về việc)\b\s*[:.]?\s*", "", (title or "").strip(), flags=re.I).strip()


def ten_van_ban(x: dict) -> str:
    """Tên để dẫn tiền lệ trong báo cáo, công văn:
        có số hiệu: "Công văn số 123/CYA-VP ngày 05/3/2026 gửi Cục X"
        chưa có số (kho thường chỉ lưu tệp dự thảo của văn bản đã gửi): "Công văn V/v tham gia ý kiến … gửi Cục X"."""
    loai = LOAI_TEN.get(x.get("loai") or "", "Văn bản")
    ty = trich_yeu(x.get("title") or "")
    if x.get("so_hieu"):
        s = f"{loai} số {x['so_hieu']}"
    else:
        s = f"{loai} V/v {ty[:150]}" if ty else loai
    if _vn_date(x.get("ngay_ban_hanh", "")):
        s += f" ngày {_vn_date(x['ngay_ban_hanh'])}"
    gui = (x.get("kinh_gui") or [])[:1] or ([x["co_quan_lien_quan"]] if x.get("co_quan_lien_quan") else [])
    if gui:
        s += f" gửi {gui[0]}"
    return s


def find(user: UserCtx, query: str, k: int = 3, loai: str | list[str] | None = None, items_per_doc: int = 3) -> list[dict]:
    """Tiền lệ cho một truy vấn (chủ đề, đoạn dự thảo, vấn đề). Mỗi phần tử:
    {doc_id, kieu: the|doan, ten, title, so_hieu, ngay_ban_hanh, co_quan_lien_quan, items: [{loai, y, trich, kiem_chung}],
     text (khối hiển thị cho mô hình), nguon: "VBD"}. Lỗi tìm kiếm → []."""
    if not query.strip() or k <= 0:
        return []
    filters: dict = {"nhom": NHOM_DI, "bo_ban_nhap": True}
    if loai:
        filters["loai"] = loai
    try:
        hits = SyncSvc(S.search_url).call("POST", "/search", user, json={
            "query": query[:600], "top_k": k * 2, "filters": filters, "max_per_doc": 1})["results"]
    except ServiceError as e:
        log.warning("Không tra được kho văn bản đã ban hành: %s", e.detail)
        return []
    order = list(dict.fromkeys(h["doc_id"] for h in hits))
    cards = {c["doc_id"]: c for c in cards_for(user, order)}
    out = []
    for h in hits:
        if len(out) >= k or any(o["doc_id"] == h["doc_id"] for o in out):
            continue
        c = cards.get(h["doc_id"])
        if c:
            pool = [{"loai": "quan_diem", **x} for x in c.get("quan_diem") or []] + \
                   [{"loai": "kien_nghi", **x} for x in c.get("kien_nghi") or []]
            for x in pool:
                x["text"] = f"{x['y']} {x.get('trich') or ''}"
            ranked = [x for _, x in D.rank(query, pool, k=items_per_doc)] or pool[:items_per_doc]
            if not ranked:
                continue  # văn bản không có quan điểm, kiến nghị (thông báo, chuyển tiếp)
            e = {"doc_id": c["doc_id"], "kieu": "the", "title": c["title"], "so_hieu": c["so_hieu"], "loai": c["loai"],
                 "ngay_ban_hanh": c["ngay_ban_hanh"], "co_quan_lien_quan": c["co_quan_lien_quan"],
                 "kinh_gui": c.get("kinh_gui") or [], "van_de": c.get("van_de") or [],
                 "ten_tep": c.get("ten_tep") or "", "thu_muc": c.get("thu_muc") or "",
                 "items": [{k2: x.get(k2) for k2 in ("loai", "y", "trich", "kiem_chung")} for x in ranked]}
        else:
            e = {"doc_id": h["doc_id"], "kieu": "doan", "title": h.get("title") or "", "so_hieu": h.get("so_hieu") or "",
                 "loai": h.get("loai") or "", "ngay_ban_hanh": (h.get("ngay_ban_hanh") or "")[:10],
                 "co_quan_lien_quan": h.get("co_quan_lien_quan") or "", "kinh_gui": [], "van_de": [],
                 "items": [], "doan": truncate_tokens(h.get("text", ""), 300), "breadcrumb": h.get("breadcrumb")}
        e["ten"] = ten_van_ban(e)
        e["link"] = f"/tai-lieu?xem={e['doc_id']}"   # mở toàn văn trên cổng thông tin (Danh mục tài liệu)
        e["text"] = render(e)
        e["nguon"] = "VBD"
        out.append(e)
    return out


def ref_md(e: dict) -> str:
    """Dẫn tiền lệ trong báo cáo, bản làm việc (Markdown): tên văn bản có liên kết mở toàn văn + tên tệp gốc."""
    s = f"[{e['ten']}]({e.get('link') or '/tai-lieu?xem=' + e['doc_id']})"
    if e.get("ten_tep"):
        s += f" – tệp “{e['ten_tep']}”" + (f" ({e['thu_muc']})" if e.get("thu_muc") else "")
    return s


def render(e: dict) -> str:
    """Khối nội dung tiền lệ đưa cho mô hình: tên văn bản (số hiệu hoặc trích yếu), các ý quan điểm/kiến nghị kèm
    nguyên văn."""
    ty = trich_yeu(e.get("title") or "")
    head = e["ten"] if (not e.get("so_hieu") or not ty) else f"{e['ten']} – V/v {ty}"
    lines = [head]
    if e.get("van_de"):
        lines.append("Vấn đề: " + "; ".join(e["van_de"][:3]))
    for x in e.get("items") or []:
        lab = "Quan điểm" if x["loai"] == "quan_diem" else "Kiến nghị"
        q = f" (nguyên văn: “{x['trich']}”)" if x.get("kiem_chung") and x.get("trich") else ""
        lines.append(f"- {lab}: {x['y']}{q}")
    if e.get("kieu") == "doan" and e.get("doan"):
        lines.append(f"Trích đoạn: {e['doan']}")
    return "\n".join(lines)


def block(entries: list[dict], prefix: str = "T") -> str:
    """Khối "TIỀN LỆ CỦA ĐƠN VỊ" có nhãn [T1], [T2]… (nhãn dùng để mô hình dẫn và chương trình kiểm tra)."""
    if not entries:
        return ""
    rows = [f"[{prefix}{i + 1}] {e['text']}" for i, e in enumerate(entries)]
    return ("TIỀN LỆ CỦA ĐƠN VỊ (quan điểm, kiến nghị đơn vị đã nêu trong văn bản đã ban hành – để nhất quán quan điểm, "
            "học cách lập luận; KHÔNG phải căn cứ pháp lý, không chép số liệu, thời hạn cũ):\n" + "\n\n".join(rows))


def law(user: UserCtx, query: str, k: int = 3, prefix: str = "L") -> list[dict]:
    """Điều, khoản liên quan trong kho văn bản chuẩn (Luồng B – nguyên văn) để làm căn cứ: [{label, ref, text, …}]."""
    from services.orchestrator.pipelines import doc_name, locator
    out = []
    exact = SyncSvc(S.exact_url)
    try:
        for h in exact.call("POST", "/search", user, json={"query": query[:500], "limit": k + 2})["results"][:k]:
            sec = exact.call("GET", f"/sections/{h['section_id']}", user)
            out.append({"label": f"{prefix}{len(out) + 1}", "ref": f"{locator(sec)} {doc_name(sec)}".strip(),
                        "text": truncate_tokens(sec["text"], 350), "so_hieu": sec.get("so_hieu"),
                        "section_id": sec.get("section_id"), "trang_thai": sec.get("trang_thai")})
    except ServiceError as e:
        log.warning("Không tra được kho văn bản chuẩn: %s", e.detail)
    return out
