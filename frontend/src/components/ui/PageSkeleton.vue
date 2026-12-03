<script setup lang="ts">
withDefaults(defineProps<{ cards?: number; rows?: number; lines?: boolean }>(), {
  cards: 12,
  rows: 0,
  lines: true,
})
</script>

<template>
  <div class="page-skeleton" aria-busy="true">
    <div class="page-head">
      <div class="grow">
        <div class="skel line" style="width:90px;height:11px" />
        <div class="skel line" style="width:260px;height:30px;margin-top:10px" />
        <div class="skel line" style="width:340px;height:12px;margin-top:10px" />
      </div>
      <div class="page-actions"><div class="skel line" style="width:120px;height:36px" /></div>
    </div>
    <div v-if="rows" class="skeleton-rows">
      <div v-for="row in rows" :key="row" class="skel row" />
    </div>
    <div v-if="cards" class="grid">
      <div v-for="card in cards" :key="card" class="skel card" />
    </div>
    <span v-if="lines" class="visually-hidden">Loading from RomM</span>
  </div>
</template>
