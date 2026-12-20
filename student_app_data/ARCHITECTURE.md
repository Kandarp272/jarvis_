# 🏛️ Shikshak Sahayak — Student App (छात्र सहायक)
## System Architecture & Data Flow (`ARCHITECTURE.md`)

This document outlines the end-to-end architecture of the **Shikshak Sahayak Student App**, including its integration with the **Classroom Smartboard Node (`Mark-LV-main` / ANANTA 1.0)**, the Supabase cloud backend, and the offline-first edge storage.

---

## 1. High-Level System Architecture

The architecture consists of three interconnected tiers:
1. **Classroom Edge Tier (Smartboard Node):** Runs on the classroom PC/Interactive Flat Panel running `Mark-LV-main`. Houses the local camera, microphone, OpenCV Haar cascade face tracker, and local storage.
2. **Cloud Orchestration Tier:** Hosted across **Supabase (PostgreSQL 15, Auth, Storage, Realtime)** and **Railway/Vercel (Edge Functions)**. Handles cross-device synchronization, push notifications, and global LLM orchestration.
3. **Student Client Tier (Mobile App):** Cross-platform mobile app built on **React Native / Expo** with an offline-first **WatermelonDB / SQLite** database engine.

```mermaid
flowchart TB
    subgraph ClassroomEdge["Classroom Edge (Smartboard Node - Mark-LV-main)"]
        Cam[Webcam / CCTV] --> Attendance[tejas_engine.py]
        Mic[Classroom Mic] --> LectureRec[lecture_notes.py]
        HUD[Interactive HUD & Quiz Panel]
        LocalStore[(Local Memory: faces/, lectures/, study_cache.json)]
        Attendance --> LocalStore
        LectureRec --> LocalStore
        LocalHttp[FastAPI Server :8000 / dashboard/server.py]
        LocalStore --> LocalHttp
    end

    subgraph CloudTier["Cloud Backend (Supabase + Railway + Vercel)"]
        Auth[Supabase Auth & RLS]
        Pg[(PostgreSQL Database)]
        StorageBucket[Supabase Storage: Audio & Scans]
        Realtime[Supabase Realtime / WebSockets]
        EdgeFuncs[Deno Edge Functions: Gemini Multi-Model Ladder]
    end

    subgraph StudentClient["Student Mobile App (React Native / Expo)"]
        UI[Student UI: Aaj Ka Abhyaas & Gyan Kendra]
        ClientDoubt[Guru AI Doubt Solver UI]
        ClientAudio[Classroom Rewind Player]
        ClientOffline[(Local SQLite / WatermelonDB)]
        SyncEngine[Offline Sync Engine]
    end

    %% Network Connections
    LocalHttp -.->|Direct LAN Sync (Zero Data)| SyncEngine
    LocalHttp -->|Classroom Session Upload| EdgeFuncs
    EdgeFuncs --> Pg
    EdgeFuncs --> StorageBucket
    EdgeFuncs --> Realtime

    SyncEngine <-->|REST & WebSocket| Realtime
    SyncEngine <--> Pg
    UI <--> ClientOffline
    ClientDoubt -->|Voice / Vision / Text| EdgeFuncs
    StorageBucket --> ClientAudio
```

---

## 2. Triple Network Topology Modes

To survive real-world Indian school connectivity challenges, the app dynamically switches between three operational topologies:

| Mode | Trigger Condition | Data Route | Capabilities |
|---|---|---|---|
| **Mode 1: Cloud Online** | Active cellular data (4G/5G) or home broadband | Mobile App ⟷ Cloud Supabase ⟷ Gemini API | Full interactive Guru AI doubts, live push alerts, full homework upload. |
| **Mode 2: School LAN Direct** | Phone connected to school Wi-Fi; detects Smartboard on LAN (`192.168.x.x:8000`) | Mobile App ⟷ Smartboard FastAPI (`dashboard/server.py`) | **Zero-data cellular usage.** Ultra-fast direct download of 16kHz lecture audio and notes directly from classroom machine. |
| **Mode 3: Pure Offline** | No cellular or Wi-Fi connectivity | Mobile App ⟷ Local SQLite / WatermelonDB | Read cached notes, review downloaded lecture transcripts, solve practice quizzes, draft homework photos. |

---

## 3. End-to-End Sequence Diagrams

### 3.1 Scenario A: Lecture Recording on Smartboard ➔ Sync to Student Feed

```mermaid
sequenceDiagram
    autonumber
    actor Teacher
    participant Board as Smartboard Node (Mark-LV)
    participant Cloud as Supabase & Storage
    actor Student
    participant App as Student App

    Teacher->>Board: "Record lecture on Photosynthesis"
    Board->>Board: lecture_notes.py records audio (16kHz WAV)
    Board->>Board: Gemini ladder transcribes & generates bilingual notes (EN+HI)
    Board->>Cloud: POST /api/v1/smartboard/lecture-sync (Audio snippet + Notes JSON)
    Cloud->>Cloud: Store audio in Storage bucket; insert into lecture_recordings table
    Cloud-->>App: Supabase Realtime broadcast (new_lecture_available)
    App->>App: SyncEngine fetches metadata & bilingual notes into local SQLite
    App-->>Student: Push Notification: "Today's Science lecture on Photosynthesis is ready!"
    Student->>App: Tap notification ➔ Instant offline-ready audio playback & flashcards
```

---

### 3.2 Scenario B: Student Asks Guru AI a Multimodal Doubt (Photo Query)

```mermaid
sequenceDiagram
    autonumber
    actor Student
    participant App as Student App
    participant Edge as Edge Function (Gemini Ladder)
    participant Gemini as Google Gemini 2.5 Flash

    Student->>App: Snaps photo of Class 9 Math question (Quadratic equation)
    App->>App: Local contrast boost & image crop (JPEG < 400KB)
    App->>App: Optimistic UI: Displays immediate acknowledgment ("Analyzing problem...")
    App->>Edge: POST /api/v1/doubts/resolve (Image base64 + Subject: Math + Grade: 9)
    Edge->>Gemini: Prompt with Socratic Guardrail + NCERT context
    Gemini-->>Edge: Returns conceptual breakdown + 1st hint + formula
    Edge-->>App: SSE Stream response chunks
    App->>App: Renders KaTeX math formula & bilingual explanation
    App->>App: Persists query and answer to local doubts_history table
```

---

### 3.3 Scenario C: Offline Homework Attempt ➔ Reconnection Sync

```mermaid
sequenceDiagram
    autonumber
    actor Student
    participant App as Student App
    participant Cloud as Supabase Cloud

    Note over Student,App: Home has NO internet connection
    Student->>App: Opens downloaded Assignment "Chapter 4 Science"
    Student->>App: Completes MCQ questions and snaps handwritten answer sheet
    App->>App: Stores answers and images in WatermelonDB offline queue (status: 'pending_sync')
    Note over Student,App: Next morning: Student enters school Wi-Fi
    App->>App: Network listener detects 'online' event
    App->>Cloud: POST /api/v1/sync/homework-batch (Queued submission records)
    Cloud->>Cloud: Verifies timestamp, stores submission, triggers AI handwriting check
    Cloud-->>App: HTTP 200 OK + Sync confirmation token
    App->>App: Updates local status to 'submitted_synced' + awards +50 Vidya Coins
```

---

## 4. Privacy & DPDP Act 2023 Compliance Architecture

India's **Digital Personal Data Protection (DPDP) Act 2023** mandates stringent protection for minors and biometric data. The Shikshak Sahayak ecosystem implements an architectural "Biometric Air-Gap":

1. **Air-Gapped Facial Embeddings:** The Smartboard node (`actions/tejas_engine.py`) processes faces purely on-device — InsightFace embeddings in local RAM and local disk (`memory/tejas_faces.json`). **No face images, video frames, or raw biometrics are ever uploaded to Supabase or transmitted to the Student App.**
2. **Anonymized Attendance Flags:** The only payload transmitted from the Smartboard to the student app is:
   ```json
   {
     "student_id": "std_uuid_89412",
     "date": "2026-10-06",
     "period": 1,
     "class_name": "VII-B",
     "status": "present",
     "timestamp": "2026-10-06T09:15:30Z"
   }
   ```
3. **Child Data Encryption:** All student-generated records (doubts, quiz logs, homework photos) are encrypted both in transit (TLS 1.3) and at rest (AES-256 via Supabase).
4. **Parental Consent & Erasure Rights:** Any parent or school administrator can request full deletion of student doubts and submission logs in one click via the Parent or Admin portal.
