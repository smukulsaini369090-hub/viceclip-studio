import { describe, expect, it, beforeEach } from "vitest";
import { resolveMediaUrl } from "@/lib/api";
import {
  DEFAULT_LOCAL_WORKER_URL,
  isLocalWorkerUrl,
  normalizeWorkerUrl,
} from "@/lib/workerConfig";

describe("workerConfig", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("normalizes empty, localhost, and remote worker URLs safely", () => {
    expect(normalizeWorkerUrl("")).toBe(DEFAULT_LOCAL_WORKER_URL);
    expect(normalizeWorkerUrl("localhost:8000/")).toBe("http://localhost:8000");
    expect(normalizeWorkerUrl("127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
    expect(normalizeWorkerUrl("my-worker.modal.run/")).toBe("https://my-worker.modal.run");
    expect(normalizeWorkerUrl("https://api.example.com/")).toBe("https://api.example.com");
  });

  it("blocks dangerous schemes, userinfo credentials, and protocol-relative media URLs", () => {
    expect(normalizeWorkerUrl("javascript:alert(1)")).toBe(DEFAULT_LOCAL_WORKER_URL);
    expect(normalizeWorkerUrl("data:text/html,<script>")).toBe(DEFAULT_LOCAL_WORKER_URL);
    expect(normalizeWorkerUrl("https://user:pass@worker.example.com/")).toBe("https://worker.example.com");

    expect(resolveMediaUrl("//evil.com/payload.mp4")).toBe("");
    expect(resolveMediaUrl("javascript:alert(1)")).toBe("");
    expect(resolveMediaUrl("/output/clips/dQw4w9WgXcQ/clip_1_variant_A.mp4")).toBe(
      `${DEFAULT_LOCAL_WORKER_URL}/output/clips/dQw4w9WgXcQ/clip_1_variant_A.mp4`,
    );
  });

  it("prevents substring host bypasses in isLocalWorkerUrl", () => {
    expect(isLocalWorkerUrl("http://127.0.0.1:8000")).toBe(true);
    expect(isLocalWorkerUrl("http://localhost:8000")).toBe(true);
    expect(isLocalWorkerUrl("https://evil.example/127.0.0.1")).toBe(false);
    expect(isLocalWorkerUrl("https://localhost.attacker.example")).toBe(false);
  });
});
