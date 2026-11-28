<script setup>
defineProps({
  size: { type: Number, default: 34 },
});
</script>

<template>
  <span
    class="product-logo"
    :style="{ width: `${size}px`, height: `${size}px` }"
    aria-hidden="true"
  >
    <img src="/logo/jade-light-192.png" alt="" />
  </span>
</template>

<style scoped>
.product-logo {
  position: relative;
  display: inline-block;
  flex: none;
  line-height: 0;
  user-select: none;
  filter: drop-shadow(0 1px 2px rgba(17, 19, 22, 0.2));
}

.product-logo img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
</style>
