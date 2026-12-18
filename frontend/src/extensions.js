// Danh mục tiện ích mở rộng quanh trợ lý trò chuyện. Người dùng tự ghim tiện ích hay dùng lên thanh bên.
import { reactive } from 'vue'
import { auth, can } from './auth'

// 1.6.0: Phân tích văn bản lồng vào Tóm tắt (hỏi sau khi tóm tắt xong); Nạp dữ liệu, Danh mục tài liệu, Kho văn bản
// tham mưu, Văn bản chuẩn gom vào Kho dữ liệu; Phiếu hỗ trợ thay bằng Hỗ trợ kỹ thuật dạng hỏi đáp.
export const EXTENSIONS = [
  { id: 'tom-tat', perm: 'tom_tat', path: '/tac-vu/moi/tom_tat', icon: 'file', name: 'Tóm tắt, phân tích văn bản', group: 'Tác vụ AI',
    desc: 'Tóm tắt chuyên sâu theo bố cục của loại văn bản, cuối bài có đoạn về nội dung liên quan đến ngành; tóm tắt xong hỏi có cần phân tích chuyên sâu không. Chọn nhiều văn bản: tóm tắt từng văn bản rồi so sánh điểm giống, khác.' },
  { id: 'soan-thao', perm: 'soan_thao', path: '/tac-vu/moi/soan_thao', icon: 'pen', name: 'Xử lý công văn', group: 'Tác vụ AI',
    desc: 'Nạp văn bản: soạn công văn gửi đi theo chủ đề, hoặc tham gia ý kiến một / nhiều dự thảo – đề xuất theo luật, quan điểm và văn phong của kho văn bản đơn vị; duyệt rồi xuất DOCX.' },
  { id: 'tong-hop', perm: 'tong_hop', path: '/tac-vu/moi/tong_hop', icon: 'merge', name: 'Tổng hợp báo cáo', group: 'Tác vụ AI',
    desc: 'Đưa các tài liệu riêng lẻ và mẫu báo cáo của đồng chí: hệ thống nhận diện, chắt lọc nội dung đưa vào từng mục của mẫu, giữ văn phong của đơn vị; số liệu do chương trình tính.' },
  { id: 'tac-vu', path: '/tac-vu', icon: 'tasks', name: 'Tác vụ của tôi', group: 'Tác vụ AI',
    desc: 'Theo dõi tiến trình từng bước các tác vụ đang chạy, xem lại kết quả, chạy lại tác vụ lỗi.' },
  { id: 'du-lieu', perm: 'du_lieu_xem', path: '/du-lieu', icon: 'database', name: 'Kho dữ liệu', group: 'Dữ liệu',
    desc: 'Nạp và tra cứu theo từng danh mục: văn bản chuẩn, kho văn bản tham mưu (nạp cả thư mục), tài liệu kỹ thuật, tài liệu tham khảo; theo dõi xử lý, kiểm duyệt.' },
  { id: 'ho-tro', perm: 'ho_tro', path: '/ho-tro', icon: 'wrench', name: 'Hỗ trợ kỹ thuật', group: 'Hỗ trợ',
    desc: 'Hỏi trực tiếp về sự cố: trợ lý tìm trong tài liệu kỹ thuật, phân tích nguyên nhân, hướng dẫn từng bước, hỏi lại khi chưa rõ.' },
  { id: 'giam-dinh', path: '/giam-dinh', icon: 'scan', name: 'Giám định dữ liệu', group: 'Dữ liệu', perm: 'giam_dinh',
    desc: 'Tác tử chạy định kỳ: tài liệu trùng, mâu thuẫn, hết hiệu lực, viện dẫn thiếu, lỗ hổng tri thức; xử lý từng phát hiện.' },
  { id: 'giam-sat', path: '/giam-sat', icon: 'activity', name: 'Giám sát hệ thống', group: 'Quản trị', perm: 'giam_sat',
    desc: 'Người dùng, hiệu năng, tốc độ mô hình, tác vụ, tài nguyên máy chủ; nhật ký hệ thống trực tiếp; nhật ký kiểm toán.' },
  { id: 'quan-tri', path: '/quan-tri', icon: 'shield', name: 'Quản trị', group: 'Quản trị', perm: ['quan_tri', 'tai_khoan'],
    desc: 'Tài khoản, phòng ban, vai trò, phạm vi truy cập; phản hồi người dùng, chất lượng nạp dữ liệu, kỹ năng.' },
]

const DEFAULT_PINS = ['tom-tat', 'soan-thao', 'tong-hop', 'du-lieu', 'ho-tro']
// Tiện ích cũ (≤ 1.5.0) đã gộp: ghim cũ chuyển sang tiện ích mới
const LEGACY = { 'phan-tich': 'tom-tat', 'van-ban': 'du-lieu', 'kho-van-ban': 'du-lieu', 'tai-lieu': 'du-lieu', 'nap-du-lieu': 'du-lieu' }
const key = () => 'pins:' + (auth.user?.username || '')

export const pins = reactive({ ids: [] })

export function loadPins() {
  let ids = null
  try { ids = JSON.parse(localStorage.getItem(key()) || 'null') } catch { /* */ }
  pins.ids = Array.isArray(ids) ? [...new Set(ids.map((x) => LEGACY[x] || x))] : [...DEFAULT_PINS]
}

export function togglePin(id) {
  pins.ids = pins.ids.includes(id) ? pins.ids.filter((x) => x !== id) : [...pins.ids, id]
  try { localStorage.setItem(key(), JSON.stringify(pins.ids)) } catch { /* */ }
}

export const allowed = (e) => !e.perm || can(...[].concat(e.perm))
export const visibleExtensions = () => EXTENSIONS.filter(allowed)
export const pinnedExtensions = () => pins.ids.map((id) => EXTENSIONS.find((e) => e.id === id)).filter((e) => e && allowed(e))
export const extByPath = (path) => EXTENSIONS.find((e) => path === e.path || path.startsWith(e.path + '/'))

// Chế độ trả lời (chip trên ô nhập và lệnh “/”). Phân tích, soạn thảo, tổng hợp được nhận diện tự động
// (đính kèm tệp; “soạn tờ trình…”) nên không cần chọn chế độ.
export const MODES = [
  { id: 'tu_dong', label: 'Tự động', icon: 'sparkle', hint: 'Hệ thống tự chọn cách xử lý phù hợp, hỏi lại khi câu hỏi chưa rõ' },
  { id: 'chinh_xac', label: 'Nguyên văn', icon: 'scale', cmd: 'nguyenvan', hint: 'Trích nguyên văn điều, khoản từ kho văn bản chuẩn' },
  { id: 'tra_cuu', label: 'Tài liệu', icon: 'book', cmd: 'tailieu', hint: 'Trả lời từ tài liệu nội bộ, có dẫn nguồn' },
  { id: 'ho_tro', label: 'Kỹ thuật', icon: 'wrench', cmd: 'kythuat', hint: 'Các bước xử lý sự cố trích từ tài liệu kỹ thuật' },
  { id: 'tim_tai_lieu', label: 'Tìm tài liệu', icon: 'search', cmd: 'tim', hint: 'Chỉ liệt kê tài liệu liên quan' },
  { id: 'tac_tu', label: 'Nhiều bước', icon: 'steps', cmd: 'nhieubuoc', hint: 'Trợ lý tự gọi nhiều công cụ (thử nghiệm, chậm)' },
]

