<script lang="ts">
const paths = {
  map: 'M3 5L9 3 15 5 21 3V19L15 21 9 19 3 21Z M9 3V19M15 5V21',
  hot: 'M12 2C13 9 6 9 7 6C-1 17 9 24 15 21C22 19 22 12 18 8Q18 11 16 12 Q18 7 12 2Z M12 14C7 19 12 22 14 20Q17 18 12 14Z',
  grid: 'M3 3H10V11H3ZM14 3H21V8H14ZM3 15H10V21H3ZM14 12H21V21H14Z',
  down: 'M6 9L12 15L18 9',
  right: 'M9 6L15 12L9 18',
  arrow: 'M3 12H21M14 5L21 12 14 19',
  pin: 'M20 10C20 15 12 22 12 22S4 15 4 10a8 8 0 0116 0ZM15 10a3 3 0 11-6 0 3 3 0 016 0Z',
  set: 'M3 6H8M13 6H21M3 17H13M18 17H21M13 6a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0M18 17a2.5 2.5 0 11-5 0 2.5 2.5 0 015 0',
  draw: 'M5 18C-3 10 7 2 15 4C27 7 19 19 12 17L7 15C2 14 3 20 9 21M11 16a2 2 0 11-4 0 2 2 0 014 0',
  fit: 'M3 9V3H9M15 3H21V9M21 15V21H15M9 21H3V15',
  chart: 'M4 3V21H21M9 16V11M14 16V5M19 16V8',
  table: 'M3 4H21V20H3Z M3 10H21M3 15H21M10 10V20',
  doc: 'M14 3H5V21H19V8ZM14 3V8H19M9 12L11 14 15 10M9 17H15',
  upload: 'M12 16V3M7 8L12 3 17 8M3 14V20H21V14',
  close: 'M6 6L18 18M18 6L6 18',
  info: 'M21 12a9 9 0 11-18 0 9 9 0 0118 0 M12 16V12H11 M12 8h.1',
  stack: 'M2 7L12 2 22 7 12 12ZM2 12L12 17 22 12M2 17L12 22 22 17',
  db: 'M4 6C4 1 20 1 20 6S4 11 4 6V18C4 23 20 23 20 18V6M4 12C4 17 20 17 20 12',
  file: 'M14 3H5V21H19V8ZM14 3V8H19M8 17L12 13 16 17',
  clock: 'M21 12a9 9 0 11-18 0 9 9 0 0118 0M12 6V12L16 14',
  trend: 'M3 18L10 11 14 15 21 6M14 6H21V13',
  mouse: 'M4 3L21 12 14 14 12 21Z',
} as const
</script>

<script setup lang="ts">
defineProps<{ name: keyof typeof paths }>()
</script>

<template>
  <svg class="ui-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">
    <path :d="paths[name]" />
  </svg>
</template>
