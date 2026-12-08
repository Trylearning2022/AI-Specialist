"""Nhận dạng THỂ THỨC văn bản hành chính bằng CHƯƠNG TRÌNH (không gọi mô hình) – bản 1.5.0.

Theo Nghị định 30/2020/NĐ-CP về công tác văn thư, phần đầu và phần cuối văn bản có vị trí cố định:
    Số, ký hiệu · V/v (trích yếu công văn) · Kính gửi · … · Nơi nhận (góc dưới bên trái) · chức vụ, họ tên người ký.

Ký hiệu độ mật của đơn vị: chữ "M" ĐỨNG RIÊNG MỘT DÒNG trong khối Nơi nhận (góc dưới bên trái) → văn bản Mật.
Chỉ nhận khi dòng "M" nằm SAU dòng "Nơi nhận" và trong phạm vi khối này, để không nhầm với chữ M ở chỗ khác.

Với .docx, đọc thẳng các đoạn (paragraph) trong word/document.xml – kể cả trong bảng: khối Nơi nhận thường nằm
trong ô trái của bảng chữ ký, bộ chuyển Markdown nối các dòng trong ô thành một dòng nên không còn thấy dòng "M"
riêng. Tệp .doc được chuyển sang .docx (LibreOffice) trước khi đọc. Tệp khác: đọc theo dòng của Markdown.
"""
import io
import re
import zipfile
from html import unescape

from aicommon.text import nfc

# số dòng tối đa của khối Nơi nhận (danh sách nơi nhận + dòng Lưu + ký hiệu M)
MAX_NOI_NHAN = 30
_NOI_NHAN = re.compile(r"^\W*nơi\s+nhận\b", re.I)
_M_LINE = re.compile(r"^[\s\-*+|>]*M[\s.]*$")       # "M", "M.", "- M" – đứng riêng một dòng
_KINH_GUI = re.compile(r"^\W*kính\s+gửi\s*[:：]?\s*(.*)$", re.I)
_VV = re.compile(r"^\W*(V/v|Về việc)\b\s*[:.]?\s*(.+)$", re.I)
_ITEM = re.compile(r"^\s*[-–+•]\s*(.+?)\s*[;.,]?\s*$")
_LUU = re.compile(r"^\s*[-–+•]?\s*lưu\s*[:：]?\s*(.*)$", re.I)
_CHUC_VU = re.compile(r"^(KT\.|TL\.|TM\.|TUQ\.|Q\.|P\.)?\s*[A-ZĐÀ-Ỹ ,.]*(GIÁM ĐỐC|TRƯỞNG|CHỦ NHIỆM|TƯ LỆNH|CHÍNH ỦY|"
                      r"THỦ TRƯỞNG|CHỦ TỊCH|BỘ TRƯỞNG|CHÁNH VĂN PHÒNG|PHÓ|CHỈ HUY)[A-ZĐÀ-Ỹ ,.]*$")
_NAME = re.compile(r"^(?:[A-ZĐÀ-Ỹ][a-zđà-ỹ]+|[A-ZĐÀ-Ỹ]{2,})(?:\s+(?:[A-ZĐÀ-Ỹ][a-zđà-ỹ]+|[A-ZĐÀ-Ỹ]{2,})){1,4}$")
_P = re.compile(r"<w:p[ >].*?</w:p>|<w:p/>", re.S)
_T = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:(br|cr)\b[^>]*/>|<w:tab/>")


def docx_lines(data: bytes) -> list[str]:
    """Các dòng của tệp .docx theo thứ tự trong văn bản, kể cả trong bảng; ngắt dòng mềm (Shift+Enter) tách dòng."""
    try:
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError):
        return []
    out: list[str] = []
    for p in _P.finditer(xml):
        cur = []
        for m in _T.finditer(p.group(0)):
            if m.group(1) is not None:
                cur.append(unescape(m.group(1)))
            elif m.group(2):
                out.append("".join(cur))
                cur = []
            else:
                cur.append(" ")
        out.append("".join(cur))
    return [nfc(x).strip() for x in out]


def text_lines(md: str) -> list[str]:
    """Dòng của Markdown/văn bản thường, bỏ ký hiệu định dạng đơn giản (**, #, |)."""
    return [nfc(re.sub(r"^[#>\s]+|\*\*|__|^\||\|$", "", ln)).strip() for ln in md.splitlines()]


def noi_nhan_block(lines: list[str]) -> tuple[int, list[str]]:
    """Vị trí dòng "Nơi nhận" CUỐI CÙNG (khối ở cuối văn bản) và các dòng thuộc khối đó."""
    idx = [i for i, ln in enumerate(lines) if _NOI_NHAN.match(ln)]
    if not idx:
        return -1, []
    i = idx[-1]
    block = []
    first = re.sub(r"^\W*nơi\s+nhận\s*[:：]?\s*", "", lines[i], flags=re.I)
    if first:
        block.append(first)
    for ln in lines[i + 1:i + 1 + MAX_NOI_NHAN]:
        if _CHUC_VU.match(ln) or _NAME.match(ln) and not _ITEM.match(ln):
            break  # sang khối chữ ký (ô phải của bảng)
        block.append(ln)
    return i, block


def m_marked(lines: list[str]) -> bool:
    """Có ký hiệu "M" đứng riêng một dòng trong khối Nơi nhận không."""
    _, block = noi_nhan_block(lines)
    return any(_M_LINE.match(ln) for ln in block)


def parse(lines: list[str]) -> dict:
    """Thể thức: kinh_gui (nơi nhận chính), trich_yeu (V/v), noi_nhan, luu, chuc_vu_ky, nguoi_ky, do_mat (theo ký hiệu M).
    Trường không nhận dạng được thì không có trong kết quả."""
    out: dict = {}
    head = lines[:80]
    for i, ln in enumerate(head):
        m = _VV.match(ln)
        if m and "trich_yeu" not in out:
            ty = m.group(2).strip()
            nxt = head[i + 1] if i + 1 < len(head) else ""
            # trích yếu dài xuống dòng: dòng sau ngắn, không phải "Kính gửi", không phải tiêu đề in hoa
            if nxt and len(ty) < 120 and not _KINH_GUI.match(nxt) and not nxt.isupper() and len(nxt) < 120 \
                    and not re.match(r"^\W*(căn cứ|thực hiện|ngày|số)\b", nxt, re.I):
                ty = f"{ty} {nxt}"
            out["trich_yeu"] = ty[:300]
        m = _KINH_GUI.match(ln)
        if m and "kinh_gui" not in out:
            ds = [m.group(1).strip(" .;:")] if m.group(1).strip(" .;:") else []
            for nx in head[i + 1:i + 12]:
                it = _ITEM.match(nx)
                if not it:
                    break
                ds.append(it.group(1).strip(" .;:"))
            if ds:
                out["kinh_gui"] = [x for x in ds if x][:12]
    i, block = noi_nhan_block(lines)
    if i >= 0:
        nn, luu = [], ""
        for ln in block:
            if _M_LINE.match(ln):
                continue
            lm = _LUU.match(ln)
            if lm:
                luu = lm.group(1).strip(" .;")
                continue
            it = _ITEM.match(ln)
            if it:
                nn.append(it.group(1).strip(" .;:"))
        if nn:
            out["noi_nhan"] = nn[:30]
        if luu:
            out["luu"] = luu[:120]
        if any(_M_LINE.match(ln) for ln in block):
            out["do_mat"] = 1
        tail = [ln for ln in lines[i + 1:] if ln]
        cv = next((ln for ln in tail if _CHUC_VU.match(ln)), "")
        if cv:
            out["chuc_vu_ky"] = cv[:150]
        names = [ln for ln in tail[-6:] if _NAME.match(ln) and not _CHUC_VU.match(ln) and not ln.isupper()]
        if names:
            out["nguoi_ky"] = names[-1][:80]
    return out


def from_docx(data: bytes) -> dict:
    return parse(docx_lines(data))


def from_text(md: str) -> dict:
    return parse(text_lines(md))
