<script setup>
defineProps({
  size: { type: Number, default: 34 },
});
</script>

<template>
  <span class="product-logo" :style="{ '--logo-size': `${size}px` }" aria-hidden="true">AI</span>
</template>

<style scoped>
.product-logo {
  display: grid;
  flex: none;
  place-items: center;
  width: var(--logo-size, 34px);
  height: var(--logo-size, 34px);
  border: 1px solid color-mix(in srgb, var(--cream) 24%, transparent);
  border-radius: calc(var(--logo-size, 34px) * 0.265);
  background:
    linear-gradient(155deg, color-mix(in srgb, var(--jade) 26%, var(--ink)), var(--ink) 62%),
    var(--ink);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.12),
    0 8px 18px -14px rgba(0, 0, 0, 0.7);
  color: var(--cream);
  font-family: var(--serif);
  font-size: calc(var(--logo-size, 34px) * 0.56);
  font-weight: 700;
  line-height: 1;
  user-select: none;
}

:global(:root[data-theme="dark"]) .product-logo {
  border-color: color-mix(in srgb, var(--navy) 18%, transparent);
  background: var(--cream);
  color: var(--navy);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.6),
    0 8px 18px -14px rgba(0, 0, 0, 0.45);
}
</style>
