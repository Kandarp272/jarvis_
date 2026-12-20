# 💻 Shikshak Sahayak — Student App (छात्र सहायक)
## Technology Stack Specification (`TECH_STACK.md`)

This document details the complete technology choices, libraries, versions, and architectural justifications for the **Shikshak Sahayak Student App**.

---

## 1. Technology Matrix Overview

| Category | Primary Technology | Version | Key Justification |
|---|---|---|---|
| **Mobile Framework** | **React Native + Expo** | SDK 51+ / RN 0.74+ | Rapid iteration, cross-platform Android/PWA, OTA updates via EAS. |
| **Language** | **TypeScript** | 5.4+ | End-to-end type safety across API contracts and offline database schemas. |
| **Styling & Design Tokens** | **NativeWind (Tailwind CSS)** | v4.0+ | Fast compilation, zero runtime overhead, responsive utility classes matching the Shikshak web theme. |
| **Navigation** | **Expo Router** | v3.5+ | File-based, deeply linkable, native-feel transitions with typed routing. |
| **Offline Database** | **WatermelonDB / Expo SQLite** | 0.27+ / 14.0+ | Lazy loading, observable queries, millions of records rendered at 60 FPS on low-end Android hardware. |
| **Client State & Cache** | **Zustand + TanStack Query** | Zustand 4.5+ / React Query 5.x | Minimal boilerplate, optimistic UI updates, background polling, and automated offline request queuing. |
| **Encrypted Local Storage** | **react-native-mmkv** | 2.12+ | 30x faster than AsyncStorage for caching tokens, offline streaks, and preferences. |
| **Audio & Media** | **Expo AV / react-native-sound** | 14.0+ | Low-latency playback of 16kHz lecture recordings and AI voice tutor streaming. |
| **Camera & Document Scanner** | **Expo Camera + ImageManipulator** | 15.0+ | On-device perspective cropping and black-and-white contrast enhancement for handwritten homework. |
| **Math & Formula Renderer** | **react-native-katex / MathView** | Latest | Flawless rendering of CBSE/GSEB equations, fractions, and square roots. |
| **Cloud Backend & Database** | **Supabase (PostgreSQL 15)** | Cloud Managed | Built-in Row Level Security (RLS), Realtime WebSocket engine, Edge Functions, and generous free tier. |
| **Serverless Compute** | **Supabase Edge Functions / Deno** | 1.40+ | Sub-50ms cold-start serverless endpoints running the Gemini multi-model ladder. |
| **Hosting & Web PWA** | **Vercel + Railway** | Production | Global edge network for Web PWA distribution; Railway for long-running synchronization jobs. |
| **AI & Multimodal Engine** | **Google Gemini Multi-Model API** | Live / 2.5 Flash | Shared ladder architecture (`core/gemini.py`): 3.1 Flash Live, 2.5 Flash, 2.5 Flash-Lite, and OpenRouter fallback. |

---

## 2. Frontend & Mobile Client Architecture

### 2.1 Expo Managed Workflow & Native Modules
To ensure the app can be compiled effortlessly into a lightweight Android APK (<25 MB) and installed on affordable school smartphones:
- **Expo Prebuild & Config Plugins:** Utilized for camera hardware permissions, audio recording foreground services, and deep linking.
- **Over-The-Air (OTA) Updates via EAS Update:** Allows deploying bug fixes and CBSE syllabus updates directly to student devices without requiring manual Play Store updates over low bandwidth.

### 2.2 Offline-First Data Architecture (WatermelonDB)
Conventional React Native apps using plain `AsyncStorage` or unindexed SQLite lock the JavaScript bridge when querying large lecture transcripts or hundreds of quiz records.
- **Why WatermelonDB?**
  1. Built directly on top of SQLite with JSI (JavaScript Interface).
  2. Lazy loading: Only loads what is currently rendered on screen (critical for low RAM devices).
  3. Reactive / Observable: UI automatically re-renders when background sync pulls new lectures from the Smartboard.

```typescript
// Example Model definition: LectureModel.ts
import { Model } from '@nozbe/watermelondb';
import { field, date, readonly } from '@nozbe/watermelondb/decorators';

export class LectureModel extends Model {
  static table = 'lectures';

  @field('server_id') serverId!: string;
  @field('subject') subject!: string;
  @field('topic') topic!: string;
  @field('summary_en') summaryEn!: string;
  @field('summary_hi') summaryHi!: string;
  @field('audio_url') audioUrl!: string;
  @field('is_downloaded') isDownloaded!: boolean;
  @date('created_at') createdAt!: Date;
}
```

---

## 3. Backend & Cloud Infrastructure

### 3.1 Supabase Backend Integration
- **PostgreSQL 15 Database:** Houses relational schemas for schools, classes, students, attendance, and assignments.
- **Supabase Realtime:** Powers the live Smartboard sync. When a teacher starts an attendance scan or publishes a quiz on `Mark-LV-main`, an event is broadcast over WebSockets directly to active student clients in that class.
- **Storage Buckets:**
  - `lectures-audio-public`: Compressed audio clips (mono Opus/AAC).
  - `homework-scans-private`: Student homework scans protected by RLS (only visible to the student and their class teacher).

### 3.2 Serverless AI Orchestration (Supabase Edge Functions)
AI doubt resolution requests are processed via Deno Edge Functions rather than making direct client-to-Gemini calls:
- **API Key Security:** Prevents exposing Google Gemini API keys in the client APK bundle.
- **Token Budgeting & Rate Limiting:** Enforces maximum requests per student per day to prevent quota abuse.
- **Curriculum Guardrails:** Injects CBSE/GSEB standard prompts and Hindi/Gujarati translation templates before dispatching to the LLM.

---

## 4. Multi-Language & Vernacular Support

The Student App supports three core language profiles via `i18next` and `react-i18next`:
1. **English (CBSE Standard):** Standard English interface with NCERT academic terminology.
2. **Hindi (हिंदी):** Fully translated UI with Devanagari numerals and culturally familiar idioms.
3. **Gujarati (ગુજરાતી):** Tailored for GSEB state board schools across Gujarat (Ahmedabad, Surat, Rajkot, etc.).
4. **Hinglish Mode:** Latin script with conversational Hindi/English mix, highly popular among Indian youth.

---

## 5. Development & DevOps Pipeline

```bash
# Development Scripts
npm run start        # Launch Expo dev server with Metro bundler
npm run android      # Build and run on connected Android device / emulator
npm run web          # Run PWA version in browser
npm run test         # Run unit tests via Vitest
npm run typecheck    # Validate TypeScript types without emit
npm run lint         # ESLint check for React Native best practices
npm run build:apk    # Trigger EAS cloud build for standalone Android APK
```
