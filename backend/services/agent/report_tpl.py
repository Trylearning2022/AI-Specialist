"""Đọc BỐ CỤC mẫu báo cáo do người dùng đưa lên (1.6.0) – chương trình, không gọi mô hình.

Mẫu báo cáo của đơn vị thường là tệp .docx: phần đầu (quốc hiệu, tên cơ quan, "BÁO CÁO", trích yếu), các mục đánh số
(I., II.; 1., 2.; 1.1.; a); "Phần I", "Mục 1") – nhiều khi KHÔNG dùng kiểu Heading của Word mà chỉ in đậm – kèm lời
hướng dẫn trong ngoặc ("(Nêu kết quả …)"), phần cuối (Nơi nhận, chức vụ người ký).

    parse(md) → {"dau": [dòng phần đầu], "muc": [{ma, tieu_de, cap, huong_dan, la}], "cuoi": [dòng phần cuối]}
        ma        M1, M2… – mã mục để mô hình xếp nội dung vào đúng mục
        cap       1, 2, 3… – cấp đề mục (dựng lại tiêu đề Markdown khi ghép báo cáo)
        la        True: mục lá (được điền nội dung); mục có mục con chỉ giữ tiêu đề, trừ khi có hướng dẫn riêng
"""
import re

_MD_H = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_BOLD = re.compile(r"^\*\*(.+?)\*\*:?\s*$")
# cấp theo kiểu đánh số: Phần/Chương → I. II. → A. B. → 1. 2. → 1.1. → a) b) / - …
_NUM = [
    (1, re.compile(r"^(PHẦN|Phần|CHƯƠNG|Chương|MỤC|Mục)\s+([IVXLC]+|\d+|thứ\s+\w+)\b[.:]?\s*")),
    (1, re.compile(r"^([IVXLC]+)[.)]\s+")),
    (2, re.compile(r"^([A-ZĐ])[.)]\s+")),
    (2, re.compile(r"^(\d{1,2})[.)]\s+")),
    (3, re.compile(r"^(\d{1,2}\.\d{1,2})\.?\s+")),
    (4, re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{1,2})\.?\s+")),
    (4, re.compile(r"^([a-zđ])[)]\s+")),
]
_CLOSE = re.compile(r"^\**\s*(Nơi nhận|NƠI NHẬN)\b")
_TITLE_WORDS = re.compile(r"^(BÁO CÁO|Báo cáo|V/v|Về việc|Kính gửi|CỘNG HÒA|Độc lập|[A-ZĐ ]{4,}$)")


def _plain(s: str) -> str:
    s = re.sub(r"[*_`]+", "", s).strip()
    return re.sub(r"\s+", " ", s)


def _heading(line: str) -> tuple[int, str] | None:
    """(cấp, tiêu đề) nếu dòng là đề mục của mẫu."""
    s = line.strip()
    if not s or len(s) > 180:
        return None
    m = _MD_H.match(s)
    if m:
        return len(m.group(1)), _plain(m.group(2))
    t = _plain(_BOLD.match(s).group(1)) if _BOLD.match(s) else _plain(s)
    bold = bool(_BOLD.match(s))
    for cap, rx in _NUM:
        if rx.match(t):
            # đoạn văn dài đánh số (nội dung, không phải đề mục): câu dài, kết thúc bằng dấu chấm/chấm phẩy, không in đậm
            if not bold and (len(t) > 120 or (t.endswith((".", ";")) and len(t.split()) > 14)):
                return None
            return cap, t
    if bold and len(t.split()) <= 16 and not t.endswith((".", ";", ",")):
        return 2, t
    if t.isupper() and 2 <= len(t.split()) <= 14 and not _TITLE_WORDS.match(t):
        return 1, t
    return None


def parse(md: str) -> dict:
    lines = [ln.rstrip() for ln in (md or "").splitlines()]
    dau, muc, cuoi = [], [], []
    cur = None
    closing = False

    def strong(ln: str, h: tuple[int, str]) -> bool:  # đề mục Markdown hoặc đánh số (chắc chắn là đề mục)
        return bool(_MD_H.match(ln.strip())) or any(rx.match(h[1]) for _, rx in _NUM)
    # mẫu có đề mục đánh số/Markdown: phần đầu kéo dài tới đề mục loại đó đầu tiên (dòng in đậm, IN HOA ở đầu – "BÁO CÁO",
    # tên cơ quan – thuộc phần đầu); mẫu chỉ có đề mục in đậm: bỏ qua các dòng tiêu đề văn bản ở đầu
    strict = any((h := _heading(ln)) and strong(ln, h) for ln in lines)
    for ln in lines:
        if closing:
            cuoi.append(ln)
            continue
        if _CLOSE.match(ln.strip()):
            closing = True
            cuoi.append(ln)
            continue
        h = _heading(ln)
        if h and not muc and not strong(ln, h) and (strict or _TITLE_WORDS.match(h[1]) or not _BOLD.match(ln.strip())):
            h = None
        if h:
            cur = {"ma": f"M{len(muc) + 1}", "cap": h[0], "tieu_de": h[1], "huong_dan": ""}
            muc.append(cur)
        elif cur is None:
            dau.append(ln)
        elif ln.strip() and not re.fullmatch(r"[.…\s_-]+", ln.strip()):
            g = _plain(ln.strip("-•* "))
            cur["huong_dan"] = (cur["huong_dan"] + " " + g).strip()[:600]
    # mục lá = không có mục con (mục ngay sau có cấp sâu hơn); mục lớn chỉ giữ tiêu đề, nội dung xếp vào mục con
    for i, m in enumerate(muc):
        nxt = muc[i + 1] if i + 1 < len(muc) else None
        m["la"] = not (nxt and nxt["cap"] > m["cap"])
    while dau and not dau[-1].strip():
        dau.pop()
    return {"dau": dau, "muc": muc, "cuoi": cuoi}


def from_titles(titles: list[dict]) -> dict:
    """Bố cục từ danh sách mục [{tieu_de, huong_dan}] (mô hình đề xuất, hoặc mặc định)."""
    muc = [{"ma": f"M{i + 1}", "cap": 2, "tieu_de": _plain(str(t.get("tieu_de", ""))), "huong_dan": _plain(str(t.get("huong_dan", ""))),
            "la": True} for i, t in enumerate(titles) if str(t.get("tieu_de", "")).strip()]
    return {"dau": [], "muc": muc, "cuoi": []}


DEFAULT = [{"tieu_de": "1. Tình hình chung", "huong_dan": "Bối cảnh, đặc điểm tình hình trong kỳ"},
           {"tieu_de": "2. Kết quả thực hiện", "huong_dan": "Kết quả nổi bật theo từng mặt công tác, số liệu"},
           {"tieu_de": "3. Tồn tại, hạn chế và nguyên nhân", "huong_dan": ""},
           {"tieu_de": "4. Phương hướng, nhiệm vụ thời gian tới", "huong_dan": ""},
           {"tieu_de": "5. Kiến nghị, đề xuất", "huong_dan": ""}]


def outline_text(tpl: dict) -> str:
    """Danh sách mục đưa vào chỉ thị cho mô hình: mã – tiêu đề (hướng dẫn)."""
    return "\n".join(f"{m['ma']} – {'  ' * max(0, m['cap'] - 1)}{m['tieu_de']}" + (f" (hướng dẫn: {m['huong_dan'][:200]})" if m["huong_dan"] else "")
                     + ("" if m["la"] else " [mục lớn – xếp nội dung vào mục con]") for m in tpl["muc"])


def assemble(tpl: dict, bodies: dict[str, str], title: str) -> str:
    """Ghép báo cáo: phần đầu của mẫu (giữ nguyên) → đề mục theo cấp + nội dung từng mục → phần cuối của mẫu."""
    out = []
    dau = [ln for ln in tpl["dau"]]
    if dau:
        out += dau + [""]
    else:
        out += [f"# {title}", ""]
    base = min((m["cap"] for m in tpl["muc"]), default=1)
    for m in tpl["muc"]:
        lv = min(6, 2 + m["cap"] - base)
        out += [f"{'#' * lv} {m['tieu_de']}", ""]
        body = (bodies.get(m["ma"]) or "").strip()
        if body:
            out += [body, ""]
    if tpl["cuoi"]:
        out += [""] + tpl["cuoi"]
    return "\n".join(out).strip() + "\n"
