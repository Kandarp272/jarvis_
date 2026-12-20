# 🔌 Shikshak Sahayak — Student App (छात्र सहायक)
## API & Realtime Communication Specifications (`API.md`)

This document defines the RESTful endpoints, Server-Sent Events (SSE) streaming protocols, and Supabase Realtime WebSocket channels powering the **Shikshak Sahayak Student App**.

---

## 1. Protocol Architecture & Base URLs

- **Cloud API Gateway (Primary):** `https://api.shikshak-sahayak.in/v1` or `https://<supabase-ref>.functions.supabase.co/v1`
- **Classroom Edge Direct (Local School LAN):** `http://<smartboard-lan-ip>:8000` (Connecting directly to `dashboard/server.py` on the classroom machine)
- **Authentication:** Standard `Authorization: Bearer <JWT_ACCESS_TOKEN>`

---

## 2. Authentication & Onboarding Endpoints

### 2.1 Student Login via School Code + Roll Number
`POST /api/v1/auth/login-roll`

Enables easy student login without requiring an email address or mobile SIM on budget shared devices.

**Request Body:**
```json
{
  "school_code": "GUJ-AHM-042",
  "roll_number": "14",
  "dob_or_pin": "2012-05-18"
}
```

**Response (200 OK):**
```json
{
  "access_token": "eyJhbGciOi...",
  "refresh_token": "def502...",
  "student": {
    "id": "std_uuid_89412",
    "name": "Aarav Patel",
    "school_name": "Shree Vidyanagar High School",
    "grade": "Class 7",
    "section": "B",
    "preferred_language": "gu"
  }
}
```

---

## 3. Classroom Feed & Attendance Endpoints

### 3.1 Today’s Classroom Dashboard ("Aaj Ka Abhyaas")
`GET /api/v1/feed/today`

Fetches daily attendance status, schedule, and recent smartboard uploads in a single round-trip.

**Response (200 OK):**
```json
{
  "date": "2026-10-06",
  "attendance": {
    "status": "present",
    "verification": "smartboard_face_scan",
    "recorded_at": "2026-10-06T09:12:00+05:30",
    "streak_days": 8
  },
  "today_lectures": [
    {
      "id": "lec_uuid_101",
      "subject": "Science",
      "topic": "Photosynthesis and Plant Nutrition",
      "duration_minutes": 35,
      "audio_available": true,
      "notes_ready": true
    }
  ],
  "pending_assignments": 1,
  "daily_coin_bonus_claimed": false
}
```

---

## 4. Classroom Rewind (Lecture Sync Endpoints)

### 4.1 Fetch Classroom Lecture Details
`GET /api/v1/lectures/:id`

**Response (200 OK):**
```json
{
  "id": "lec_uuid_101",
  "subject": "Science",
  "topic": "Photosynthesis and Plant Nutrition",
  "duration_seconds": 2100,
  "audio_stream_url": "https://storage.shikshak-sahayak.in/lectures/VII-B_sci_20261006.opus",
  "summary_en": "Photosynthesis is the process by which green plants make carbohydrates using sunlight, CO2, and water. Chlorophyll in leaves acts as the solar collector.",
  "summary_hi": "प्रकाश संश्लेषण (Photosynthesis) वह प्रक्रिया है जिससे हरे पौधे धूप, पानी और कार्बन डाइऑक्साइड से अपना भोजन बनाते हैं।",
  "key_formulas": [
    "6CO₂ + 6H₂O + Sunlight → C₆H₁₂O₆ + 6O₂"
  ],
  "flashcards": [
    {
      "term": "Chlorophyll",
      "definition_en": "Green pigment responsible for light absorption",
      "definition_hi": "पत्तियों में मौजूद हरा वर्णक जो प्रकाश सोखता है"
    }
  ]
}
```

---

## 5. "Guru AI" Doubt Resolution (SSE Streaming)

### 5.1 Ask a Doubt (Text, Voice Audio, or Photo)
`POST /api/v1/doubts/ask`

Supports Server-Sent Events (SSE) for low-latency streaming of Socratic guidance.

**Headers:**
- `Content-Type: multipart/form-data` or `application/json`
- `Accept: text/event-stream`

**Form Parameters:**
- `modality`: `"text"` | `"voice"` | `"photo"`
- `query_text`: `"Explain how stomata open and close"` (optional if photo/voice provided)
- `photo_file`: `[binary image data]` (optional)
- `audio_file`: `[binary audio data]` (optional)
- `language`: `"hi"` | `"gu"` | `"en"` | `"hinglish"`

**SSE Stream Response Chunks:**
```
data: {"type": "ack", "message": "Dekh raha hoon, ek second..."}

data: {"type": "concept", "concept_name": "Stomatal Transpiration", "subject": "Biology"}

data: {"type": "chunk", "delta": "रंध्र (Stomata) पत्तियों की सतह पर मौजूद छोटे छिद्र होते हैं। "}

data: {"type": "chunk", "delta": "इनके खुलने और बंद होने का नियंत्रण 'Guard Cells' (द्वार कोशिकाएं) करती हैं..."}

data: {"type": "done", "doubt_id": "dbt_uuid_441"}
```

---

## 6. Gyan Kendra (Quizzes & Assignments)

### 6.1 Submit Quiz Answers
`POST /api/v1/quizzes/:id/submit`

**Request Body:**
```json
{
  "answers": [
    { "question_id": "q_1", "selected_option": 2 },
    { "question_id": "q_2", "selected_option": 0 }
  ],
  "time_taken_seconds": 95
}
```

**Response (200 OK):**
```json
{
  "score": 5,
  "total": 5,
  "is_perfect_score": true,
  "coins_earned": 25,
  "xp_earned": 100,
  "streak_updated": 9,
  "explanations": [
    { "question_id": "q_1", "correct": true, "note": "Exact CBSE standard definition." }
  ]
}
```

### 6.2 Pre-Check Handwritten Homework (AI Formative Feedback)
`POST /api/v1/assignments/:id/pre-check`

**Request:** `multipart/form-data` with images `page_1.jpg`, `page_2.jpg`.

**Response (200 OK):**
```json
{
  "completeness_percentage": 90,
  "all_questions_attempted": true,
  "legibility_status": "clear",
  "ai_encouragement": "Great work! All 4 questions are clearly written. You can safely submit this to your teacher.",
  "precheck_passed": true
}
```

---

## 7. Realtime Channels (Supabase WebSocket)

The Student App listens on a classroom-scoped channel:
`supabase.channel('classroom:class_vii_b')`

### Event Payloads:
1. **`smartboard:hazri_started`**
   ```json
   { "event": "attendance_scanning", "message": "Face scan active in classroom" }
   ```
2. **`smartboard:lecture_uploaded`**
   ```json
   { "event": "new_lecture", "topic": "Photosynthesis", "subject": "Science" }
   ```
3. **`smartboard:live_quiz_launched`**
   ```json
   { "event": "quiz_started", "quiz_id": "qz_882", "title": "5-Min Friction Pop Quiz" }
   ```
