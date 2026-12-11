<template>
  <header class="page-h">
    <router-link :to="target" class="icon-btn" :title="target.startsWith('/tien-ich') ? 'Quay lại danh mục tiện ích' : 'Quay lại'"><Icon name="left" /></router-link>
    <div class="page-ico"><Icon :name="icon" :size="20" /></div>
    <div class="grow">
      <h1>{{ title }}</h1>
      <p v-if="desc" class="muted small">{{ desc }}</p>
    </div>
    <slot />
  </header>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { chat } from '../chat'
import Icon from './Icon.vue'

// Nút quay lại: trang Tiện ích → trò chuyện; mỗi tiện ích → danh mục tiện ích; trang con (chi tiết tác vụ, kiểm duyệt…)
// truyền "back" là trang cha.
const props = defineProps({ title: String, icon: { type: String, default: 'grid' }, desc: String, back: String })
const route = useRoute()
const target = computed(() => props.back || (route.path === '/tien-ich' ? (chat.convId ? '/c/' + chat.convId : '/') : '/tien-ich'))
</script>
