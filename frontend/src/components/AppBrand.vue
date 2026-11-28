<script setup>
defineProps({ clickable: { type: Boolean, default: false } })
const emit = defineEmits(['home'])
</script>

<template>
  <component :is="clickable ? 'button' : 'span'" class="app-brand"
    :type="clickable ? 'button' : undefined"
    :aria-label="clickable ? '回到首页' : undefined"
    @click="clickable && emit('home')">
    <img src="/assets/preg-companion-mark.svg" width="32" height="32" alt="">
    <span>孕期陪伴</span>
  </component>
</template>

<style scoped>
.app-brand {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  margin: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-primary);
  font: inherit;
  font-weight: 600;
  white-space: nowrap;
}

.app-brand img { flex: none; }

button.app-brand {
  min-block-size: 2.75rem;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}

button.app-brand:is(:hover, :focus-visible) span {
  text-decoration: underline;
  text-underline-offset: 3px;
}

button.app-brand:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
  border-radius: var(--radius-sm);
}
</style>
