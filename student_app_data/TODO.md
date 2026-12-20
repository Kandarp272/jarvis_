# 📝 Shikshak Sahayak — Student App (छात्र सहायक)
## Development Roadmap & Actionable Checklist (`TODO.md`)

This roadmap details the engineering milestones required to build, test, and release the **Shikshak Sahayak Student App**, transitioning from specification into the Q4 2026 production launch across 50 pilot schools in Gujarat and Bharat.

---

## 🎯 Phase 1: Foundation & Core Mobile Scaffolding (Sprint 1–2)

- [ ] **[P0] Initialize Expo Managed Project**
  - [ ] Set up Expo SDK 51+ with TypeScript and Expo Router v3 file-based routing.
  - [ ] Configure NativeWind v4 with the Shikshak brand theme tokens (`#F9F6F0`, `#4A6741`, `#E27D60`).
  - [ ] Configure `i18next` with English, Hindi, and Gujarati translations.
- [ ] **[P0] Database & Offline Engine**
  - [ ] Initialize Supabase client with persistent session handling via `react-native-mmkv`.
  - [ ] Set up WatermelonDB / Expo SQLite offline schema for `lectures`, `study_notes`, and `offline_queue`.
  - [ ] Build offline connectivity listener (`@react-native-community/netinfo`).
- [ ] **[P1] Authentication Flow**
  - [ ] Build School Code + Roll Number login screen (`/login`).
  - [ ] Implement JWT token storage in `Expo SecureStore`.

---

## 🎙️ Phase 2: Smartboard Node Integration & Classroom Rewind (Sprint 3–4)

- [ ] **[P0] Classroom Edge Connection (`Mark-LV-main`)**
  - [ ] Build mDNS / local LAN discovery to locate the Smartboard node (`http://<smartboard-ip>:8000`).
  - [ ] Implement zero-data direct sync for 16kHz lecture audio from `memory/lectures/` via `dashboard/server.py`.
- [ ] **[P0] Classroom Rewind UI**
  - [ ] Build audio player with waveform scrubber, playback speed controls (`0.75x` to `1.5x`), and 10s skip.
  - [ ] Implement bilingual notes viewer with tab toggles for English and Hindi/Gujarati.
  - [ ] Integrate `react-native-katex` for formula rendering.
- [ ] **[P1] Daily Attendance Hazri Badge**
  - [ ] Subscribe to Supabase Realtime channel for live face-scan updates from `tejas_engine.py run_scan`.
  - [ ] Render today's attendance status card with streak counter.

---

## 🤖 Phase 3: "Guru AI" Multimodal Doubt Solver (Sprint 5–6)

- [ ] **[P0] Serverless AI Ladder Function**
  - [ ] Deploy Supabase Edge Function integrating the Gemini multi-model ladder (`core/gemini.py`).
  - [ ] Implement Socratic prompt guardrails (hint-first pedagogical rules).
- [ ] **[P0] Interactive Chat Interface**
  - [ ] Build Server-Sent Events (SSE) streaming chat screen with markdown and KaTeX support.
  - [ ] Add tap-to-speak audio recording with local compression (16kHz mono).
- [ ] **[P1] Textbook Camera Scanner**
  - [ ] Implement document camera viewfinder with 4-corner bounding crop tool.
  - [ ] Implement on-device contrast enhancement filter for shadowed notebook pages.

---

## 🎮 Phase 4: Gyan Kendra (Gamified Quizzes & Homework) (Sprint 7–8)

- [ ] **[P0] Micro-Quiz Engine**
  - [ ] Build 5-question adaptive MCQ interface matching `actions/study_content.py` quiz structure.
  - [ ] Implement client-side instant answer grading with explanation modals.
  - [ ] Add confetti reward animation and Vidya Coins reward calculation.
- [ ] **[P1] Handwritten Homework Scanner ("Grihakarya")**
  - [ ] Build multi-page homework scanner (up to 5 pages per submission).
  - [ ] Connect with Gemini 2.5 Flash Vision for pre-submission completeness checks.
- [ ] **[P2] Gamification & Streaks**
  - [ ] Build daily streak logic and badges collection showcase.

---

## 🧪 Phase 5: Field Testing & Low-End Optimization (Sprint 9–10)

- [ ] **[P0] Low-End Android Performance Hardening**
  - [ ] Test cold start and memory usage on 2GB/3GB RAM test devices (Redmi 9A, Realme C-series).
  - [ ] Optimize image assets and enforce lazy loading on all lists.
  - [ ] Ensure full bundle size is < 25 MB.
- [ ] **[P0] Pilot School Rollout in Gujarat**
  - [ ] Deploy test builds to 50 pilot schools across Ahmedabad and Gandhinagar.
  - [ ] Collect feedback from students and teachers on vernacular clarity and offline sync reliability.
- [ ] **[P1] Bug Bashes & UI Polish**
  - [ ] Verify zero biometric leakage across all telemetry and logs.

---

## 🚀 Phase 6: Public Release (Q4 2026)

- [ ] **[P0] Production EAS Build & Play Store Submission**
  - [ ] Generate production Android App Bundle (AAB).
  - [ ] Prepare Google Play Store listing with bilingual screenshots and demo video.
- [ ] **[P0] Public Launch Announcement**
  - [ ] Update [shikshak-website.vercel.app](https://shikshak-website.vercel.app) to mark Student App as Live!
