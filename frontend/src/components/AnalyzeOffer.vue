<template>
  <!-- 1.6.0: tóm tắt xong → hỏi có cần phân tích chuyên sâu không (phân tích dùng lại kết quả tóm tắt) -->
  <div v-if="show" :class="['offer', { compact }]">
    <template v-if="linked">
      <span class="small"><Icon name="scan" :size="14" /> Đã tạo tác vụ phân tích chuyên sâu cho văn bản này.</span>
      <router-link v-if="!compact" :to="'/tac-vu/' + linked" class="btn sm"><Icon name="external" :size="14" /> Mở bản phân tích</router-link>
    </template>
    <template v-else>
      <div class="offer-q"><Icon name="help" :size="16" />
        <div><b>Đồng chí có cần phân tích chuyên sâu văn bản này không?</b>
          <div class="muted small">Đánh giá theo bộ tiêu chí của ngành, đối chiếu điều luật và tiền lệ của đơn vị, nêu vấn đề trọng tâm
            và đề xuất. Dùng lại kết quả tóm tắt nên nhanh hơn chạy từ đầu.</div></div>
      </div>
      <div v-if="open" class="offer-form">
        <label class="small">Bộ tiêu chí
          <select v-model="bo"><option v-for="c in sets" :key="c.name" :value="c.name">{{ c.description || c.name }}</option></select></label>
        <input v-model="yc" class="field" placeholder="Câu hỏi riêng (tùy chọn) – ví dụ: ảnh hưởng tới việc cấp phát chứng thư số của đơn vị?" />
      </div>
      <div class="row">
        <button class="btn sm" :disabled="busy" @click="go()"><Icon name="scan" :size="14" /> {{ open ? 'Bắt đầu phân tích' : 'Có, phân tích' }}</button>
        <button v-if="!open" class="btn ghost sm" :disabled="busy" @click="open = true">Chọn bộ tiêu chí…</button>
        <button class="btn ghost sm" :disabled="busy" @click="skip">Không cần</button>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { refreshActive } from '../tasks'
import { toast } from '../ui'
import Icon from './Icon.vue'

const props = defineProps({ task: { type: Object, default: null }, compact: Boolean })
const emit = defineEmits(['created'])
const open = ref(false), busy = ref(false), bo = ref(''), yc = ref(''), sets = ref([]), local = ref(null)
const fu = computed(() => local.value || props.task?.artifacts?.phan_tich || {})
const linked = computed(() => fu.value.task_id || '')
const show = computed(() => props.task?.kind === 'tom_tat' && props.task.status === 'xong' && !fu.value.bo_qua)

watch(open, async (o) => {
  if (!o || sets.value.length) return
  try {
    sets.value = (await api.get('/agent/catalog')).criteria || []
    bo.value = sets.value.find((c) => c.mac_dinh)?.name || sets.value[0]?.name || ''
  } catch (e) { toast(e.message, 'err') }
})

// yêu cầu ban đầu đã có phân tích (máy chủ tự tạo tác vụ phân tích khi tóm tắt xong): lấy mã tác vụ đó, không hỏi lại
watch(show, (s) => { if (s && !linked.value && props.task?.input?.phan_tich_sau) go(true) }, { immediate: true })

async function go(auto = false) {
  busy.value = true
  try {
    const t = await api.post(`/agent/tasks/${props.task.id}/phan-tich`, { bo_tieu_chi: bo.value, yeu_cau: yc.value.trim() })
    local.value = { task_id: t.id }
    refreshActive()
    if (auto !== true) toast('Đã tạo tác vụ phân tích chuyên sâu – đang xử lý nền.')
    if (auto !== true) emit('created', t)
  } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
async function skip() {
  busy.value = true
  try { await api.post(`/agent/tasks/${props.task.id}/phan-tich/bo-qua`); local.value = { bo_qua: true } } catch (e) { toast(e.message, 'err') } finally { busy.value = false }
}
</script>

<style scoped>
.offer { min-width: 0; max-width: 100%; box-sizing: border-box; border: 1px solid var(--brand); background: var(--brand-soft); border-radius: 10px; padding: .75rem .9rem; margin-bottom: .9rem; display: grid; gap: .55rem }
.offer.compact { margin: .5rem 0 0; padding: .6rem .7rem }
.offer-q { display: flex; gap: .55rem; align-items: flex-start; color: var(--text) }
.offer-q > svg, .offer-q > span:first-child { color: var(--brand); margin-top: .15rem; flex: none }
.offer-form { display: grid; gap: .45rem }
.offer-q > div { min-width: 0 }
.offer-form label { display: grid; gap: .25rem; min-width: 0 }
.offer-form select { width: 100%; max-width: 100%; text-overflow: ellipsis }
</style>
