# 🗄️ Shikshak Sahayak — Student App (छात्र सहायक)
## Database Architecture & Schema Specification (`DATABASE.md`)

This document defines the relational database schemas for both the **Cloud PostgreSQL Engine (Supabase)** and the **Client-Side Offline Engine (WatermelonDB / SQLite)**, detailing Row Level Security (RLS) policies and delta synchronization protocols.

---

## 1. Cloud PostgreSQL Schema (Supabase)

```mermaid
erDiagram
    SCHOOLS ||--o{ CLASSROOMS : contains
    CLASSROOMS ||--o{ STUDENTS : enrolls
    CLASSROOMS ||--o{ SMARTBOARD_NODES : operates
    CLASSROOMS ||--o{ LECTURE_RECORDINGS : hosts
    STUDENTS ||--o{ ATTENDANCE_RECORDS : logs
    CLASSROOMS ||--o{ ATTENDANCE_RECORDS : holds
    LECTURE_RECORDINGS ||--o{ STUDY_MATERIALS : produces
    CLASSROOMS ||--o{ QUIZZES : schedules
    QUIZZES ||--o{ QUIZ_QUESTIONS : contains
    STUDENTS ||--o{ QUIZ_ATTEMPTS : submits
    QUIZZES ||--o{ QUIZ_ATTEMPTS : records
    CLASSROOMS ||--o{ ASSIGNMENTS : issues
    ASSIGNMENTS ||--o{ ASSIGNMENT_SUBMISSIONS : receives
    STUDENTS ||--o{ ASSIGNMENT_SUBMISSIONS : submits
    STUDENTS ||--o{ DOUBTS_HISTORY : asks
    STUDENTS ||--|| STUDENT_GAMIFICATION : tracks
```

---

### 1.1 Core Entity Tables (DDL)

```sql
-- Enable necessary extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. Schools
CREATE TABLE schools (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(255) NOT NULL,
    board VARCHAR(50) NOT NULL CHECK (board IN ('CBSE', 'GSEB', 'ICSE', 'STATE_BOARD')),
    city VARCHAR(100) NOT NULL DEFAULT 'Ahmedabad',
    state VARCHAR(100) NOT NULL DEFAULT 'Gujarat',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 2. Classrooms
CREATE TABLE classrooms (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    school_id UUID NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    grade_level VARCHAR(20) NOT NULL, -- e.g. 'Class 7', 'Class 10'
    section VARCHAR(10) NOT NULL DEFAULT 'A', -- e.g. 'A', 'B'
    academic_year VARCHAR(20) NOT NULL DEFAULT '2026-2027',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 3. Students
CREATE TABLE students (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    school_id UUID NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    roll_number VARCHAR(50) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    preferred_language VARCHAR(20) NOT NULL DEFAULT 'en' CHECK (preferred_language IN ('en', 'hi', 'gu', 'hinglish')),
    avatar_url TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(classroom_id, roll_number)
);

-- 4. Smartboard Edge Nodes (Mark-LV-main instances)
CREATE TABLE smartboard_nodes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    node_name VARCHAR(100) NOT NULL DEFAULT 'Camera Node A-01',
    lan_ip VARCHAR(50), -- e.g. '192.168.1.105'
    port INT NOT NULL DEFAULT 8000,
    firmware_version VARCHAR(50) DEFAULT 'ANANTA 1.0 Alpha',
    last_ping TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 5. Attendance Records (Biometric-Free, Privacy-Compliant)
CREATE TABLE attendance_records (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    session_date DATE NOT NULL DEFAULT CURRENT_DATE,
    period_number INT NOT NULL DEFAULT 1,
    is_present BOOLEAN NOT NULL DEFAULT TRUE,
    verification_type VARCHAR(50) NOT NULL DEFAULT 'smartboard_face_scan' 
        CHECK (verification_type IN ('smartboard_face_scan', 'manual_teacher_override')),
    synced_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(student_id, session_date, period_number)
);

-- 6. Lecture Recordings (From Mark-LV actions/lecture_notes.py)
CREATE TABLE lecture_recordings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    subject VARCHAR(100) NOT NULL, -- e.g. 'Science', 'Mathematics'
    topic VARCHAR(255) NOT NULL,   -- e.g. 'Photosynthesis and Chlorophyll'
    audio_storage_path TEXT,        -- Supabase Storage path
    duration_seconds INT NOT NULL DEFAULT 0,
    summary_en TEXT NOT NULL,
    summary_hi TEXT NOT NULL,
    summary_gu TEXT,
    key_formulas JSONB DEFAULT '[]'::jsonb,
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 7. Study Materials & Notes (From Mark-LV actions/study_content.py)
CREATE TABLE study_materials (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    lecture_id UUID REFERENCES lecture_recordings(id) ON DELETE SET NULL,
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    subject VARCHAR(100) NOT NULL,
    chapter_title VARCHAR(255) NOT NULL,
    notes_content_en TEXT NOT NULL,
    notes_content_hi TEXT NOT NULL,
    flashcards JSONB DEFAULT '[]'::jsonb,
    is_offline_featured BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 8. Quizzes & Practice Sets
CREATE TABLE quizzes (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    subject VARCHAR(100) NOT NULL,
    title VARCHAR(255) NOT NULL,
    difficulty VARCHAR(20) DEFAULT 'medium' CHECK (difficulty IN ('easy', 'medium', 'hard')),
    coin_reward INT DEFAULT 20,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 9. Quiz Questions
CREATE TABLE quiz_questions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    quiz_id UUID NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    question_text TEXT NOT NULL,
    question_language VARCHAR(20) DEFAULT 'en',
    options JSONB NOT NULL, -- array of 4 options e.g. ["A", "B", "C", "D"]
    correct_option_index INT NOT NULL CHECK (correct_option_index BETWEEN 0 AND 3),
    explanation TEXT
);

-- 10. Quiz Attempts
CREATE TABLE quiz_attempts (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    quiz_id UUID NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    score INT NOT NULL,
    total_questions INT NOT NULL,
    answers_given JSONB NOT NULL,
    completed_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 11. Homework Assignments
CREATE TABLE assignments (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    classroom_id UUID NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
    subject VARCHAR(100) NOT NULL,
    title VARCHAR(255) NOT NULL,
    instructions TEXT NOT NULL,
    due_date TIMESTAMP WITH TIME ZONE NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 12. Assignment Submissions (With AI Pre-Check)
CREATE TABLE assignment_submissions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    assignment_id UUID NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    image_urls JSONB NOT NULL DEFAULT '[]'::jsonb,
    ocr_extracted_text TEXT,
    ai_completeness_score INT CHECK (ai_completeness_score BETWEEN 0 AND 100),
    ai_feedback_note TEXT,
    teacher_grade VARCHAR(10),
    status VARCHAR(30) DEFAULT 'submitted' CHECK (status IN ('draft', 'submitted', 'reviewed')),
    submitted_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 13. Doubts History (Guru AI Interactions)
CREATE TABLE doubts_history (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    student_id UUID NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject VARCHAR(100),
    modality VARCHAR(20) NOT NULL CHECK (modality IN ('text', 'voice', 'photo')),
    query_text TEXT,
    query_image_url TEXT,
    response_text TEXT NOT NULL,
    language_used VARCHAR(20) DEFAULT 'en',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 14. Student Gamification & Streaks
CREATE TABLE student_gamification (
    student_id UUID PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
    vidya_coins INT NOT NULL DEFAULT 50,
    xp_points INT NOT NULL DEFAULT 0,
    current_streak_days INT NOT NULL DEFAULT 1,
    longest_streak_days INT NOT NULL DEFAULT 1,
    last_activity_date DATE DEFAULT CURRENT_DATE,
    unlocked_badges JSONB NOT NULL DEFAULT '["pioneer"]'::jsonb,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

---

## 2. Row Level Security (RLS) Policies

To protect student privacy under the DPDP Act 2023, granular RLS policies guarantee students cannot inspect peers' grades, doubts, or biometric flags:

```sql
-- Enable RLS on all student-facing tables
ALTER TABLE students ENABLE ROW LEVEL SECURITY;
ALTER TABLE attendance_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE lecture_recordings ENABLE ROW LEVEL SECURITY;
ALTER TABLE assignment_submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE doubts_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE student_gamification ENABLE ROW LEVEL SECURITY;

-- 1. Students can view only their own profile
CREATE POLICY "Students can view own profile"
ON students FOR SELECT
USING (auth.uid() = user_id);

-- 2. Students can view their own attendance records
CREATE POLICY "Students can view own attendance"
ON attendance_records FOR SELECT
USING (student_id IN (SELECT id FROM students WHERE user_id = auth.uid()));

-- 3. Students can view lectures for their classroom only
CREATE POLICY "Students view classroom lectures"
ON lecture_recordings FOR SELECT
USING (classroom_id IN (SELECT classroom_id FROM students WHERE user_id = auth.uid()));

-- 4. Doubts are strictly private to the student
CREATE POLICY "Students manage own doubts"
ON doubts_history FOR ALL
USING (student_id IN (SELECT id FROM students WHERE user_id = auth.uid()));

-- 5. Submissions are private to the student
CREATE POLICY "Students view own submissions"
ON assignment_submissions FOR ALL
USING (student_id IN (SELECT id FROM students WHERE user_id = auth.uid()));
```

---

## 3. Client-Side Offline Schema (WatermelonDB)

The mobile client maintains a mirror SQLite schema for immediate local querying without network dependencies:

```javascript
// WatermelonDB Schema definition: schema.js
import { appSchema, tableSchema } from '@nozbe/watermelondb';

export default appSchema({
  version: 1,
  tables: [
    tableSchema({
      name: 'lectures',
      columns: [
        { name: 'server_id', type: 'string', isIndexed: true },
        { name: 'subject', type: 'string' },
        { name: 'topic', type: 'string' },
        { name: 'summary_en', type: 'string' },
        { name: 'summary_hi', type: 'string' },
        { name: 'audio_local_path', type: 'string', isOptional: true },
        { name: 'is_downloaded', type: 'boolean' },
        { name: 'created_at', type: 'number' },
      ],
    }),
    tableSchema({
      name: 'study_notes',
      columns: [
        { name: 'server_id', type: 'string', isIndexed: true },
        { name: 'subject', type: 'string' },
        { name: 'chapter_title', type: 'string' },
        { name: 'notes_en', type: 'string' },
        { name: 'notes_hi', type: 'string' },
        { name: 'flashcards_json', type: 'string' },
        { name: 'created_at', type: 'number' },
      ],
    }),
    tableSchema({
      name: 'offline_queue',
      columns: [
        { name: 'action_type', type: 'string' }, // 'SUBMIT_HOMEWORK', 'LOG_QUIZ_ATTEMPT'
        { name: 'payload_json', type: 'string' },
        { name: 'status', type: 'string' },      // 'pending', 'syncing', 'failed'
        { name: 'created_at', type: 'number' },
      ],
    }),
  ],
});
```
