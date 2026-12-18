<template>
  <!-- Duyệt danh sách ý kiến tham gia dự thảo trước khi hoàn thiện công văn.
       Mỗi ý kiến: chọn/bỏ, sửa vị trí, nhận xét, đề nghị sửa, căn cứ. Ý kiến chung, kiến nghị sửa trực tiếp. -->
  <div class="card gy">
    <div class="row"><h3 class="grow">Duyệt ý kiến tham gia dự thảo</h3>
      <button class="btn" :disabled="busy" @click="submit"><Icon name="check" :size="15" /> Xác nhận, hoàn thiện công văn</button></div>
    <p class="muted small">Kết cấu công văn: <b>1. Căn cứ</b> → <b>2. Nội dung tham gia ý kiến</b> (ý kiến chung + đề nghị sửa trực tiếp từng nội dung, theo thứ tự điều, khoản, kèm lý do)
      → <b>3. Đề xuất, kiến nghị</b> (nếu có). Bỏ chọn ý kiến không phù hợp; sửa trực tiếp nội dung.</p>

    <label class="gy-lbl">2.1. Ý kiến chung<textarea v-model="g.y_kien_chung" rows="2" class="field" /></label>

    <div class="toolbar"><div class="seg narrow">
      <button v-for="k in kinds" :key="k.id" :class="{ on: filter === k.id }" @click="filter = k.id">{{ k.ten }}
        <span class="seg-n">{{ k.n }}</span></button>
    </div><span class="grow" /><span class="muted small">Đã chọn {{ chosen }}/{{ g.muc.length }}</span></div>
    <p v-if="lech" class="warnbox small"><Icon name="alert" :size="14" /> {{ lech }} ý kiến khác quan điểm đơn vị đã nêu trước đây –
      đề nghị đồng chí xem lý do và tiền lệ kèm theo trước khi xác nhận.</p>

    <div v-for="m in shown" :key="m.id" :class="['gy-item', m.muc_do, { off: !m.chon }]">
      <div class="row">
        <label class="row small"><input v-model="m.chon" type="checkbox" /> <b>{{ NAME[m.khia_canh] || m.khia_canh }}</b></label>
        <span :class="['sev', m.muc_do]">{{ SEVL[m.muc_do] || '' }}</span>
        <span v-if="m.boi === 'chuong_trinh'" class="tag" title="Phát hiện bằng quy tắc, không do mô hình">chương trình</span>
        <span class="grow" />
        <input v-model="m.vi_tri" class="gy-pos" placeholder="Vị trí (khoản, điều)" />
      </div>
      <details v-if="m.trich && m.trich !== m.du_thao" class="small muted"><summary>Đoạn dự thảo</summary>{{ m.trich }}</details>
      <div class="gy-edit">
        <select v-model="m.kieu" class="gy-kieu">
          <option value="sua">Đề nghị sửa thành</option><option value="bo_sung">Đề nghị bổ sung</option>
          <option value="bo">Đề nghị bỏ</option><option value="lam_ro">Đề nghị làm rõ</option><option value="de_nghi">Đề nghị khác</option></select>
        <textarea v-if="m.kieu !== 'bo_sung'" v-model="m.du_thao" rows="2" class="field gy-old" placeholder="Câu chữ dự thảo cần sửa (nguyên văn)" />
        <textarea v-if="m.kieu !== 'bo'" v-model="m.de_nghi_sua" rows="2" class="field gy-new"
                  :placeholder="m.kieu === 'sua' ? 'Câu chữ thay thế, viết sẵn để đưa thẳng vào dự thảo' : 'Nội dung đề nghị'" />
      </div>
      <textarea v-model="m.nhan_xet" rows="3" class="field" placeholder="Lý do: phân tích, căn cứ, quan điểm của đơn vị" />
      <input v-model="m.can_cu" class="field" placeholder="Căn cứ (điều, khoản)" />
      <div v-if="m.nguon_tra_cuu?.length" class="muted small"><Icon name="scale" :size="12" /> Tra cứu:
        {{ m.nguon_tra_cuu.map((x) => [x.vi_tri, x.so_hieu || x.title].filter(Boolean).join(' ')).join('; ') }}</div>
      <!-- 1.5.0: tiền lệ của đơn vị cho đoạn này; ý kiến khác quan điểm đã nêu được làm nổi bật -->
      <div v-if="m.tien_le?.length" :class="['gy-tl', { lech: m.lech_tien_le }]">
        <div class="row small"><Icon name="book" :size="12" /> <span>Tiền lệ:</span>
          <a :href="m.tien_le[0].link || '/tai-lieu?xem=' + m.tien_le[0].doc_id" target="_blank" rel="noopener">{{ m.tien_le[0].ten || m.tien_le[0].title }}</a>
          <span v-if="m.lech_tien_le" class="tag err"><Icon name="alert" :size="11" /> Khác quan điểm đã nêu</span>
          <span v-else class="tag ok">Nhất quán</span></div>
        <div v-if="m.lech_tien_le" class="small"><b>Lý do khác:</b> {{ m.lech_tien_le }}</div>
        <ul class="small muted"><li v-for="(it, j) in m.tien_le[0].items || []" :key="j">
          {{ it.loai === 'quan_diem' ? 'Quan điểm' : 'Kiến nghị' }}: {{ it.y }}<i v-if="it.kiem_chung && it.trich"> – “{{ it.trich }}”</i></li></ul>
      </div>
    </div>
    <p v-if="!shown.length" class="empty">Không có ý kiến ở khía cạnh này.</p>
    <button class="btn ghost sm" @click="add"><Icon name="plus" :size="14" /> Thêm ý kiến</button>

    <h4>3. Đề xuất, kiến nghị <span class="muted small">(để trống nếu không có – phần này sẽ được bỏ)</span></h4>
    <div v-for="(k, i) in g.kien_nghi" :key="i" class="row">
      <textarea v-model="g.kien_nghi[i]" rows="2" class="field grow" />
      <button class="icon-btn xs" title="Bỏ" @click="g.kien_nghi.splice(i, 1)"><Icon name="trash" :size="14" /></button></div>
    <button class="btn ghost sm" @click="g.kien_nghi.push('')"><Icon name="plus" :size="14" /> Thêm kiến nghị</button>

    <details v-if="payload.tien_le?.length" class="gy-prec"><summary>Ý kiến đơn vị đã tham gia trước đây ({{ payload.tien_le.length }})</summary>
      <div v-for="p in payload.tien_le" :key="(p.doc_id || p.so_hieu) + p.title" class="src">
        <a v-if="p.doc_id" :href="p.link || '/tai-lieu?xem=' + p.doc_id" target="_blank" rel="noopener"><b>{{ p.ten || p.title }}</b></a>
        <b v-else>{{ p.so_hieu || p.title }}</b>
        <span v-if="p.ten_tep" class="muted small"> – tệp “{{ p.ten_tep }}”</span><div class="muted small clamp">{{ p.trich }}</div></div>
    </details>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { api } from '../api'
import { toast } from '../ui'
import Icon from './Icon.vue'

const props = defineProps({ taskId: { type: String, required: true }, payload: { type: Object, required: true },
  aspects: { type: Array, default: () => [] } })
const emit = defineEmits(['done'])
const NAME = { thuat_ngu: 'Thuật ngữ', can_cu: 'Căn cứ pháp lý', nhiem_vu: 'Nhiệm vụ của ngành', ky_thuat: 'Kỹ thuật', khac: 'Khác' }
const SEVL = { cao: 'Mức độ cao', trung_binh: 'Trung bình', thap: 'Thấp' }
const g = reactive({ y_kien_chung: props.payload.y_kien_chung || '', kien_nghi: [...(props.payload.kien_nghi || [])],
  muc: (props.payload.muc || []).map((m) => ({ ...m, chon: m.chon !== false,
    kieu: m.kieu || (/^\s*Đề nghị/.test(m.de_nghi_sua || '') ? 'de_nghi' : 'sua'), du_thao: m.du_thao ?? '' })) })
const filter = ref(''), busy = ref(false)
const kinds = computed(() => [{ id: '', ten: 'Tất cả', n: g.muc.length },
  ...Object.keys(NAME).filter((k) => g.muc.some((m) => m.khia_canh === k)).map((k) => ({ id: k, ten: NAME[k], n: g.muc.filter((m) => m.khia_canh === k).length }))])
const shown = computed(() => g.muc.filter((m) => !filter.value || m.khia_canh === filter.value))
const chosen = computed(() => g.muc.filter((m) => m.chon).length)
const lech = computed(() => g.muc.filter((m) => m.chon && m.lech_tien_le).length)

function add() {
  g.muc.push({ id: 'u' + Date.now(), khia_canh: filter.value || 'khac', vi_tri: '', trich: '', kieu: 'sua', du_thao: '', nhan_xet: '', de_nghi_sua: '',
    can_cu: '', muc_do: 'trung_binh', boi: 'nguoi_dung', chon: true })
}
async function submit() {
  busy.value = true
  try {
    await api.post(`/agent/tasks/${props.taskId}/confirm`, { gop_y: { ...g, kien_nghi: g.kien_nghi.filter((k) => k.trim()) } })
    toast('Đã xác nhận – đang hoàn thiện công văn.')
    emit('done')
  } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
</script>

<style scoped>
.gy-lbl { display: block; margin: .6rem 0; font-weight: 600 }
.gy-item { border: 1px solid var(--line); border-left: 3px solid var(--line); border-radius: 8px; padding: .6rem .7rem; margin: .5rem 0; display: grid; gap: .35rem }
.gy-item.cao { border-left-color: var(--err, #c0392b) }
.gy-item.trung_binh { border-left-color: var(--warn, #d68910) }
.gy-item.off { opacity: .5 }
.gy-pos { max-width: 16rem; font-size: .85rem }
.gy-prec { margin-top: 1rem }
.gy-edit { display: grid; gap: .35rem; grid-template-columns: 1fr 1fr }
.gy-kieu { grid-column: 1 / -1; max-width: 14rem }
.gy-old { background: var(--err-soft) }
.gy-new { background: var(--ok-soft) }
@media (max-width: 760px) { .gy-edit { grid-template-columns: 1fr } }
.gy-tl { background: var(--surface-2); border-radius: 6px; padding: .35rem .6rem; border-left: 3px solid var(--ok, #2e7d32) }
.gy-tl.lech { border-left-color: var(--err, #c0392b) }
.gy-tl ul { margin: .25rem 0 0 1rem; padding: 0 }
h4 { margin: 1rem 0 .4rem }
blockquote { margin: 0; padding: .3rem .6rem; border-left: 3px solid var(--line); color: var(--muted) }
</style>
