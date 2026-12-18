"use client";

import { useEffect, useState } from "react";
import { getWorkerBaseUrl, getWorkerToken, WORKER_CHANGED_EVENT } from "@/lib/workerConfig";
import type { PipelineTelemetry } from "@/types";

const BASE_RETRY_MS = 2000;
const MAX_RETRY_MS = 30000;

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
    let retryTimeout: ReturnType<typeof setTimeout> | null = null;
    let retryAttempt = 0;
    let disposed = false;

    function clearRetry() {
      if (retryTimeout) {
        clearTimeout(retryTimeout);
        retryTimeout = null;
      }
    }

    function scheduleReconnect() {
      if (disposed || document.hidden) return;
      clearRetry();
      const exp = Math.min(MAX_RETRY_MS, BASE_RETRY_MS * 2 ** Math.min(retryAttempt, 5));
      const jitter = Math.floor(Math.random() * 600);
      retryAttempt += 1;
      retryTimeout = setTimeout(connect, exp + jitter);
    }

    function connect() {
      if (disposed || document.hidden) return;
      clearRetry();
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
          retryAttempt = 0;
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
            const nextUsed = data.used_mb;
            const nextTotal = data.total_mb;
            const nextPct = data.utilization_pct;
            const nextStage = typeof data.current_stage === "string" ? data.current_stage : undefined;
            setTelemetry((prev) => {
              const resolvedUsed = nextUsed ?? prev.vram_used_mb;
              const resolvedTotal = nextTotal ?? prev.vram_total_mb;
              const resolvedPct = nextPct ?? prev.vram_pct;
              const resolvedStage = nextStage ?? prev.stage;
              if (
                resolvedUsed === prev.vram_used_mb &&
                resolvedTotal === prev.vram_total_mb &&
                resolvedPct === prev.vram_pct &&
                resolvedStage === prev.stage
              ) {
                return prev;
              }
              return {
                ...prev,
                vram_used_mb: resolvedUsed,
                vram_total_mb: resolvedTotal,
                vram_pct: resolvedPct,
                stage: resolvedStage,
              };
            });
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
          scheduleReconnect();
        };
      } catch {
        if (!disposed) {
          setIsConnected(false);
          scheduleReconnect();
        }
      }
    }

    const handleWorkerChange = () => {
      retryAttempt = 0;
      setIsConnected(false);
      connect();
    };

    const handleVisibilityChange = () => {
      if (document.hidden) {
        clearRetry();
        if (es) {
          es.close();
          es = null;
        }
      } else if (!disposed) {
        retryAttempt = 0;
        connect();
      }
    };

    connect();
    window.addEventListener(WORKER_CHANGED_EVENT, handleWorkerChange);
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      disposed = true;
      window.removeEventListener(WORKER_CHANGED_EVENT, handleWorkerChange);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      if (es) es.close();
      clearRetry();
    };
  }, []);

  return { telemetry, isConnected };
}
