"use client";

import { Command, Keyboard, X } from "lucide-react";
import type React from "react";
import { useEffect } from "react";

interface KeyboardShortcutsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface ShortcutItem {
  keys: string[];
  description: string;
  category: "Playback" | "Trimming" | "Navigation";
}

const SHORTCUTS: ShortcutItem[] = [
  { keys: ["Space", "K"], description: "Toggle play / pause", category: "Playback" },
  { keys: ["J"], description: "Seek backward 2 seconds", category: "Playback" },
  { keys: ["L"], description: "Seek forward 2 seconds", category: "Playback" },
  { keys: ["I"], description: "Set trim in-point (start)", category: "Trimming" },
  { keys: ["O"], description: "Set trim out-point (end)", category: "Trimming" },
  { keys: ["←"], description: "Step backward 0.1s frame nudge", category: "Trimming" },
  { keys: ["→"], description: "Step forward 0.1s frame nudge", category: "Trimming" },
  { keys: ["?"], description: "Open keyboard shortcuts guide", category: "Navigation" },
  { keys: ["Esc"], description: "Close any modal or drawer", category: "Navigation" },
];

export const KeyboardShortcutsModal: React.FC<KeyboardShortcutsModalProps> = ({
  isOpen,
  onClose,
}) => {
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const categories = ["Playback", "Trimming", "Navigation"] as const;

  return (
    <div
      className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Keyboard shortcuts"
    >
      <button
        type="button"
        aria-label="Close keyboard shortcuts overlay"
        onClick={onClose}
        className="fixed inset-0 bg-transparent cursor-default"
      />
      <div className="relative z-10 bg-studio-900 border border-studio-700/80 rounded-xl max-w-lg w-full max-h-[85vh] flex flex-col p-5 shadow-2xl ring-1 ring-white/5">
        {/* Header */}
        <div className="flex items-center justify-between pb-3 border-b border-studio-800">
          <div>
            <h3 className="font-medium text-studio-100 text-sm tracking-tight flex items-center gap-2">
              <Keyboard className="w-4 h-4 text-tally-amber" />
              <span>Keyboard shortcuts</span>
            </h3>
            <p className="text-xs text-studio-400 mt-0.5">Hardware NLE editing hotkeys</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close keyboard shortcuts"
            className="text-studio-400 hover:text-white text-xs font-mono p-1 rounded hover:bg-studio-800 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Shortcuts List */}
        <div className="py-4 space-y-5 overflow-y-auto flex-1">
          {categories.map((cat) => (
            <div key={cat} className="space-y-2">
              <div className="text-[11px] font-mono text-studio-400 uppercase tracking-wider font-medium">
                {cat}
              </div>
              <div className="space-y-1.5">
                {SHORTCUTS.filter((s) => s.category === cat).map((item) => (
                  <div
                    key={`${cat}-${item.description}`}
                    className="flex items-center justify-between py-1.5 px-2.5 rounded bg-studio-950 border border-studio-800 text-xs font-mono"
                  >
                    <span className="text-studio-200">{item.description}</span>
                    <div className="flex items-center gap-1">
                      {item.keys.map((k) => (
                        <kbd
                          key={`${item.description}-${k}`}
                          className="px-2 py-0.5 rounded bg-studio-850 border border-studio-700 text-studio-100 text-[11px] shadow-sm font-semibold"
                        >
                          {k}
                        </kbd>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>

        {/* Footer */}
        <div className="pt-3 border-t border-studio-800 flex items-center justify-between text-[11px] font-mono text-studio-500">
          <span>Press <kbd className="px-1.5 py-0.5 rounded bg-studio-800 border border-studio-700 text-studio-300">?</kbd> anywhere to toggle this guide</span>
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-1 bg-studio-800 hover:bg-studio-700 text-studio-200 rounded text-xs transition-colors"
          >
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
};
