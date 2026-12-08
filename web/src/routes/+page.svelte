<script lang="ts">
  import { onMount } from "svelte";
  import { createVorClient, type Health } from "@vor/client";

  const client = createVorClient();
  let health = $state<Health | null>(null);
  let failed = $state(false);

  async function load() {
    try {
      const { data } = await client.GET("/v1/health");
      health = data ?? null;
      failed = !data;
    } catch {
      health = null;
      failed = true;
    }
  }

  onMount(load);
</script>

<main>
  <h1>vor</h1>
  {#if health?.status === "ok"}
    <p>{health.status} · schema {health.schema_revision}</p>
  {:else if failed || health}
    <p>unavailable</p>
  {:else}
    <p>…</p>
  {/if}
  <button onclick={load}>Refresh</button>
</main>
