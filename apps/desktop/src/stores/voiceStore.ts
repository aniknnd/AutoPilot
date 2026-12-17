import { create } from "zustand";
import type { VoiceStateName } from "../types/api";

interface VoiceState {
  state: VoiceStateName;
  setState: (s: VoiceStateName) => void;
  level: number; // 0..1 microphone amplitude for the waveform
  setLevel: (v: number) => void;
  notice: string | null;
  setNotice: (n: string | null) => void;
}

export const useVoiceStore = create<VoiceState>((set) => ({
  state: "IDLE",
  setState: (state) => set({ state }),
  level: 0,
  setLevel: (level) => set({ level }),
  notice: null,
  setNotice: (notice) => set({ notice }),
}));
