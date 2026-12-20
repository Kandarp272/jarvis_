# 📱 Shikshak Sahayak — Student App (छात्र सहायक)
### India's AI Classroom Companion, Built for Bharat 🇮🇳

[![Status: Beta Specification](https://img.shields.io/badge/Status-Beta_Spec-orange.svg)](https://shikshak-website.vercel.app)
[![Ecosystem: Shikshak Sahayak](https://img.shields.io/badge/Ecosystem-Shikshak_Sahayak_5--in--1-4A6741.svg)](https://shikshak-website.vercel.app)
[![Platform: React Native / Expo](https://img.shields.io/badge/Platform-React_Native_|_Expo-blue.svg)](https://expo.dev)
[![Backend: Supabase + Railway](https://img.shields.io/badge/Backend-Supabase_|_Railway-3ECF8E.svg)](https://supabase.com)
[![AI Engine: Gemini Multi-Model Ladder](https://img.shields.io/badge/AI_Engine-Gemini_3.1_Live_Ladder-4285F4.svg)](file:///c:/Users/project/Desktop/Mark-LV-main/core/gemini.py)

---

## 🌟 Overview

The **Shikshak Sahayak Student App** is the mobile-first student companion in the **Shikshak Sahayak** 5-app educational suite. It connects directly with the **Classroom Smartboard Node (`Mark-LV-main` / ANANTA 1.0)**, delivering real-time classroom lecture summaries, 24/7 AI-guided doubt clearing, gamified homework practice, and offline-first revision to school students across India.

> "Advanced AI tools shouldn't be reserved for elite international schools. Our mission is to build an India-first, affordable, and offline-resilient ecosystem that empowers every student in Bharat to learn without friction." — *Kandarp, Founder*

---

## 🌐 The 5-App Shikshak Sahayak Ecosystem

```
┌────────────────────────────────────────────────────────────────────────┐
│                      SHIKSHAK SAHAYAK ECOSYSTEM                        │
└────────────────────────────────────────────────────────────────────────┘
                                    │
    ┌───────────────┬───────────────┼───────────────┬────────────────┐
    ▼               ▼               ▼               ▼                ▼
[Smartboard App] [Teacher App] [Student App]  [Parent App]    [Admin Dashboard]
 (Alpha Node)      (PWA)       (Mobile / PWA)   (Alpha)          (Design)
  Mark-LV-main    Automated      ★ THIS REPO ★    Class Stream    School-wide
  Webcam / Mic    Grading &      Doubt Solver,    Attendance      Analytics &
  Facial Hazri    Monitoring     Lecture Rewind,  Daily Alerts    Timetables
  Offline Core    Push Alerts    Gamified Quizzes Insights
```

---

## ✨ Core Highlights & Features

| Feature | Description |
|---|---|
| 🎙️ **Classroom Rewind** | Access auto-transcribed audio recordings and bilingual (English + Hindi) notes generated directly on the classroom smartboard (`actions/lecture_notes.py`). |
| 🧑‍🏫 **Guru AI Doubt Solver** | Ask questions via voice, typing, or photos of textbook problems. Employs Socratic hints rather than answer dumping. |
| ⚡ **Offline-First Vault** | Download study materials with one tap. Access notes, formulas, and flashcards even without home internet. |
| 🎮 **Gyan Kendra (Gamified Quizzes)** | Adaptive CBSE/GSEB micro-quizzes with instant grading, streaks, badges, and Vidya Coins. |
| 📷 **Grihakarya (Homework Scanner)** | Scan handwritten notebook homework using the camera. AI pre-checks completeness before submission to the teacher. |
| 🛡️ **DPDP 2023 Privacy First** | Zero facial biometrics or video streams stored on the student app. Compliant with Indian data protection laws. |

---

## 🏗️ Architecture & Smartboard Node Integration

The Student App communicates on two channels:
1. **Cloud Sync Channel:** Connects to PostgreSQL via Supabase and Railway for cloud-hosted assignments, user progress, and global doubt resolution.
2. **Classroom Edge Channel:** Detects the classroom Smartboard node (`Mark-LV-main`) over local school Wi-Fi via mDNS / HTTP (`http://<smartboard-ip>:8000`) for high-speed, zero-data offline syncing of heavy lecture audio and daily rosters.

---

## 📂 Documentation Directory Index

This `student_app_data/` folder contains the complete, production-ready engineering specifications for building the Student App:

| Document | Purpose |
|---|---|
| 📄 [`PRD.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/PRD.md) | **Product Requirements Document:** User personas, problem statement, functional & non-functional requirements, and success metrics. |
| 🤖 [`AGENTS.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/AGENTS.md) | **AI Agent Architecture:** Guru AI prompts, lecture summarization engine, multi-model fallback ladder, and anti-cheating guardrails. |
| 🏛️ [`ARCHITECTURE.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/ARCHITECTURE.md) | **System Architecture:** Edge-to-cloud data flow, sequence diagrams, local cache sync, and privacy boundary. |
| 💻 [`TECH_STACK.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/TECH_STACK.md) | **Tech Stack Specification:** React Native, Expo SDK, Supabase, TypeScript, NativeWind, WatermelonDB, and Gemini API. |
| 🗄️ [`DATABASE.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/DATABASE.md) | **Database & Schema Design:** PostgreSQL schemas, tables, RLS security policies, and offline SQLite cache mappings. |
| 🔌 [`API.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/API.md) | **API & WebSocket Contracts:** REST endpoints, real-time channels, request/response JSON payloads, and error codes. |
| 🎨 [`UI.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/UI.md) | **UI & Screen Flow Specification:** Screen hierarchy, interaction states, wireframe layouts, and offline state UX. |
| 📐 [`DESIGN_SYSTEM.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/DESIGN_SYSTEM.md) | **Design System:** Palette (`#F9F6F0`, `#4A6741`, `#E27D60`), typography (Serif + Sans), button tokens, and iconography. |
| 🔐 [`ENV.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/ENV.md) | **Environment Configuration:** Public & private keys, Supabase URLs, Gemini API ladder keys, and security best practices. |
| 📝 [`TODO.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/TODO.md) | **Roadmap & Actionable Checklist:** Phased sprint backlog from Alpha to Beta to v1.0 deployment. |
| 📜 [`CHANGELOG.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/CHANGELOG.md) | **Release History & Changelog:** Version tracking and milestone notes. |

---

## 🚀 Quickstart for Developers

### Prerequisites
- Node.js 18.x or 20.x LTS
- npm or yarn or pnpm
- Expo CLI (`npm install -g expo-cli`)
- Android Studio / Android Device with Expo Go (for mobile testing)
- Python 3.10+ (if running the local `Mark-LV-main` Smartboard node alongside)

### Installation
```bash
# 1. Navigate to the student app root
cd student_app_data

# 2. Install dependencies
npm install

# 3. Configure environment variables
cp .env.example .env.local

# 4. Start the Expo development server
npx expo start
```

### Connecting to Local Smartboard Node
To test real-time lecture sync with your local machine running `main.py`:
1. Start the smartboard server: `python main.py` (serves dashboard and API on port 8000).
2. Set `EXPO_PUBLIC_SMARTBOARD_LAN_URL=http://localhost:8000` in `.env.local`.
3. The student app will discover the local attendance roster and lecture audio recordings directly!

---

## 🇮🇳 Built for Bharat
Developed with care in **Ahmedabad, Gujarat** for students, teachers, and classrooms across India.
