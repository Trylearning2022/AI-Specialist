"""Tác vụ PHÂN TÍCH VĂN BẢN MỚI: tóm tắt và chỉ ra các vấn đề liên quan đến ngành, có căn cứ.

Kế hoạch (cố định, chạy nền, hiển thị tiến trình từng bước):

    1 tiep_nhan   Tiếp nhận, chuyển đổi       chương trình  (MarkItDown / OCR docling; kiểm tra dấu độ mật)
    2 cau_truc    Cấu trúc, trích xuất         chương trình  (chia phần; thời hạn, nhiệm vụ, văn bản viện dẫn)
    3 tom_tat     Tóm tắt từng phần, toàn văn  mô hình       (map từng phần → reduce; loại ý có số liệu lạ)
    4 doi_chieu   Đối chiếu cơ sở tri thức      chương trình  (kho văn bản chuẩn: viện dẫn, hiệu lực; tài liệu liên quan)
    5 tieu_chi    Áp bộ tiêu chí ngành          mô hình       (mỗi tiêu chí: tìm đoạn liên quan → nhận định có trích dẫn;
                                                               không có đoạn liên quan → "không đề cập", không gọi mô hình)
    5b nhan_dinh  Nhận định, đề xuất (1.5.0)    mô hình       (một lượt: lập luận theo điều luật [L] tra từ kho văn bản chuẩn
                                                               và tiền lệ [T] – thẻ tri thức kho văn bản đã ban hành;
                                                               chương trình loại nhãn không có thật, đánh dấu số liệu lạ)
    6 bao_cao     Lập báo cáo theo mẫu          chương trình  (nhận định chung → vấn đề trọng tâm, đề xuất → nhiệm vụ →
                                                               đối chiếu → lưu ý; bảng tiêu chí và nguồn ở phụ lục)
    7 kiem_chung  Kiểm chứng                   chương trình  (trích dẫn có thật trong văn bản; số liệu có nguồn)

Điểm tinh chỉnh: AGENT_PART_TOKENS, AGENT_MAX_CRITERIA (aicommon/config.py); bộ tiêu chí trong skills/phan-tich-*;
chỉ thị prompts/phan-tich-*.md.
"""
import logging
import re

from aicommon.config import get_settings
from aicommon.internal import ServiceError, SyncSvc
from aicommon.llm import LLMError
from aicommon.resources import domain_context, expired_laws, glossary_hits, prompt
from aicommon.security import DO_MAT
from aicommon.text import nfc, numbers, truncate_tokens

from . import docs as D
from .criteria import get_criteria_set
from .runner import Ctx
from .tien_le import ref_md

log = logging.getLogger("agent.analyze")
S = get_settings()
MUC_DO = {"cao": "Cao", "trung_binh": "Trung bình", "thap": "Thấp"}
# [TINH CHỈNH] Lọc tiêu chí trước khi gọi mô hình (tiết kiệm thời gian trên CPU):
#   - tiêu chí có tu_khoa: văn bản phải chứa ≥ 2 từ khóa khác nhau, hoặc 1 cụm từ khóa nhiều âm tiết ("chứng thư số");
#     so khớp CÓ DẤU, trọn từ (âm tiết đơn không dấu như "mat" trùng quá nhiều từ khác nghĩa);
#   - tiêu chí không có tu_khoa: điểm BM25 của đoạn liên quan nhất ≥ MIN_RELEVANCE.
# Không đạt → "không đề cập", không gọi mô hình. Nới lỏng nếu báo cáo bỏ sót vấn đề; siết lại nếu nhận định gượng ép.
MIN_RELEVANCE = 6.0
MIN_KEYWORD_HITS = 2


def keyword_hits(keywords: list[str], text_lower: str) -> list[str]:
    return [k for k in keywords if re.search(r"(?<![\wÀ-ỹđ])" + re.escape(nfc(k).lower()) + r"(?![\wÀ-ỹđ])", text_lower)]


def relevant(c: dict, doc_lower: str, top: list) -> bool:
    if c["id"] == "yc":
        return True  # câu hỏi riêng của người dùng: luôn trả lời
    if c["tu_khoa"]:
        hits = keyword_hits(c["tu_khoa"], doc_lower)
        return len(hits) >= MIN_KEYWORD_HITS or any(" " in h.strip() for h in hits)
    return bool(top) and top[0][0] >= MIN_RELEVANCE

PLAN = [("tiep_nhan", "Tiếp nhận, chuyển đổi văn bản"), ("cau_truc", "Phân tích cấu trúc, trích xuất thời hạn, nhiệm vụ"),
        ("tom_tat", "Tóm tắt từng phần và toàn văn"), ("doi_chieu", "Đối chiếu cơ sở tri thức của đơn vị"),
        ("tieu_chi", "Áp bộ tiêu chí phân tích của ngành"),
        ("nhan_dinh", "Nhận định, đề xuất theo luật và tiền lệ của đơn vị"),
        ("bao_cao", "Lập báo cáo phân tích"), ("kiem_chung", "Kiểm chứng trích dẫn, số liệu")]
# 1.5.0: bước nhận định tổng hợp – một lượt gọi mô hình, dẫn nhãn [L] (luật) và [T] (tiền lệ) do chương trình kiểm tra
JUDGE_SCHEMA = {"type": "object", "properties": {
    "nhan_dinh_chung": {"type": "string"},
    "van_de": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {
        "ten": {"type": "string"}, "phan_tich": {"type": "string"}, "de_xuat": {"type": "string"},
        "can_cu": {"type": "array", "maxItems": 4, "items": {"type": "string"}}},
        "required": ["ten", "phan_tich", "de_xuat", "can_cu"]}},
    "luu_y": {"type": "array", "maxItems": 3, "items": {"type": "string"}}},
    "required": ["nhan_dinh_chung", "van_de", "luu_y"]}
_LABEL = re.compile(r"\[?\b([LT]\d{1,2})\b\]?")

PART_SCHEMA = {"type": "object", "properties": {
    "y_chinh": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "yeu_cau": {"type": "array", "maxItems": 5, "items": {"type": "string"}}}, "required": ["y_chinh", "yeu_cau"]}
SUM_SCHEMA = {"type": "object", "properties": {
    "tom_tat": {"type": "string"}, "noi_dung_chinh": {"type": "array", "maxItems": 8, "items": {"type": "string"}}},
    "required": ["tom_tat", "noi_dung_chinh"]}
CRIT_SCHEMA = {"type": "object", "properties": {
    "de_cap": {"type": "boolean"}, "nhan_dinh": {"type": "string"},
    "trich_dan": {"type": "array", "maxItems": 2, "items": {"type": "string"}},
    "muc_do": {"type": "string", "enum": ["cao", "trung_binh", "thap"]}, "de_xuat": {"type": "string"}},
    "required": ["de_cap", "nhan_dinh", "trich_dan", "muc_do", "de_xuat"]}


def _clean_numbers(items: list[str], allowed: str, ctx: Ctx, where: str) -> list[str]:
    """Loại ý có số liệu không có trong văn bản (chống bịa số)."""
    have = numbers(allowed)
    keep = [x for x in items if not (numbers(x) - have)]
    if len(keep) < len(items):
        ctx.warn(f"{where}: đã loại {len(items) - len(keep)} ý có số liệu không tìm thấy trong văn bản.")
    return keep


def reuse(ctx: Ctx, src: dict):
    """Chuyển kết quả tác vụ tóm tắt sang dạng các bước 1–3 của phân tích (đánh dấu các bước đó đã xong)."""
    notes = [{"no": n["no"], "breadcrumb": n["breadcrumb"], "y_chinh": list(n.get("noi_dung", []))[:5],
              "yeu_cau": list(n.get("yeu_cau", []))[:5]} for n in src.get("notes", [])]
    # nội dung chính: lần lượt ý đầu của từng phần (văn bản nhiều phần không bị dồn vào phần đầu), tối đa 8 ý
    pool, main = [list(n["y_chinh"]) for n in notes], []
    while len(main) < 8 and any(pool):
        for p in pool:
            if p and len(main) < 8:
                main.append(p.pop(0))
    ctx.save_state(doc=src["doc"], stats=src.get("stats", {}), parts=src["parts"], deadlines=src.get("deadlines", []),
                   assignments=src.get("assignments", []), refs=src.get("refs", []), notes=notes,
                   summary={"tom_tat": "", "noi_dung_chinh": main})
    for sid, msg in (("tiep_nhan", "Dùng lại văn bản đã chuyển đổi khi tóm tắt"),
                     ("cau_truc", f"{len(src['parts'])} phần (từ bản tóm tắt)"),
                     ("tom_tat", f"Dùng lại ghi chép {len(notes)} phần của bản tóm tắt")):
        with ctx.step(sid) as h:
            h.out(msg)
    ctx.logline("Phân tích tiếp sau tóm tắt: dùng lại kết quả tác vụ " + str(ctx.input.get("tu_tom_tat")))


def run(ctx: Ctx):
    ctx.plan(PLAN)
    inp = ctx.input
    st = ctx.state

    # ---------------------------------------------------------------- 0. Phân tích tiếp sau tóm tắt (1.6.0)
    # Dùng lại văn bản đã chuyển đổi, cấu trúc và ghi chép từng phần của tác vụ tóm tắt: không chuyển đổi/OCR,
    # không đọc lại từng phần bằng mô hình – phần tốn thời gian nhất trên CPU.
    if inp.get("tu_tom_tat") and not ctx.done("tom_tat"):
        from .followup import summary_state
        src = summary_state(inp["tu_tom_tat"], ctx.user)
        if src:
            reuse(ctx, src)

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
                raise ValueError("Văn bản quá ngắn hoặc không đọc được nội dung để phân tích.")
            lv = D.doc_level(doc)  # dấu độ mật đầu văn bản, ký hiệu "M" trong khối Nơi nhận
            if lv > S.system_max_clearance or lv > ctx.user.clearance:
                raise PermissionError(f"Văn bản mang dấu độ mật “{DO_MAT.get(lv, lv)}” vượt cấp độ được phép xử lý.")
            for w in doc.warnings:
                ctx.warn(w)
            stats = D.doc_stats(doc)
            h.out(f"{stats['so_trang_uoc_tinh']} trang (ước tính) · {stats['token']:,} token".replace(",", "."))
            ctx.save_state(doc={"title": doc.title, "markdown": doc.markdown, "meta": doc.meta}, stats=stats)
    doc = D.Doc("VB", st["doc"]["title"], st["doc"]["markdown"], st["doc"]["meta"])

    # ---------------------------------------------------------------- 2. Cấu trúc, trích xuất (chương trình)
    if not ctx.done("cau_truc"):
        with ctx.step("cau_truc", "Đang chia phần theo cấu trúc văn bản…") as h:
            ps = D.parts(doc)
            dl, asg, refs = D.deadlines(doc), D.assignments(doc), D.references(doc)
            h.out(f"{len(ps)} phần · {len(dl)} mốc thời hạn · {len(asg)} nhiệm vụ · {len(refs)} văn bản viện dẫn")
            ctx.save_state(parts=ps, deadlines=dl, assignments=asg, refs=refs)

    # ---------------------------------------------------------------- 3. Tóm tắt (mô hình)
    if not ctx.done("tom_tat"):
        with ctx.step("tom_tat") as h:
            notes = []
            ps = st["parts"]
            for i, p in enumerate(ps):
                h.sub(i + 1, len(ps), f"Đang đọc phần {i + 1}/{len(ps)}: {p['breadcrumb'][:120]}")
                try:
                    out = ctx.llm_json([{"role": "system", "content": prompt("phan-tich-phan")},
                                        {"role": "user", "content": f"VĂN BẢN: {doc.title}\nVỊ TRÍ: {p['breadcrumb']}\n"
                                                                    f"NỘI DUNG:\n{p['text']}"}],
                                       PART_SCHEMA, task="phan-tich-phan", max_tokens=600)
                except LLMError as e:
                    ctx.warn(f"Không tóm tắt được phần {i + 1} ({e}); phần này chỉ được trích xuất bằng chương trình.")
                    continue
                y = _clean_numbers([str(x) for x in out.get("y_chinh", [])], p["text"], ctx, f"Phần {i + 1}")
                r = _clean_numbers([str(x) for x in out.get("yeu_cau", [])], p["text"], ctx, f"Phần {i + 1}")
                notes.append({"no": p["no"], "breadcrumb": p["breadcrumb"], "y_chinh": y, "yeu_cau": r})
            h.sub(len(ps), len(ps), "Đang tổng hợp tóm tắt toàn văn…")
            joined = "\n".join(f"[Phần {n['no']} – {n['breadcrumb']}]\n" + "\n".join(f"- {y}" for y in n["y_chinh"] + n["yeu_cau"])
                               for n in notes)
            summary = {"tom_tat": "", "noi_dung_chinh": []}
            if notes:
                try:
                    summary = ctx.llm_json([{"role": "system", "content": prompt("phan-tich-tong")},
                                            {"role": "user", "content": f"VĂN BẢN: {doc.title}\n\nGHI CHÉP TỪNG PHẦN:\n{joined}"}],
                                           SUM_SCHEMA, task="phan-tich-tong", max_tokens=900)
                except LLMError as e:
                    ctx.warn(f"Không tổng hợp được tóm tắt toàn văn ({e}); dùng ghi chép từng phần.")
                    summary = {"tom_tat": "", "noi_dung_chinh": [y for n in notes for y in n["y_chinh"]][:8]}
            summary["noi_dung_chinh"] = _clean_numbers([str(x) for x in summary.get("noi_dung_chinh", [])],
                                                       doc.markdown, ctx, "Tóm tắt")
            if numbers(summary.get("tom_tat", "")) - numbers(doc.markdown):
                ctx.warn("Đoạn tóm tắt có số liệu không có trong văn bản – đã thay bằng danh sách nội dung chính.")
                summary["tom_tat"] = ""
            h.out(f"{len(summary['noi_dung_chinh'])} nội dung chính")
            ctx.save_state(notes=notes, summary=summary)

    # ---------------------------------------------------------------- 4. Đối chiếu cơ sở tri thức (chương trình)
    if not ctx.done("doi_chieu"):
        with ctx.step("doi_chieu", "Đang tra kho văn bản chuẩn và tài liệu nội bộ…") as h:
            exact, search = SyncSvc(S.exact_url), SyncSvc(S.search_url)
            refs_out, related = [], []
            try:
                catalog = {re.sub(r"\s+", "", d.get("so_hieu", "")).lower(): d
                           for d in exact.call("GET", "/catalog", ctx.user)["docs"] if d.get("so_hieu")}
            except ServiceError as e:
                catalog = {}
                ctx.warn(f"Không tra được kho văn bản chuẩn: {e.detail}")
            for r in st.get("refs", []):
                d = catalog.get(re.sub(r"\s+", "", r).lower())
                refs_out.append({"so_hieu": r, "co_trong_kho": bool(d), "doc_id": d and d.get("doc_id"),
                                 "ten": d and d.get("ten"), "trang_thai": d and d.get("trang_thai"),
                                 "thay_the_boi": d and d.get("thay_the_boi")})
            q = " ".join([doc.title, *st["summary"].get("noi_dung_chinh", [])[:3]])[:600]
            try:
                hits = search.call("POST", "/search", ctx.user, json={"query": q, "top_k": 6})["results"]
                for x in hits:
                    related.append({"doc_id": x["doc_id"], "title": x.get("title"), "so_hieu": x.get("so_hieu"),
                                    "breadcrumb": x.get("breadcrumb"), "nguon": x.get("nguon"),
                                    "trang_thai": x.get("trang_thai"), "text": x.get("text", "")[:1500]})
            except ServiceError as e:
                ctx.warn(f"Không tra được tài liệu nội bộ: {e.detail}")
            expired = expired_refs(doc.markdown, st.get("refs", []))
            for r in refs_out:
                r["het_hieu_luc"] = expired.pop(_norm_so(r["so_hieu"]), None)
            for x in expired.values():  # nhận diện theo tên (không ghi số hiệu)
                refs_out.append({"so_hieu": x["ten"], "co_trong_kho": False, "doc_id": None, "ten": x["ten"],
                                 "trang_thai": None, "thay_the_boi": None, "het_hieu_luc": x})
            n_exp = sum(1 for r in refs_out if r.get("het_hieu_luc"))
            if n_exp:
                ctx.warn(f"Văn bản viện dẫn {n_exp} căn cứ đã hết hiệu lực – xem mục IV, V của báo cáo.")
            have = sum(1 for r in refs_out if r["co_trong_kho"])
            h.out(f"{have}/{len(refs_out)} văn bản viện dẫn có trong kho · {n_exp} căn cứ hết hiệu lực · "
                  f"{len(related)} tài liệu liên quan")
            ctx.save_state(refs_out=refs_out, related=related)

    # ---------------------------------------------------------------- 5. Áp bộ tiêu chí ngành (mô hình)
    if not ctx.done("tieu_chi"):
        with ctx.step("tieu_chi") as h:
            cs = get_criteria_set(inp.get("bo_tieu_chi"))
            items = list(cs["items"]) if cs else []
            if inp.get("yeu_cau"):  # câu hỏi riêng của người dùng là tiêu chí đầu tiên
                items.insert(0, {"id": "yc", "nhom": "Yêu cầu của người dùng", "hoi": inp["yeu_cau"], "tu_khoa": [],
                                 "muc_do": "trung_binh", "can_cu": ""})
            items = items[:S.agent_max_criteria]
            pas = D.passages(doc)
            doc_lower = nfc(doc.markdown).lower()
            sys_p = prompt("phan-tich-tieu-chi") + (f"\n\nHƯỚNG DẪN CỦA BỘ TIÊU CHÍ:\n{cs['body']}" if cs else "")
            dctx = domain_context()
            if dctx:
                sys_p += "\n\n" + dctx
            terms = glossary_hits(doc.markdown[:6000])
            if terms:
                sys_p += "\n\nTHUẬT NGỮ:\n" + "\n".join(f"- {t}: {d}" for t, d in terms)
            results = []
            for i, c in enumerate(items):
                h.sub(i + 1, len(items), f"Tiêu chí {i + 1}/{len(items)}: {c['hoi'][:140]}")
                q = c["hoi"] + " " + " ".join(c["tu_khoa"])
                top = D.rank(q, pas, k=3)
                if not top or not relevant(c, doc_lower, top):
                    results.append({**c, "de_cap": False, "nhan_dinh": "Văn bản không đề cập.", "trich_dan": [],
                                    "vi_tri": [], "muc_do_kq": "thap", "de_xuat": "", "goi_mo_hinh": False})
                    continue
                kb = [x for _, x in D.rank(q, st.get("related", []), k=2)]
                src = "\n\n".join(f"[D{j + 1}] ({p['breadcrumb']})\n{truncate_tokens(p['text'], 450)}"
                                  for j, (_, p) in enumerate(top))
                kbs = "\n\n".join(f"[K{j + 1}] {x.get('title')} › {x.get('breadcrumb')} ({x.get('so_hieu') or 'tài liệu nội bộ'})\n"
                                  f"{truncate_tokens(x['text'], 300)}" for j, x in enumerate(kb))
                try:
                    out = ctx.llm_json([{"role": "system", "content": sys_p},
                                        {"role": "user", "content": f"TIÊU CHÍ: {c['hoi']}"
                                                                    + (f"\nCĂN CỨ ĐỐI CHIẾU: {c['can_cu']}" if c.get("can_cu") else "")
                                                                    + f"\n\nĐOẠN VĂN BẢN CẦN PHÂN TÍCH:\n{src}"
                                                                    + (f"\n\nCƠ SỞ TRI THỨC CỦA ĐƠN VỊ:\n{kbs}" if kbs else "")
                                                                    + f"\n\nNHẮC LẠI TIÊU CHÍ: {c['hoi']}"}],
                                       CRIT_SCHEMA, task="phan-tich-tieu-chi", max_tokens=600)
                except LLMError as e:
                    ctx.warn(f"Tiêu chí “{c['hoi'][:60]}”: lỗi mô hình ({e}).")
                    continue
                allowed = " ".join(p["text"] for _, p in top) + " " + " ".join(x["text"] for x in kb)
                quotes = [qt for qt in out.get("trich_dan", []) if D.quote_ok(qt, doc.markdown)]
                if len(quotes) < len(out.get("trich_dan", [])):
                    ctx.warn(f"Tiêu chí “{c['hoi'][:60]}”: đã loại trích dẫn không có trong văn bản.")
                nd = str(out.get("nhan_dinh", "")).strip()
                if numbers(nd) - numbers(allowed):
                    ctx.warn(f"Tiêu chí “{c['hoi'][:60]}”: nhận định có số liệu không có trong văn bản – cần kiểm tra.")
                    nd += " *(số liệu cần đối chiếu)*"
                de_cap = bool(out.get("de_cap")) and bool(nd)
                if de_cap and not quotes:  # nhận định không có trích dẫn hợp lệ → hạ mức tin cậy
                    nd += " *(chưa xác định được đoạn trích dẫn – cần đối chiếu văn bản)*"
                results.append({**c, "de_cap": de_cap, "nhan_dinh": nd if de_cap else "Văn bản không đề cập.",
                                "trich_dan": quotes, "vi_tri": [p["breadcrumb"] for _, p in top[:2]] if de_cap else [],
                                "muc_do_kq": out.get("muc_do", "trung_binh") if de_cap else "thap",
                                "de_xuat": str(out.get("de_xuat", "")).strip() if de_cap else "",
                                "kb": [{"title": x.get("title"), "so_hieu": x.get("so_hieu"), "breadcrumb": x.get("breadcrumb")}
                                       for x in kb] if de_cap else [], "goi_mo_hinh": True})
            n_yes = sum(1 for r in results if r["de_cap"])
            n_llm = sum(1 for r in results if r.get("goi_mo_hinh"))
            h.out(f"{n_yes}/{len(results)} tiêu chí có nội dung liên quan · {n_llm} lượt gọi mô hình")
            ctx.save_state(criteria={"name": cs["name"] if cs else "", "description": cs["description"] if cs else ""},
                           results=results)

    # ---------------------------------------------------------------- 5b. Nhận định, đề xuất (luật + tiền lệ)
    if not ctx.done("nhan_dinh"):
        with ctx.step("nhan_dinh", "Đang tra điều luật, tiền lệ của đơn vị và lập nhận định…") as h:
            j = judge(ctx, doc, st)
            h.out(f"{len(j['van_de'])} vấn đề trọng tâm · {len(j['law'])} điều, khoản · {len(j['tien_le'])} tiền lệ")
            ctx.save_state(judge=j)

    # ---------------------------------------------------------------- 6. Lập báo cáo (chương trình)
    with ctx.step("bao_cao", "Đang lập báo cáo theo mẫu…") as h:
        md = build_report(doc, st, ctx.user.name or ctx.user.username)
        h.out(f"{len(md.splitlines())} dòng")

    # ---------------------------------------------------------------- 7. Kiểm chứng
    with ctx.step("kiem_chung", "Đang đối chiếu số liệu trong báo cáo với văn bản…") as h:
        jd = st.get("judge") or {}
        allowed = doc.markdown + " ".join(x["text"] for x in st.get("related", [])) + str(st.get("stats", {})) \
            + " ".join(x["text"] + " " + x["ref"] for x in jd.get("law", [])) \
            + " ".join(x["text"] for x in jd.get("tien_le", []))
        stray = sorted(numbers(re.sub(r"(?m)^\s*(#+\s*)?[IVX\d]+[.)]\s", " ", md)) - numbers(allowed)
                       - {str(i) for i in range(0, 32)})
        if stray:
            ctx.warn("Báo cáo có số liệu không tìm thấy trong văn bản, cần đối chiếu: " + ", ".join(stray[:12]))
        h.out("Đạt" if not stray else f"{len(stray)} số liệu cần đối chiếu")
    ctx.finish(md, {"summary": st.get("summary"), "results": st.get("results"), "deadlines": st.get("deadlines"),
                    "assignments": st.get("assignments"), "refs": st.get("refs_out"), "related": [
                        {k: v for k, v in r.items() if k != "text"} for r in st.get("related", [])],
                    "stats": st.get("stats"), "meta": doc.meta, "criteria": st.get("criteria"),
                    "nhan_dinh": {k: v for k, v in (st.get("judge") or {}).items() if k not in ("law", "tien_le")},
                    "law": [{k: x.get(k) for k in ("label", "ref", "so_hieu", "section_id")} for x in (st.get("judge") or {}).get("law", [])],
                    "tien_le": [{k: x.get(k) for k in ("ten", "doc_id", "so_hieu", "title", "kieu", "items",
                                                       "ten_tep", "thu_muc", "link")}
                                for x in (st.get("judge") or {}).get("tien_le", [])]})


def judge(ctx: Ctx, doc: D.Doc, st: dict) -> dict:
    """Nhận định tổng thể: chương trình tra [L] điều luật (kho văn bản chuẩn) và [T] tiền lệ (thẻ tri thức kho văn bản
    đã ban hành) theo các vấn đề nổi bật, mô hình lập luận trong MỘT lượt gọi; chương trình loại nhãn không có thật,
    đánh dấu số liệu lạ. Lỗi mô hình → báo cáo dùng nhận định theo tiêu chí như trước."""
    from . import tien_le as TL
    sm = st.get("summary", {})
    yes = sorted([r for r in st.get("results", []) if r.get("de_cap")], key=lambda r: {"cao": 0, "trung_binh": 1}.get(r["muc_do_kq"], 2))
    topic = " ".join([doc.title, *sm.get("noi_dung_chinh", [])[:3]])
    law = TL.law(ctx.user, topic + " " + " ".join(r["hoi"][:80] for r in yes[:2]), k=3)
    prec = TL.find(ctx.user, topic, k=S.agent_precedents + 1)
    out = {"nhan_dinh_chung": "", "van_de": [], "luu_y": [], "law": law, "tien_le": prec}
    if not yes and not sm.get("noi_dung_chinh"):
        return out
    labels = {x["label"] for x in law} | {f"T{i + 1}" for i in range(len(prec))}
    findings = "\n".join(f"- [{MUC_DO.get(r['muc_do_kq'], '')}] {r['nhom']}: {r['nhan_dinh']}"
                         + (f" (căn cứ đối chiếu: {r['can_cu']})" if r.get("can_cu") else "") for r in yes[:8]) or "(không có)"
    lb = "\n\n".join(f"[{x['label']}] {x['ref']}\n{x['text']}" for x in law) or "(không tra được điều, khoản liên quan)"
    sys_p = prompt("phan-tich-nhan-dinh")
    dctx = domain_context()
    if dctx:
        sys_p += "\n\n" + dctx
    user = (f"VĂN BẢN: {doc.title}\n\nTÓM TẮT: {sm.get('tom_tat') or ''}\n" + "\n".join(f"- {x}" for x in sm.get("noi_dung_chinh", []))
            + f"\n\nPHÁT HIỆN THEO BỘ TIÊU CHÍ:\n{findings}\n\nQUY ĐỊNH:\n{lb}\n\n"
            + (TL.block(prec) or "TIỀN LỆ CỦA ĐƠN VỊ: (chưa có văn bản tương tự trong kho)"))
    try:
        r = ctx.llm_json([{"role": "system", "content": sys_p}, {"role": "user", "content": user}],
                         JUDGE_SCHEMA, task="phan-tich-nhan-dinh", max_tokens=1400)
    except LLMError as e:
        ctx.warn(f"Không lập được nhận định tổng hợp ({e}); báo cáo dùng nhận định theo từng tiêu chí.")
        return out
    allowed = doc.markdown + " " + " ".join(x["text"] + " " + x["ref"] for x in law) + " " + dctx
    bad_labels = set()

    def clean(text: str) -> str:
        def keep(m):
            if m.group(1) in labels:
                return f"[{m.group(1)}]"
            bad_labels.add(m.group(1))
            return ""
        t = _LABEL.sub(keep, str(text or "")).strip()
        return t + (" *(số liệu cần đối chiếu)*" if numbers(t) - numbers(allowed) else "")

    out["nhan_dinh_chung"] = clean(r.get("nhan_dinh_chung"))
    for v in r.get("van_de") or []:
        cc = [x.strip("[] ") for x in v.get("can_cu") or []]
        ok = [x for x in dict.fromkeys(cc) if x in labels]
        bad_labels |= {x for x in cc if x and x not in labels}
        out["van_de"].append({"ten": str(v.get("ten") or "").strip(), "phan_tich": clean(v.get("phan_tich")),
                              "de_xuat": clean(v.get("de_xuat")), "can_cu": ok})
    out["luu_y"] = [clean(x) for x in r.get("luu_y") or [] if str(x).strip()]
    if bad_labels:
        ctx.warn("Nhận định dẫn nhãn không có trong nguồn (đã loại): " + ", ".join(sorted(bad_labels)))
    return out


def _norm_so(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "")).upper().replace("Đ", "D")


def expired_refs(text: str, refs: list[str]) -> dict[str, dict]:
    """Căn cứ đã hết hiệu lực mà văn bản còn viện dẫn – CHƯƠNG TRÌNH đối chiếu, không dùng mô hình.

    Danh mục lấy từ kỹ năng ngành (skills/nganh-*/SKILL.md, khóa van_ban_het_hieu_luc), cán bộ tự bổ sung.
    Khớp theo số hiệu (refs đã trích bằng biểu thức chính quy) hoặc theo `ten_nhan_dien` nếu văn bản chỉ ghi tên.
    Mục có `chi_khi_kem` chỉ báo khi văn bản cùng viện dẫn số hiệu đó (ví dụ luật sửa đổi nhiều luật).
    Trả {số hiệu chuẩn hóa hoặc "ten:<tên>": mục danh mục}."""
    have = {_norm_so(r) for r in refs}
    low = nfc(text).lower()
    out = {}
    for x in expired_laws():
        k = _norm_so(x["so_hieu"])
        if x.get("chi_khi_kem") and _norm_so(x["chi_khi_kem"]) not in have:
            continue
        if k in have:
            out[k] = x
        elif x.get("ten_nhan_dien") and nfc(x["ten_nhan_dien"]).lower() in low:
            out["ten:" + x["ten_nhan_dien"]] = {**x, "ten": x["ten_nhan_dien"]}
    return out


def _esc(s: str) -> str:
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def build_report(doc: D.Doc, st: dict, author: str) -> str:
    """Khung báo cáo phân tích do CHƯƠNG TRÌNH dựng (nội dung từng ô lấy từ các bước trước)."""
    m, sm, res = doc.meta, st.get("summary", {}), st.get("results", [])
    loai = {"quyet_dinh": "Quyết định", "ke_hoach": "Kế hoạch", "cong_van": "Công văn", "huong_dan": "Hướng dẫn",
            "bao_cao": "Báo cáo", "thong_tu": "Thông tư", "nghi_dinh": "Nghị định", "to_trinh": "Tờ trình",
            "quy_dinh": "Quy định", "luat": "Luật", "phap_lenh": "Pháp lệnh"}.get(m.get("loai", ""), "Văn bản")
    L = [f"# Báo cáo phân tích văn bản: {doc.title}", "",
         "| Thông tin | Nội dung |", "|---|---|",
         f"| Loại văn bản | {loai} |", f"| Số, ký hiệu | {_esc(m.get('so_hieu') or 'Không xác định')} |",
         f"| Ngày ban hành | {_esc(m.get('ngay_ban_hanh') or 'Không xác định')} |",
         f"| Độ dài | khoảng {st.get('stats', {}).get('so_trang_uoc_tinh', '?')} trang |",
         f"| Bộ tiêu chí áp dụng | {_esc(st.get('criteria', {}).get('description') or st.get('criteria', {}).get('name') or '—')} |",
         "", "## I. Tóm tắt nội dung", ""]
    if sm.get("tom_tat"):
        L += [sm["tom_tat"], ""]
    L += [f"- {x}" for x in sm.get("noi_dung_chinh", [])] or ["- (Chưa tóm tắt được – xem các phần trích xuất bên dưới)"]

    yes = [r for r in res if r["de_cap"]]
    order = {"cao": 0, "trung_binh": 1, "thap": 2}
    yes.sort(key=lambda r: order.get(r["muc_do_kq"], 3))
    jd = st.get("judge") or {}
    law, prec = jd.get("law", []), jd.get("tien_le", [])
    names = {x["label"]: x["ref"] for x in law} | {f"T{i + 1}": f"{p['ten']} (tiền lệ)" for i, p in enumerate(prec)}

    # ---- II. Nhận định chung (1.5.0: lập luận theo luật và tiền lệ; dự phòng: tổng hợp từ bộ tiêu chí)
    L += ["", "## II. Nhận định chung", ""]
    if jd.get("nhan_dinh_chung"):
        L += [jd["nhan_dinh_chung"], ""]
    elif yes:
        cao = sum(1 for r in yes if r["muc_do_kq"] == "cao")
        L += [f"Văn bản có {len(yes)} nội dung liên quan đến công tác của ngành theo bộ tiêu chí"
              + (f", trong đó {cao} nội dung mức độ cao" if cao else "") + " – chi tiết tại mục III và Phụ lục A.", ""]
    else:
        L += ["Văn bản không có nội dung liên quan trực tiếp đến công tác của ngành theo bộ tiêu chí đã áp dụng.", ""]

    # ---- III. Vấn đề trọng tâm và đề xuất
    L += ["## III. Vấn đề trọng tâm và đề xuất", ""]
    if jd.get("van_de"):
        for i, v in enumerate(jd["van_de"], 1):
            L += [f"### {i}. {v['ten']}", "", v["phan_tich"], ""]
            if v.get("de_xuat"):
                L += [f"**Đề xuất:** {v['de_xuat']}", ""]
            if v.get("can_cu"):
                L += ["*Căn cứ, tiền lệ:* " + "; ".join(f"[{x}] {names.get(x, '')}" for x in v["can_cu"]), ""]
    elif yes:  # dự phòng: nhận định, đề xuất theo từng tiêu chí
        for i, r in enumerate(yes[:6], 1):
            L += [f"### {i}. {r['nhom']} — mức độ {MUC_DO.get(r['muc_do_kq'], '').lower()}", "", r["nhan_dinh"], ""]
            if r.get("de_xuat"):
                L += [f"**Đề xuất (tham khảo):** {r['de_xuat']}", ""]
    else:
        L += ["Không có vấn đề cần đề xuất.", ""]

    L += ["## IV. Nhiệm vụ, thời hạn (trích xuất từ văn bản)", ""]
    asg, dl = st.get("assignments", []), st.get("deadlines", [])
    if asg:
        L += ["**Nhiệm vụ được giao:**", ""] + [f"- **{_esc(a['chu_the'])}** {a['hanh_dong']}: {a['cau']} *({a['vi_tri']})*"
                                              for a in asg[:15]] + [""]
    if dl:
        L += ["**Mốc thời gian, thời hạn:**", ""] + [f"- {', '.join(d['moc'])} — {d['cau']} *({d['vi_tri']})*" for d in dl[:15]] + [""]
    if not asg and not dl:
        L += ["Không trích xuất được nhiệm vụ hoặc thời hạn cụ thể.", ""]

    L += ["## V. Đối chiếu cơ sở tri thức của đơn vị", ""]
    refs = st.get("refs_out", [])
    if refs:
        L += ["| Văn bản viện dẫn | Trong kho văn bản chuẩn | Hiệu lực |", "|---|---|---|"]
        for r in refs:
            hl = "—"
            if r.get("het_hieu_luc"):
                x = r["het_hieu_luc"]
                hl = f"**Hết hiệu lực từ {x.get('het_hieu_luc_tu', '')}** – thay bằng {x.get('thay_the_boi', '')} ({x.get('can_cu', '')})"
            elif r["co_trong_kho"]:
                hl = "Còn hiệu lực" if r["trang_thai"] in (None, "", "con_hieu_luc") else f"**{r['trang_thai']}**" + (
                    f" (thay thế bởi {r['thay_the_boi']})" if r.get("thay_the_boi") else "")
            L.append(f"| {_esc(r['so_hieu'])} | {'Có – ' + _esc(r.get('ten') or '') if r['co_trong_kho'] else 'Chưa có'} | {hl} |")
        L.append("")
    if prec:
        L += ["**Văn bản đơn vị đã ban hành có nội dung tương tự (tiền lệ):**", ""] + [
            f"- [T{i + 1}] {ref_md(p)}" for i, p in enumerate(prec)] + [""]
    rel = st.get("related", [])
    if rel:
        L += ["**Tài liệu nội bộ liên quan:**", ""] + [
            f"- {x.get('title')} › {x.get('breadcrumb')}" + (f" ({x['so_hieu']})" if x.get("so_hieu") else "") for x in rel[:6]] + [""]
    if not refs and not rel and not prec:
        L += ["Không tìm thấy văn bản, tài liệu liên quan trong cơ sở tri thức.", ""]

    L += ["## VI. Điểm cần lưu ý", ""]
    notes = list(jd.get("luu_y") or [])
    if not jd.get("van_de"):
        notes += [f"{r['hoi']}: {r['nhan_dinh']}" for r in yes if r["muc_do_kq"] == "cao"]
    notes += [f"Căn cứ **{r['so_hieu']}** ({r['het_hieu_luc'].get('ten', '')}) đã hết hiệu lực – đề nghị thay bằng "
              f"{r['het_hieu_luc'].get('thay_the_boi', '')}." for r in refs if r.get("het_hieu_luc")]
    notes += [f"Văn bản viện dẫn **{r['so_hieu']}** chưa có trong kho văn bản chuẩn – đề nghị bổ sung để đối chiếu."
              for r in refs if not r["co_trong_kho"] and not r.get("het_hieu_luc")]
    notes += [f"Văn bản viện dẫn **{r['so_hieu']}** có trạng thái “{r['trang_thai']}” – kiểm tra căn cứ áp dụng."
              for r in refs if r["co_trong_kho"] and not r.get("het_hieu_luc")
              and r["trang_thai"] not in (None, "", "con_hieu_luc")]
    L += [f"- {n}" for n in notes] or ["- Không có điểm cần lưu ý đặc biệt."]

    # ---- Phụ lục A: kết quả rà soát theo bộ tiêu chí (bảng kiểm tra – để cán bộ đối chiếu)
    L += ["", "## Phụ lục A. Kết quả rà soát theo bộ tiêu chí", ""]
    if yes:
        L += ["| TT | Nhóm | Tiêu chí | Mức độ | Nhận định |", "|---|---|---|---|---|"]
        L += [f"| {i} | {_esc(r['nhom'])} | {_esc(r['hoi'])} | {MUC_DO.get(r['muc_do_kq'], '')} | {_esc(r['nhan_dinh'])} |"
              for i, r in enumerate(yes, 1)]
        L += [""]
        for i, r in enumerate(yes, 1):
            L += [f"**{i}. {r['hoi']}** — mức độ: {MUC_DO.get(r['muc_do_kq'], '')}", "", r["nhan_dinh"], ""]
            if r.get("can_cu"):
                L += [f"*Căn cứ đối chiếu:* {r['can_cu']}", ""]
            for q in r["trich_dan"]:
                L.append(f"> “{q.strip()}”")
            if r["vi_tri"]:
                L.append(f"\n*Vị trí trong văn bản:* {'; '.join(r['vi_tri'])}")
            if r.get("kb"):
                L.append("*Liên quan cơ sở tri thức:* " + "; ".join(
                    f"{k.get('so_hieu') or k.get('title')} ({k.get('breadcrumb')})" for k in r["kb"]))
            if r.get("de_xuat"):
                L.append(f"*Đề xuất theo tiêu chí (tham khảo):* {r['de_xuat']}")
            L.append("")
    else:
        L += ["Không xác định được vấn đề liên quan theo bộ tiêu chí đã áp dụng.", ""]
    no = [r for r in res if not r["de_cap"]]
    if no:
        L += ["**Tiêu chí văn bản không đề cập:**", ""] + [f"- {r['nhom']}: {r['hoi']}" for r in no] + [""]

    # ---- Phụ lục B: nguồn đã dùng cho nhận định (nguyên văn để cán bộ kiểm tra)
    if law or prec:
        L += ["## Phụ lục B. Điều, khoản và tiền lệ đã dùng", ""]
        for x in law:
            L += [f"**[{x['label']}] {x['ref']}**", "", "> " + x["text"].replace("\n", "\n> "), ""]
        for i, p in enumerate(prec, 1):
            L += [f"**[T{i}]** {ref_md(p)}", ""]
            for it in p.get("items") or []:
                lab = "Quan điểm" if it.get("loai") == "quan_diem" else "Kiến nghị"
                q = f" — nguyên văn: “{it['trich']}”" if it.get("kiem_chung") and it.get("trich") else ""
                L.append(f"- {lab}: {it['y']}{q}")
            if p.get("kieu") == "doan" and p.get("doan"):
                L.append(f"> {p['doan']}")
            L.append("")
    L += ["", "---", f"*Báo cáo do trợ lý AI nội bộ hỗ trợ lập theo yêu cầu của {author}; là tài liệu tham khảo, "
                    "không thay thế ý kiến chuyên môn. Tiền lệ là quan điểm đơn vị đã nêu, không phải căn cứ pháp lý. "
                    "Các nhận định cần được cán bộ chuyên môn thẩm định trước khi sử dụng.*"]
    return "\n".join(L)
