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
  isolation: isolate;
  line-height: 0;
  user-select: none;
  filter: drop-shadow(0 1px 2px rgba(17, 19, 22, 0.18));
}

.product-logo::before {
  content: "";
  position: absolute;
  inset: -18%;
  z-index: 0;
  border-radius: 34%;
  pointer-events: none;
  background: radial-gradient(
    circle,
    rgba(255, 253, 245, 0.9) 0%,
    rgba(200, 220, 205, 0.38) 42%,
    transparent 70%
  );
  filter: blur(7px);
  opacity: 0.4;
  animation: jade-halo 5.6s ease-in-out infinite;
}

.product-logo img {
  position: relative;
  z-index: 1;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
  animation: jade-float 6.8s ease-in-out infinite;
  will-change: transform;
}

.product-logo::after {
  content: "";
  position: absolute;
  inset: 7%;
  z-index: 2;
  border-radius: 27%;
  pointer-events: none;
  background: linear-gradient(
    115deg,
    transparent 20%,
    rgba(255, 255, 255, 0.7) 43%,
    rgba(255, 255, 255, 0.08) 53%,
    transparent 72%
  );
  background-size: 220% 100%;
  background-position: 140% 0;
  mix-blend-mode: screen;
  opacity: 0;
  animation: jade-sheen 5.8s ease-in-out infinite;
}

@keyframes jade-float {
  0%,
  100% {
    transform: translateY(0) scale(1);
  }
  50% {
    transform: translateY(-1px) scale(1.015);
  }
}

@keyframes jade-halo {
  0%,
  100% {
    transform: scale(0.94);
    opacity: 0.28;
  }
  50% {
    transform: scale(1.08);
    opacity: 0.55;
  }
}

@keyframes jade-sheen {
  0%,
  12% {
    background-position: 140% 0;
    opacity: 0;
  }
  30% {
    opacity: 0.62;
  }
  64% {
    background-position: -60% 0;
    opacity: 0.16;
  }
  76%,
  100% {
    background-position: -60% 0;
    opacity: 0;
  }
}

@media (prefers-reduced-motion: reduce) {
  .product-logo::before,
  .product-logo img,
  .product-logo::after {
    animation: none;
  }
}
</style>
