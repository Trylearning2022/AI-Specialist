"""BỘ VĂN PHONG của đơn vị theo loại văn bản (bản 1.5.0) – thống kê bằng CHƯƠNG TRÌNH, không gọi mô hình.

Từ các văn bản đã ban hành (thẻ tri thức đã trích, không phải bản nháp, không bị loại), lấy phần thân văn bản
(giữa "Kính gửi" và "Nơi nhận") và gom các mẫu câu đơn vị hay dùng:

    mo_dau    câu mở đầu ("Thực hiện đề nghị của … tại Công văn số …, [đơn vị] có ý kiến như sau:")
    dan_y     câu dẫn ý kiến ("… có ý kiến như sau", "… tham gia ý kiến cụ thể như sau")
    de_nghi   câu đề nghị, kiến nghị ("Đề nghị cơ quan chủ trì soạn thảo …")
    ket_thuc  câu kết ("Trên đây là ý kiến của …, đề nghị … tổng hợp./.")

Mẫu được KHÁI QUÁT: số hiệu → "số …", ngày → "ngày …", con số → "…", tên trong ngoặc kép → "“…”"; mẫu giống nhau
(12 từ đầu) được gộp và đếm số lần. Kết quả lưu bảng agt_style, cán bộ xem, ẩn mẫu không phù hợp, ghi chú;
các tác vụ soạn thảo, tham gia ý kiến (giai đoạn 3) đưa vài mẫu phổ biến vào chỉ thị (style_text).
"""
import re
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

from aicommon.db import session
from aicommon.markdown import split_frontmatter
from aicommon.text import nfc, unaccent
from services.ingest import hanh_chinh

from .models import THE_XONG, KnowledgeCard, StyleBank

GROUPS = {"mo_dau": "Câu mở đầu", "dan_y": "Câu dẫn ý kiến", "de_nghi": "Câu đề nghị, kiến nghị",
          "ket_thuc": "Câu kết"}
MAX_PER_GROUP = 8
_REF = re.compile(r"(số\s+)?\d{1,5}/(\d{4}/)?[A-ZĐa-zđ][\w\-Đđ]*", re.U)
_DATE = re.compile(r"ngày\s+\d{1,2}(\s+tháng\s+\d{1,2}\s+năm\s+\d{4}|[/\-.]\d{1,2}[/\-.]\d{2,4})", re.I)
_QUOTED = re.compile(r"[“\"][^”\"]{3,200}[”\"]")
_NUM = re.compile(r"\d+([.,]\d+)*")
_DAN_Y = re.compile(r"(có|tham gia|cho|nêu)\s+(một số\s+)?ý\s+kiến(\s+[\wÀ-ỹđ]+){0,4}\s+(như\s+sau|cụ\s+thể)", re.I)
_DE_NGHI = re.compile(r"^(kính\s+)?(đề\s+nghị|kiến\s+nghị|đề\s+xuất)\b", re.I)
_SENT = re.compile(r"(?<=[.;:!?])\s+(?=[A-ZĐÀ-Ỹ])")
_HEADING = re.compile(r"^([IVX]+|\d+(\.\d+)*|[a-zđ])[.)]\s")


def generalize(s: str) -> str:
    s = _DATE.sub("ngày …", s)
    s = _REF.sub(lambda m: ("số " if m.group(1) else "") + "…", s)
    s = _QUOTED.sub("“…”", s)
    s = _NUM.sub("…", s)
    return re.sub(r"\s+", " ", s).strip()


def _key(s: str) -> str:
    return " ".join(unaccent(s).lower().split()[:12])


def body_paragraphs(body: str) -> list[str]:
    """Đoạn thân văn bản: sau khối "Kính gửi", trước khối "Nơi nhận"; bỏ tiêu đề in hoa, dòng thể thức."""
    lines = hanh_chinh.text_lines(body)
    start = 0
    for i, ln in enumerate(lines[:60]):
        if re.match(r"^\W*kính\s+gửi", ln, re.I):
            start = i + 1
            while start < len(lines) and (re.match(r"^\s*[-–+•]", lines[start]) or not lines[start]):
                start += 1
    end, _ = hanh_chinh.noi_nhan_block(lines)
    end = end if end > start else len(lines)
    out = []
    for ln in lines[start:end]:
        if len(ln) < 25 or ln.isupper():
            continue
        out.append(ln)
    return out


def harvest(body: str) -> dict[str, list[str]]:
    """Các câu mẫu của một văn bản theo nhóm."""
    paras = body_paragraphs(body)
    got: dict[str, list[str]] = defaultdict(list)
    if not paras:
        return got
    first = next((p for p in paras if not _HEADING.match(p)), "")
    if first:
        got["mo_dau"].append(_SENT.split(first)[0])
    last = paras[-1]
    got["ket_thuc"].append(_SENT.split(last)[-1])
    for p in paras:
        for s in _SENT.split(_HEADING.sub("", p)):
            if _DAN_Y.search(s):
                got["dan_y"].append(s)
            if _DE_NGHI.match(s):
                got["de_nghi"].append(s)
    return got


def build(items: list[tuple[str, str, str]]) -> dict:
    """items: [(loai, số hiệu, thân văn bản)] → {loai: {so_van_ban, data}}."""
    acc: dict[str, dict] = defaultdict(lambda: {"n": 0, "g": defaultdict(dict)})
    for loai, so_hieu, body in items:
        a = acc[loai]
        a["n"] += 1
        for grp, sents in harvest(body).items():
            seen_in_doc = set()
            for s in sents:
                s = nfc(s).strip()
                if len(s) < 20 or len(s) > 400:
                    continue
                mau = generalize(s)
                k = _key(mau)
                if k in seen_in_doc:
                    continue
                seen_in_doc.add(k)
                e = a["g"][grp].setdefault(k, {"mau": mau, "vi_du": s, "nguon": so_hieu, "so_lan": 0})
                e["so_lan"] += 1
                if len(mau) < len(e["mau"]):
                    e["mau"] = mau
    out = {}
    for loai, a in acc.items():
        data = {g: sorted(v.values(), key=lambda e: (-e["so_lan"], len(e["mau"])))[:MAX_PER_GROUP]
                for g, v in a["g"].items()}
        out[loai] = {"so_van_ban": a["n"], "data": data}
    return out


def rebuild() -> dict:
    """Thống kê lại bộ văn phong từ toàn bộ thẻ đã trích. Giữ trạng thái "ẩn" và ghi chú cán bộ đã đặt."""
    from services.ingest.models import Document

    with session() as s:
        rows = s.execute(select(KnowledgeCard.doc_id, KnowledgeCard.loai, KnowledgeCard.so_hieu, Document.path)
                         .join(Document, Document.doc_id == KnowledgeCard.doc_id)
                         .where(KnowledgeCard.status == THE_XONG, KnowledgeCard.ban_nhap.is_(False),
                                KnowledgeCard.khong_dung.is_(False))).all()
    items = []
    for _, loai, so_hieu, path in rows:
        try:
            _, body, _ = split_frontmatter(Path(path).read_text(encoding="utf-8"))
        except OSError:
            continue
        items.append((loai or "khac", so_hieu or "", body))
    res = build(items)
    with session() as s:
        for loai, r in res.items():
            sb = s.get(StyleBank, loai) or StyleBank(loai=loai)
            s.add(sb)
            hidden = {_key(e["mau"]) for es in (sb.data or {}).values() for e in es if e.get("an")}
            for es in r["data"].values():
                for e in es:
                    e["an"] = _key(e["mau"]) in hidden
            sb.so_van_ban, sb.data = r["so_van_ban"], r["data"]
    return {loai: r["so_van_ban"] for loai, r in res.items()}


def style_text(loai: str, per_group: int = 2) -> str:
    """Khối "MẪU CÂU ĐƠN VỊ HAY DÙNG" đưa vào chỉ thị soạn thảo, tham gia ý kiến (chỉ mẫu không bị ẩn)."""
    with session() as s:
        sb = s.get(StyleBank, loai)
        data = dict(sb.data or {}) if sb else {}
    rows = []
    for g, name in GROUPS.items():
        es = [e for e in data.get(g, []) if not e.get("an")][:per_group]
        if es:
            rows.append(f"- {name}: " + " | ".join(e["mau"] for e in es))
    if not rows:
        return ""
    return ("MẪU CÂU ĐƠN VỊ HAY DÙNG (học cách diễn đạt; dấu … là chỗ điền thông tin của văn bản đang soạn, "
            "không chép số liệu cũ):\n" + "\n".join(rows))
