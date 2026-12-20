# 📋 Shikshak Sahayak — Student App (छात्र सहायक)
## Product Requirements Document (PRD)

**Version:** 1.0.0-Beta  
**Date:** October 2026  
**Status:** In Active Specification / Beta Development  
**Target Delivery:** Q4 2026 (v1.0 Public Release)  
**Author:** Shikshak Sahayak Engineering & Product Team  
**Aligned With:** [Shikshak Sahayak Ecosystem](https://shikshak-website.vercel.app) & [ANANTA / Mark-LV Smartboard Edge Node](file:///c:/Users/project/Desktop/Mark-LV-main)

---

## 1. Executive Summary & Vision

### 1.1 Vision Statement
To provide every student across Bharat—regardless of socio-economic background, geographic location, or internet reliability—with an affordable, bilingual, and empathetic AI learning companion directly linked to their physical classroom smartboard.

### 1.2 The Problem in Indian Classrooms
While modern EdTech tools cater primarily to English-fluent students in Tier-1 cities with high-speed internet, over 85% of Indian students attend state-board or CBSE schools in Tier-2/3 cities and rural districts where:
1. **Blackboard Notes Evaporate:** Once erased from the blackboard, lecture explanations and chalkboard diagrams are lost forever.
2. **The "Hesitation Barrier":** Students in 40+ pupil classrooms hesitate to raise their hands and clarify foundational doubts.
3. **Monotonous Homework:** Static paper homework lacks real-time feedback, leading to rote copying without understanding.
4. **The Language Friction:** Textbooks in English or formal vernacular create comprehension bottlenecks for students thinking in Hinglish or colloquial regional languages (Hindi, Gujarati).
5. **Erratic Connectivity:** Solutions requiring uninterrupted 5G or broadband fail in classrooms and homes with spotty 2G/3G or intermittent Wi-Fi.

### 1.3 The Solution: Shikshak Sahayak Student App
The **Shikshak Sahayak Student App** is the mobile student pillar of the 5-app ecosystem. It connects seamlessly with the classroom's **Smartboard App (`Mark-LV-main` / ANANTA 1.0 console)**:
- **Classroom Rewind:** Receives auto-transcribed audio lectures and bilingual summary notes recorded on the Smartboard.
- **Guru AI (Doubt Assistant):** 24/7 multimodal AI tutor that explains complex CBSE/GSEB concepts step-by-step using text, audio, and camera-based image queries in Hindi, Gujarati, and English.
- **Gamified Homework & Quizzes:** Interactive NCERT-aligned practice sets with instant grading, streaks, and XP points.
- **Offline-First Resilience:** Downloads classroom materials when at school Wi-Fi or home connectivity; functions completely offline.

---

## 2. User Personas & Target Demographics

### Persona 1: Aarav Patel (Class 8, GSEB / CBSE Gujarati Medium, Ahmedabad)
- **Profile:** 13 years old. Uses an entry-level Android smartphone shared with his family. 
- **Pain Point:** Understands science concepts verbally when the teacher explains in Gujarati/Hindi, but struggles with English terminology in written exam answers.
- **Goal:** Wants audio lecture recaps in simple Hindi/Gujarati and instant doubt help before exams.

### Persona 2: Priya Sharma (Class 10, CBSE, Tier-2 Uttar Pradesh)
- **Profile:** 15 years old. Preparing for board exams. Has limited home Wi-Fi; uses a prepaid 1.5GB/day mobile data pack.
- **Pain Point:** Gets stuck solving Math and Physics problems late at night with no one to ask.
- **Goal:** Snaps a photo of a textbook problem, receives a step-by-step hint without just being spoon-fed the final answer, and practices similar questions offline.

### Persona 3: Ramesh Kumar (Teacher, Secondary Class VII-B)
- **Profile:** Uses `Mark-LV-main` Smartboard Node in class.
- **Goal:** Needs homework to be automatically distributed to students' phones without printing paper sheets, and wants visibility into common doubt topics.

---

## 3. Product Principles & Tenets

1. **Bharat-First (भारत के लिए):** Native bilingualism (Hinglish, Shuddh Hindi, Gujarati, English). Simple, intuitive icons that do not require high digital literacy.
2. **Edge-to-Cloud-to-Phone Continuity:** Tight synergy with the Smartboard node (`Mark-LV-main`). Whatever happens on the smartboard reflects automatically on the student's phone.
3. **Empathy over Spoon-Feeding:** The AI acts as a patient teacher (Guru), prompting Socratic reflection rather than just dumping answers for homework fraud.
4. **Zero Luxury Assumptions:** Optimized for ₹7,000 Android phones (2GB/3GB RAM), small screens, and 2G/3G speeds. Audio and text bundles are compressed (<2MB downloads).
5. **DPDP Act 2023 Compliant:** Strict biometric privacy. No facial photos or biometric templates ever touch the student app or cloud; only hashed student IDs and anonymized attendance presence flags.

---

## 4. Feature Specifications (Functional Requirements)

### FR-1: Student Onboarding & Smartboard Sync
- **QR / Roll Number Pairing:** Student logs in with their School Code + Roll Number or scans a one-time onboarding QR code displayed on the Smartboard during enrollment (`tejas_control enroll`).
- **Profile Setup:** Grade (Class 6–12), Board (CBSE / GSEB / State), preferred medium (English, Hindi, Gujarati).
- **Offline Profile Token:** Secure JWT stored in encrypted local storage (`SecureStore`), enabling offline session authentication.

### FR-2: Today’s Classroom Feed ("Aaj Ka Abhyaas" / आज का अभ्यास)
- **Daily Timeline:** Chronological timeline showing today's subjects, periods, and attendance status.
- **Attendance Badge:** Displays daily presence recorded via the Smartboard facial scan (`tejas_control start`).
- **Live Classroom Noticeboard:** Urgent announcements broadcast by the school administration or class teacher.

### FR-3: Classroom Rewind (Lecture Audio & Bilingual Notes)
- **Audio Highlights:** Compressed audio snippets recorded via `actions/lecture_notes.py` (mono 16kHz Opus compressed to ~5MB per 30-min period).
- **Two-Part Bilingual Notes:**
  - Part 1: Clear, concise English (CBSE NCERT style definitions, formulas, and examples).
  - Part 2: Simplified Hindi / Gujarati translation (सरल भाषा में मुख्य बातें और उदाहरण).
- **Topic Keyboards & Flashcards:** Extracted key concepts, formulas, and vocabulary generated directly from the Smartboard lesson.

### FR-4: "Guru AI" — Multimodal Doubt Assistant
- **Input Modalities:**
  - **Voice Query:** Tap-and-speak in Hindi, Gujarati, Hinglish, or English.
  - **Photo of Textbook / Notebook:** Crop tool to capture a specific math problem or science diagram.
  - **Text Chat:** Fast keyboard query input.
- **AI Response Engine:** Powered by the shared multi-model ladder (Gemini 3.1 Flash Live / Gemini 2.5 Flash / Flash-Lite / OpenRouter fallback).
- **Pedagogical Guardrails:**
  - Step 1: Identifies underlying concept ("This question is about Quadratic Equations / द्विघात समीकरण").
  - Step 2: Guides through the first step ("What is the value of discriminant $b^2 - 4ac$?").
  - Step 3: Provides complete breakdown only upon student request.
- **Audio Read-Aloud:** Tap the speaker icon to hear the answer in a natural Indian accent.

### FR-5: Interactive Quizzes & Gamification ("Gyan Kendra" / ज्ञान केंद्र)
- **Instant Board Quizzes:** Quizzes initiated on the Smartboard (`actions/study_content.py output='quiz'`) appear simultaneously on student devices for live or after-class practice.
- **Micro-Quiz Engine:** 5-question adaptive quizzes with instant evaluation, explanations, and score tracking.
- **Streak & Coin Rewards:**
  - Daily Study Streak (fire icon counter).
  - "Vidya Coins" earned for completing quizzes and assignments.
  - Badges: "Math Master", "Curious Learner", "7-Day Streak Warrior".

### FR-6: Assignment Submission & AI Pre-Check ("Grihakarya" / गृहकार्य)
- **Assignment Inbox:** List of active, pending, and graded assignments assigned by the teacher.
- **Handwritten Homework Scan:** Built-in document camera scanner to photograph homework pages with auto-perspective correction and contrast boost.
- **AI Pre-Submission Review:**
  - Checks if all questions are attempted.
  - Flags illegible handwriting or blurry images before final submission.
- **Teacher Review Sync:** Uploaded images sync to Supabase Storage; teacher reviews via Teacher PWA or Smartboard console.

### FR-7: Offline Library & Download Vault
- **One-Tap Offline Download:** Download entire chapters, notes, and quiz sets for offline study.
- **Automatic Sync Protocol:** Whenever the device connects to Wi-Fi (e.g., at school), the app quietly updates the offline cache via delta sync.
- **Low-Storage Guard:** Automatically trims cached audio older than 14 days while keeping text notes indefinitely.

---

## 5. Non-Functional Requirements (NFR)

| Metric | Target | Rationale |
|---|---|---|
| **Cold Start Time** | < 1.8 seconds on 3GB RAM device | Quick access in fast-paced school environments |
| **Doubt Response Latency** | First token < 800ms; full response < 2.5s | Maintains interactive conversational flow |
| **App Bundle Size** | < 25 MB (Android APK / AAB) | Minimal data consumption during download |
| **Offline Capability** | 100% of cached notes, quizzes, and history available offline | Essential for rural and erratic connectivity |
| **Battery Consumption** | < 4% drain per 30 minutes of active use | Preserves battery on older, degraded devices |
| **Biometric Privacy** | Zero facial biometrics stored on mobile | Full compliance with DPDP Act 2023 & school trust |

---

## 6. Success Metrics & Key Performance Indicators (KPIs)

1. **Doubt Resolution Success:** > 80% of doubts answered without the student needing to rephrase or abandon.
2. **Offline Resilience Index:** > 40% of all quiz sessions completed without an active internet connection.
3. **Homework Completion Uplift:** 25% increase in timely assignment submissions compared to baseline paper homework.
4. **Smartboard Lecture Engagement:** Over 65% of enrolled students review Smartboard lecture audio or notes within 24 hours of class.
5. **Pilot Adoption:** 50 pilot schools actively using the Student App in Gujarat by Q4 2026.
