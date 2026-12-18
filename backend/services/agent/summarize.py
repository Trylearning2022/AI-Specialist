"""Tác vụ TÓM TẮT VĂN BẢN chuyên sâu (bản 1.5.0) – tách khỏi "Phân tích văn bản".

Người dùng chỉ cần tóm tắt thì không chạy bộ tiêu chí ngành (20 lượt gọi mô hình, báo cáo dạng bảng). Tác vụ này
tập trung vào NỘI DUNG văn bản, đọc kỹ từng phần, viết tóm tắt theo đúng loại văn bản; cuối cùng có MỘT đoạn ngắn
về nội dung liên quan đến ngành.

    1 tiep_nhan  Tiếp nhận, chuyển đổi         chương trình  (MarkItDown / OCR docling; kiểm tra dấu độ mật)
    2 cau_truc   Cấu trúc, trích xuất           chương trình  (chia phần; loại văn bản; thời hạn, nhiệm vụ, viện dẫn)
    3 doc_phan   Đọc kỹ từng phần               mô hình       (ghi chép chi tiết từng phần; loại ý có số liệu lạ)
    4 tom_tat    Viết bản tóm tắt               mô hình       (bố cục theo loại văn bản – prompts/tom-tat-theo-loai.md)
    5 nganh      Nội dung liên quan đến ngành   chương trình  chọn đoạn theo từ khóa ngành → mô hình viết 1 đoạn
                                                              (không có đoạn liên quan → không gọi mô hình)
    6 hoan_thien Hoàn thiện, kiểm chứng         chương trình  (ghép bố cục; số liệu không có trong văn bản bị đánh dấu)

Điểm tinh chỉnh: prompts/tom-tat-*.md; AGENT_PART_TOKENS; SUMMARY_MAX_TOKENS (aicommon/config.py);
từ khóa ngành lấy từ các bộ tiêu chí skills/phan-tich-* (tu_khoa) – bổ sung từ khóa tại đó.
"""
import logging
import re

from aicommon.config import get_settings
from aicommon.llm import LLMError
from aicommon.resources import domain_context, glossary_hits, prompt
from aicommon.security import DO_MAT
from aicommon.text import nfc, numbers, truncate_tokens
from services.ingest.metadata import loai_tu_ky_hieu

from . import docs as D
from .analyze import expired_refs, keyword_hits
from .criteria import criteria_sets, get_criteria_set
from .runner import Ctx

log = logging.getLogger("agent.summarize")
S = get_settings()

PLAN = [("tiep_nhan", "Tiếp nhận, chuyển đổi văn bản"), ("cau_truc", "Nhận dạng loại văn bản, cấu trúc, thời hạn"),
        ("doc_phan", "Đọc kỹ từng phần"), ("tom_tat", "Viết bản tóm tắt"),
        ("nganh", "Nội dung liên quan đến ngành"), ("hoan_thien", "Hoàn thiện, kiểm chứng số liệu")]

# Nhóm loại văn bản → mục hướng dẫn trong prompts/tom-tat-theo-loai.md (## <nhóm>)
NHOM_LOAI = {"luat": "phap_quy", "phap_lenh": "phap_quy", "nghi_dinh": "phap_quy", "thong_tu": "phap_quy",
             "quyet_dinh": "phap_quy", "quy_dinh": "phap_quy", "huong_dan": "huong_dan", "ke_hoach": "ke_hoach",
             "bao_cao": "bao_cao", "su_co": "bao_cao", "cong_van": "cong_van", "to_trinh": "to_trinh",
             "bien_ban": "bao_cao", "nghi_quyet": "phap_quy", "chi_thi": "huong_dan", "thong_bao": "cong_van"}
TEN_LOAI = {"quyet_dinh": "Quyết định", "ke_hoach": "Kế hoạch", "cong_van": "Công văn", "huong_dan": "Hướng dẫn",
            "bao_cao": "Báo cáo", "thong_tu": "Thông tư", "nghi_dinh": "Nghị định", "to_trinh": "Tờ trình",
            "quy_dinh": "Quy định", "luat": "Luật", "phap_lenh": "Pháp lệnh", "bien_ban": "Biên bản", "su_co": "Báo cáo sự cố",
            "nghi_quyet": "Nghị quyết", "chi_thi": "Chỉ thị", "thong_bao": "Thông báo"}

PART_SCHEMA = {"type": "object", "properties": {
    "noi_dung": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
    "yeu_cau": {"type": "array", "maxItems": 6, "items": {"type": "string"}}}, "required": ["noi_dung", "yeu_cau"]}

# [TINH CHỈNH] Chọn đoạn liên quan đến ngành (chương trình, không gọi mô hình):
#   đoạn phải khớp ≥ MIN_HITS từ khóa khác nhau, hoặc 1 cụm từ khóa nhiều âm tiết ("mật mã cơ yếu");
#   lấy tối đa MAX_PASSAGES đoạn khớp nhiều nhất. Không đoạn nào đạt → ghi câu cố định, không gọi mô hình.
MIN_HITS = 2
MAX_PASSAGES = 5
KHONG_LIEN_QUAN = "Văn bản không có nội dung liên quan trực tiếp đến công tác cơ yếu, bảo mật thông tin, chứng thực số."


def doc_kind(meta: dict) -> str:
    """Loại văn bản: theo dòng tên loại (ingest.metadata.rule_based), nếu không có thì theo ký hiệu trong số hiệu."""
    if meta.get("loai") in TEN_LOAI:
        return meta["loai"]
    return loai_tu_ky_hieu(meta.get("so_hieu") or "") or "khac"


def type_guide(kind: str) -> str:
    """Hướng dẫn bố cục tóm tắt cho nhóm loại văn bản – mục "## <nhóm>" trong prompts/tom-tat-theo-loai.md."""
    nhom = NHOM_LOAI.get(kind, "khac")
    sec = {}
    cur = None
    for ln in prompt("tom-tat-theo-loai").splitlines():
        m = re.match(r"^##\s+([a-z_]+)\s*$", ln.strip())
        if m:
            cur = m.group(1)
            sec[cur] = []
        elif cur:
            sec[cur].append(ln)
    return "\n".join(sec.get(nhom) or sec.get("khac") or []).strip()


def sector_keywords() -> list[str]:
    """Từ khóa ngành = hợp các tu_khoa của mọi bộ tiêu chí phân tích (skills/phan-tich-*) – một nơi để bổ sung."""
    kws: list[str] = []
    for cs in criteria_sets():
        full = get_criteria_set(cs["name"])
        for c in (full or {}).get("items", []):
            kws += [str(k) for k in c.get("tu_khoa") or []]
    # từ khóa quá chung (xuất hiện trong mọi văn bản hành chính) không dùng để nhận diện nội dung ngành
    chung = {"chủ trì", "phối hợp", "thời hạn", "báo cáo kết quả", "trước ngày", "chậm nhất", "căn cứ", "hiệu lực",
             "kể từ ngày", "thay thế", "sửa đổi", "bãi bỏ", "mục đích", "phạm vi điều chỉnh", "đối tượng áp dụng",
             "người đứng đầu", "thẩm quyền", "chỉ đạo", "tổ chức thực hiện", "giao nhiệm vụ", "kinh phí", "ngân sách",
             "nhân lực", "bảo đảm", "khó khăn", "vướng mắc", "khẩn", "gấp", "kết nối", "cấp độ", "triển khai",
             "đánh giá", "cung cấp", "trang bị", "mất", "lộ", "công khai", "nơi làm việc"}
    return [k for k in dict.fromkeys(nfc(k).strip() for k in kws) if k and k.lower() not in chung]


def sector_passages(doc: D.Doc, keywords: list[str]) -> list[tuple[list[str], dict]]:
    out = []
    for p in D.passages(doc, 400):
        hits = keyword_hits(keywords, nfc(p["text"]).lower())
        if len(hits) >= MIN_HITS or any(" " in h.strip() for h in hits):
            out.append((hits, p))
    out.sort(key=lambda x: -len(x[0]))
    return out[:MAX_PASSAGES]


def flag_numbers(md: str, allowed: str, ctx: Ctx, where: str) -> str:
    """Dòng có số liệu không có trong văn bản gốc → giữ nguyên nhưng gắn nhãn cần đối chiếu (không âm thầm xóa)."""
    have = numbers(allowed) | {str(i) for i in range(0, 32)}
    out, n = [], 0
    for ln in md.splitlines():
        body = re.sub(r"^\s*(#+\s*)?([IVX]+|\d+(\.\d+)*)[.)]\s", " ", ln)
        if numbers(body) - have:
            ln, n = ln.rstrip() + " *(số liệu cần đối chiếu)*", n + 1
        out.append(ln)
    if n:
        ctx.warn(f"{where}: {n} dòng có số liệu không tìm thấy trong văn bản – đã đánh dấu cần đối chiếu.")
    return "\n".join(out)


def _strip_heading(md: str) -> str:
    """Bỏ tiêu đề cấp 1 mô hình tự thêm (bố cục do chương trình dựng)."""
    return re.sub(r"^\s*#\s+[^\n]*\n+", "", md.strip()).strip()


def run(ctx: Ctx):
    ctx.plan(PLAN)
    inp, st = ctx.input, ctx.state
    yeu_cau = (inp.get("yeu_cau") or "").strip()

    # ---------------------------------------------------------------- 1. Tiếp nhận
    if not ctx.done("tiep_nhan"):
        with ctx.step("tiep_nhan", "Đang chuyển đổi văn bản sang dạng có cấu trúc…") as h:
            if inp.get("upload_id"):
                doc = D.load_upload(inp["upload_id"], inp["filename"], inp["path"])
            elif inp.get("doc_id"):
                doc = D.load_registered(ctx.user, inp["doc_id"], "VB")
            else:
                doc = D.Doc("VB", inp.get("ten") or "Văn bản dán trực tiếp", inp.get("text", ""), {})
            if len(doc.markdown.strip()) < 80:
                raise ValueError("Văn bản quá ngắn hoặc không đọc được nội dung để tóm tắt.")
            lv = D.doc_level(doc)  # dấu độ mật đầu văn bản, ký hiệu "M" trong khối Nơi nhận
            if lv > S.system_max_clearance or lv > ctx.user.clearance:
                raise PermissionError(f"Văn bản mang dấu độ mật “{DO_MAT.get(lv, lv)}” vượt cấp độ được phép xử lý.")
            for w in doc.warnings:
                ctx.warn(w)
            stats = D.doc_stats(doc)
            h.out(f"{stats['so_trang_uoc_tinh']} trang (ước tính) · {stats['token']:,} token".replace(",", "."))
            ctx.save_state(doc={"title": doc.title, "markdown": doc.markdown, "meta": doc.meta}, stats=stats)
    doc = D.Doc("VB", st["doc"]["title"], st["doc"]["markdown"], st["doc"]["meta"])

    # ---------------------------------------------------------------- 2. Cấu trúc (chương trình)
    if not ctx.done("cau_truc"):
        with ctx.step("cau_truc", "Đang nhận dạng loại văn bản, chia phần…") as h:
            kind = doc_kind(doc.meta)
            ps = D.parts(doc)
            dl, asg, refs = D.deadlines(doc), D.assignments(doc), D.references(doc)
            h.out(f"{TEN_LOAI.get(kind, 'Văn bản')} · {len(ps)} phần · {len(asg)} nhiệm vụ · {len(dl)} mốc thời hạn")
            ctx.save_state(kind=kind, parts=ps, deadlines=dl, assignments=asg, refs=refs)
    kind = st["kind"]
    guide = type_guide(kind)
    ten_loai = TEN_LOAI.get(kind, "Văn bản")

    # ---------------------------------------------------------------- 3. Đọc kỹ từng phần (mô hình)
    if not ctx.done("doc_phan"):
        with ctx.step("doc_phan") as h:
            notes = st.get("notes", [])
            done_no = {n["no"] for n in notes}
            ps = st["parts"]
            sys_p = prompt("tom-tat-phan") + (f"\n\nTRỌNG TÂM NGƯỜI DÙNG YÊU CẦU: {yeu_cau}" if yeu_cau else "")
            todo = [p for p in ps if p["no"] not in done_no]
            order = {p["no"]: i for i, p in enumerate(ps)}

            def read(p):  # luồng phụ: chỉ gọi mô hình, lọc số liệu (không ghi trạng thái)
                i = order[p["no"]]
                try:
                    out = ctx.llm_json([{"role": "system", "content": sys_p},
                                        {"role": "user", "content": f"VĂN BẢN: {ten_loai} – {doc.title}\nVỊ TRÍ: {p['breadcrumb']}\n"
                                                                    f"NỘI DUNG:\n{p['text']}"}],
                                       PART_SCHEMA, task="tom-tat-phan", max_tokens=900)
                except LLMError as e:
                    ctx.warn(f"Không đọc được phần {i + 1} ({e}); phần này không có trong bản tóm tắt.")
                    return None
                have = numbers(p["text"])
                nd = [str(x).strip() for x in out.get("noi_dung", []) if str(x).strip()]
                yc = [str(x).strip() for x in out.get("yeu_cau", []) if str(x).strip()]
                bad = [x for x in nd + yc if numbers(x) - have]
                if bad:
                    ctx.warn(f"Phần {i + 1}: đã loại {len(bad)} ý có số liệu không có trong văn bản.")
                return {"no": p["no"], "breadcrumb": p["breadcrumb"],
                        "noi_dung": [x for x in nd if x not in bad], "yeu_cau": [x for x in yc if x not in bad]}

            def done(_i, p, note):  # luồng chính: lưu từng phần – chạy lại tiếp từ phần chưa đọc
                if note:
                    notes.append(note)
                    notes.sort(key=lambda n: order.get(n["no"], 0))
                    ctx.save_state(notes=notes)
                h.sub(len(notes), len(ps), f"Đã đọc {len(notes)}/{len(ps)} phần (song song {S.agent_llm_concurrency} phần một lúc)")

            h.sub(len(notes), len(ps), f"Đang đọc {len(todo)} phần…")
            ctx.llm_map(todo, read, done)
            h.out(f"{len(notes)}/{len(ps)} phần · {sum(len(n['noi_dung']) + len(n['yeu_cau']) for n in notes)} ý")
            ctx.save_state(notes=notes)

    # ---------------------------------------------------------------- 4. Viết bản tóm tắt (mô hình)
    if not ctx.done("tom_tat"):
        with ctx.step("tom_tat", "Đang viết bản tóm tắt theo bố cục của loại văn bản…") as h:
            notes = st.get("notes", [])
            joined = "\n\n".join(f"[Phần {n['no']} – {n['breadcrumb']}]\n" + "\n".join(f"- {y}" for y in n["noi_dung"])
                                 + ("\n" + "\n".join(f"- (Yêu cầu) {y}" for y in n["yeu_cau"]) if n["yeu_cau"] else "")
                                 for n in notes)
            joined = truncate_tokens(joined, 9000)
            n_parts = max(1, len(st["parts"]))
            budget = min(S.summary_max_tokens, 500 + 180 * n_parts)
            m = doc.meta
            head = (f"LOẠI VĂN BẢN: {ten_loai}\nTÊN: {doc.title}\nSỐ, KÝ HIỆU: {m.get('so_hieu') or 'không rõ'}\n"
                    f"NGÀY BAN HÀNH: {m.get('ngay_ban_hanh') or 'không rõ'}")
            sys_p = prompt("tom-tat-tong") + (f"\n\nBỐ CỤC THEO LOẠI VĂN BẢN ({ten_loai}):\n{guide}" if guide else "")
            if yeu_cau:
                sys_p += f"\n\nTRỌNG TÂM NGƯỜI DÙNG YÊU CẦU (trình bày kỹ hơn): {yeu_cau}"
            text = ""
            if notes:
                try:
                    text = ctx.llm_text([{"role": "system", "content": sys_p},
                                         {"role": "user", "content": f"{head}\n\nGHI CHÉP TỪNG PHẦN:\n{joined}"}],
                                        task="tom-tat-tong", max_tokens=budget, temperature=0.2)
                except LLMError as e:
                    ctx.warn(f"Không viết được bản tóm tắt liền mạch ({e}); dùng ghi chép từng phần.")
            if not text.strip():  # dự phòng: ghi chép từng phần theo vị trí
                text = "\n\n".join(f"**{n['breadcrumb']}**\n\n" + "\n".join(f"- {y}" for y in n["noi_dung"] + n["yeu_cau"])
                                   for n in notes if n["noi_dung"] or n["yeu_cau"]) or "(Chưa tóm tắt được nội dung.)"
            text = flag_numbers(_strip_heading(text), doc.markdown, ctx, "Bản tóm tắt")
            h.out(f"{len(text.split())} từ")
            ctx.save_state(summary=text)

    # ---------------------------------------------------------------- 5. Nội dung liên quan đến ngành
    if not ctx.done("nganh"):
        with ctx.step("nganh", "Đang dò đoạn văn có nội dung liên quan đến ngành…") as h:
            kws = sector_keywords()
            found = sector_passages(doc, kws)
            exp = expired_refs(doc.markdown, st.get("refs", []))
            lines_exp = [f"Văn bản còn viện dẫn **{x.get('ten') or k}** – đã hết hiệu lực từ {x.get('het_hieu_luc_tu', '')}, "
                         f"thay bằng {x.get('thay_the_boi', '')} ({x.get('can_cu', '')})." for k, x in exp.items()]
            para = ""
            if found:
                src = "\n\n".join(f"[Đoạn {j + 1}] ({p['breadcrumb']}) – từ khóa: {', '.join(hits[:6])}\n"
                                  f"{truncate_tokens(p['text'], 400)}" for j, (hits, p) in enumerate(found))
                sys_p = prompt("tom-tat-nganh")
                dctx = domain_context()  # điều, khoản trong bối cảnh ngành được phép nêu (kể cả số hiệu điều luật)
                if dctx:
                    sys_p += "\n\n" + dctx
                terms = glossary_hits(" ".join(p["text"] for _, p in found))
                if terms:
                    sys_p += "\n\nTHUẬT NGỮ:\n" + "\n".join(f"- {t}: {d}" for t, d in terms)
                try:
                    para = ctx.llm_text([{"role": "system", "content": sys_p},
                                         {"role": "user", "content": f"VĂN BẢN: {ten_loai} – {doc.title}\n\n"
                                                                     f"TÓM TẮT:\n{truncate_tokens(st.get('summary', ''), 1200)}\n\n"
                                                                     f"CÁC ĐOẠN CÓ NỘI DUNG LIÊN QUAN ĐẾN NGÀNH:\n{src}"}],
                                        task="tom-tat-nganh", max_tokens=600, temperature=0.2)
                except LLMError as e:
                    ctx.warn(f"Không viết được đoạn phân tích ngành ({e}); chỉ liệt kê vị trí liên quan.")
                para = _strip_heading(para)
                if para:
                    para = flag_numbers(para, doc.markdown + " " + dctx, ctx, "Nội dung liên quan đến ngành")
                if not para:
                    para = "Các phần có nội dung liên quan đến ngành: " + "; ".join(p["breadcrumb"] for _, p in found) + "."
            else:
                para = KHONG_LIEN_QUAN
            h.out(f"{len(found)} đoạn liên quan" + (f" · {len(exp)} căn cứ hết hiệu lực" if exp else "")
                  if found or exp else "Không có nội dung liên quan")
            ctx.save_state(sector={"text": para, "vi_tri": [p["breadcrumb"] for _, p in found],
                                   "tu_khoa": sorted({k for hits, _ in found for k in hits}), "het_hieu_luc": lines_exp})

    # ---------------------------------------------------------------- 6. Hoàn thiện
    with ctx.step("hoan_thien", "Đang ghép bản tóm tắt, kiểm tra số liệu…") as h:
        md = build(doc, st, ten_loai, ctx.user.name or ctx.user.username)
        stray = sorted(numbers(re.sub(r"(?m)^\s*(#+\s*)?[IVX\d]+[.)]\s", " ", md)) - numbers(doc.markdown)
                       - numbers(domain_context()) - numbers(str(st.get("stats", {}))) - {str(i) for i in range(0, 32)})
        h.out("Đạt" if not stray else f"{len(stray)} số liệu cần đối chiếu")
    ctx.finish(md, {"kind_vb": kind, "summary": st.get("summary"), "sector": st.get("sector"),
                    "deadlines": st.get("deadlines"), "assignments": st.get("assignments"),
                    "stats": st.get("stats"), "meta": doc.meta})
    # 1.6.0: yêu cầu ban đầu có phân tích, đánh giá → tạo tác vụ phân tích tiếp (dùng lại kết quả tóm tắt)
    from .followup import after_summary
    after_summary(ctx.id, ctx.user, inp)


def _esc(s: str) -> str:
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def build(doc: D.Doc, st: dict, ten_loai: str, author: str) -> str:
    """Bố cục do CHƯƠNG TRÌNH dựng: thông tin văn bản → tóm tắt → nhiệm vụ, thời hạn → nội dung liên quan đến ngành."""
    m = doc.meta
    info = [x for x in (ten_loai if ten_loai != "Văn bản" else "", m.get("so_hieu") and f"số {m['so_hieu']}",
                        m.get("ngay_ban_hanh") and f"ngày {m['ngay_ban_hanh']}",
                        f"khoảng {st.get('stats', {}).get('so_trang_uoc_tinh', '?')} trang") if x]
    L = [f"# Tóm tắt: {doc.title}", "", f"*{' · '.join(info)}*", "", "## I. Tóm tắt nội dung", "", st.get("summary", "").strip(), ""]
    asg, dl = st.get("assignments", []), st.get("deadlines", [])
    if asg or dl:
        L += ["## II. Nhiệm vụ, thời hạn (trích từ văn bản)", ""]
        if asg:
            L += ["| Chủ thể | Nhiệm vụ | Vị trí |", "|---|---|---|"]
            L += [f"| {_esc(a['chu_the'])} | {_esc(a['cau'])} | {_esc(a['vi_tri'])} |" for a in asg[:15]]
            L.append("")
        if dl:
            L += ["**Mốc thời gian, thời hạn:**", ""] + [f"- {', '.join(d['moc'])} — {d['cau']} *({d['vi_tri']})*" for d in dl[:12]]
            L.append("")
    sec = st.get("sector") or {}
    L += [f"## {'III' if (asg or dl) else 'II'}. Nội dung liên quan đến ngành", "", sec.get("text") or KHONG_LIEN_QUAN, ""]
    L += [f"- {x}" for x in sec.get("het_hieu_luc") or []]
    if sec.get("het_hieu_luc"):
        L.append("")
    L += ["---", f"*Bản tóm tắt do trợ lý AI nội bộ hỗ trợ lập theo yêu cầu của {author}; là tài liệu tham khảo, "
                 "cần đối chiếu văn bản gốc trước khi sử dụng.*"]
    return "\n".join(L)
