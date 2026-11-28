<script setup>
defineProps({
  tone: { type: String, default: "error" },
  message: { type: String, default: "" },
  title: { type: String, default: "" },
});
</script>

<template>
  <div v-if="message" class="alert" :class="`alert-${tone}`" role="alert">
    <strong v-if="title">{{ title }}：</strong>{{ message }}
  </div>
</template>
