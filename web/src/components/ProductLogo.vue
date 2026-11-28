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
    <img class="logo-on-light" src="/logo/jade-dark-192.png" alt="" />
    <img class="logo-on-dark" src="/logo/jade-light-192.png" alt="" />
  </span>
</template>

<style scoped>
.product-logo {
  position: relative;
  display: inline-block;
  flex: none;
  line-height: 0;
  user-select: none;
}

.product-logo img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.product-logo .logo-on-dark {
  display: none;
}

:global(:root[data-theme="dark"]) .product-logo .logo-on-light {
  display: none;
}

:global(:root[data-theme="dark"]) .product-logo .logo-on-dark {
  display: block;
}
</style>
