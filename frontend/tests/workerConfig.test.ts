import { describe, expect, it } from "vitest";
import { DEFAULT_LOCAL_WORKER_URL, normalizeWorkerUrl } from "@/lib/workerConfig";

describe("workerConfig", () => {
  it("normalizes empty, localhost, and remote worker URLs safely", () => {
    expect(normalizeWorkerUrl("")).toBe(DEFAULT_LOCAL_WORKER_URL);
    expect(normalizeWorkerUrl("localhost:8000/")).toBe("http://localhost:8000");
    expect(normalizeWorkerUrl("127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
    expect(normalizeWorkerUrl("my-worker.modal.run/")).toBe("https://my-worker.modal.run");
    expect(normalizeWorkerUrl("https://api.example.com/")).toBe("https://api.example.com");
  });
});
