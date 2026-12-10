"use client";

import { useEffect, useState } from "react";
import { getWorkerBaseUrl, getWorkerToken, WORKER_CHANGED_EVENT } from "@/lib/workerConfig";
import type { PipelineTelemetry } from "@/types";

export function useTelemetry() {
  const [telemetry, setTelemetry] = useState<PipelineTelemetry>({
    stage: "idle",
    stage_label: "System Idle",
    progress_pct: 0,
    vram_used_mb: 0,
    vram_total_mb: 6144,
    vram_pct: 0,
    log_message: "Ready to analyze video.",
  });
  const [isConnected, setIsConnected] = useState(false);

  useEffect(() => {
    let es: EventSource | null = null;
    let retryTimeout: NodeJS.Timeout | null = null;
    let disposed = false;

    function connect() {
      if (disposed) return;
      if (retryTimeout) {
        clearTimeout(retryTimeout);
        retryTimeout = null;
      }
      if (es) {
        es.close();
        es = null;
      }

      try {
        const base = getWorkerBaseUrl();
        const tok = getWorkerToken();
        const sseUrl = tok
          ? `${base}/api/events/stream?token=${encodeURIComponent(tok)}`
          : `${base}/api/events/stream`;
        es = new EventSource(sseUrl);

        es.onopen = () => {
          if (!disposed) setIsConnected(true);
        };

        es.addEventListener("pipeline_event", (e) => {
          try {
            const data = JSON.parse(e.data);
            setTelemetry((prev) => ({
              ...prev,
              ...data,
            }));
          } catch (err) {
            console.error("Failed to parse pipeline_event", err);
          }
        });

        es.addEventListener("vram_heartbeat", (e) => {
          try {
            const data = JSON.parse(e.data);
            setTelemetry((prev) => ({
              ...prev,
              vram_used_mb: data.used_mb ?? prev.vram_used_mb,
              vram_total_mb: data.total_mb ?? prev.vram_total_mb,
              vram_pct: data.utilization_pct ?? prev.vram_pct,
              stage: data.current_stage !== "idle" ? data.current_stage : prev.stage,
            }));
          } catch (err) {
            console.error("Failed to parse vram_heartbeat", err);
          }
        });

        es.onerror = () => {
          if (!disposed) setIsConnected(false);
          if (es) {
            es.close();
            es = null;
          }
          if (!disposed) {
            retryTimeout = setTimeout(connect, 3000);
          }
        };
      } catch {
        if (!disposed) {
          setIsConnected(false);
          retryTimeout = setTimeout(connect, 3000);
        }
      }
    }

    const handleWorkerChange = () => {
      setIsConnected(false);
      connect();
    };

    connect();
    window.addEventListener(WORKER_CHANGED_EVENT, handleWorkerChange);

    return () => {
      disposed = true;
      window.removeEventListener(WORKER_CHANGED_EVENT, handleWorkerChange);
      if (es) es.close();
      if (retryTimeout) clearTimeout(retryTimeout);
    };
  }, []);

  return { telemetry, isConnected };
}
