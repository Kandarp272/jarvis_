# 🎨 Shikshak Sahayak — Student App (छात्र सहायक)
## UI & User Experience Specification (`UI.md`)

This document specifies the navigation hierarchy, screen-by-screen layouts, visual interaction states, and accessibility guidelines for the **Shikshak Sahayak Student App**.

---

## 1. Information Architecture & Navigation

The app uses a 4-tab bottom navigation with contextual modal sheets:

```
[Main Application]
├── [Tab 1: आज (Today / Aaj Ka Abhyaas)]
│    ├── Daily Attendance Card (Hazri Status)
│    ├── Smartboard Timeline & Broadcasts
│    └── Quick Action Carousel
├── [Tab 2: रीवाइंड (Classroom Rewind)]
│    ├── Subject Filter Pills (Math, Science, Social, English)
│    ├── Lecture Audio Player (Bilingual Summaries)
│    └── Formula & Flashcard Decks
├── [Tab 3: गुरु AI (Guru Doubt Assistant)]
│    ├── Conversational Chat with Socratic Hints
│    ├── Photo Crop & Math Scanner
│    └── Live Voice Tutor Mic
├── [Tab 4: ज्ञान केंद्र (Practice & Homework)]
│    ├── Daily Adaptive Quizzes
│    ├── Homework Inbox ("Grihakarya")
│    └── Vidya Coins & Streak Leaderboard
└── [Modal / Settings Drawer]
     ├── Offline Download Vault
     ├── Language Switcher (EN / HI / GU / Hinglish)
     └── School Profile & Roll Number Info
```

---

## 2. Screen-by-Screen Layout Specifications

### 2.1 Screen 1: Today’s Classroom Dashboard (`/tabs/today`)

#### Visual Wireframe:
```
┌────────────────────────────────────────────────────────┐
│ 🧑 Aarav Patel (VII-B)         🔥 8 Days  🪙 240 Coins │
│ Shree Vidyanagar High School             [Language: HI]│
├────────────────────────────────────────────────────────┤
│ ┌────────────────────────────────────────────────────┐ │
│ │ 🟢 आज की उपस्थिति (Today's Hazri): उपस्थित (Present)│ │
│ │ Marked via Smartboard Scan at 09:12 AM             │ │
│ └────────────────────────────────────────────────────┘ │
│                                                        │
│ ⚡ त्वरित अभ्यास (Quick Actions)                        │
│ [ 🎙️ Ask Guru AI ]  [ 📖 Science Notes ]  [ 📝 Homework ]│
│                                                        │
│ 📚 आज के पाठ (Today's Smartboard Lectures)            │
│ ┌────────────────────────────────────────────────────┐ │
│ │ 🔬 Science • Period 2 • 35 min          [⬇ Download]│ │
│ │ Photosynthesis & Chlorophyll                       │ │
│ │ "पौधे सूर्य के प्रकाश से भोजन बनाते हैं..."         │ │
│ │ ▶ Listen (35m)   • 📖 Notes Ready   • ❓ 3 Questions │ │
│ └────────────────────────────────────────────────────┘ │
│ ┌────────────────────────────────────────────────────┐ │
│ │ 📐 Mathematics • Period 4 • 40 min      [⬇ Download]│ │
│ │ Linear Equations in One Variable                   │ │
│ └────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────┘
```

#### Key Micro-Interactions:
- **Attendance Ping:** If smartboard scanning is currently live in class, the card pulses with a gentle green breathing glow and displays: *"Hazri scanning in progress..."*.
- **One-Tap Download Pill:** Tapping `[⬇ Download]` caches the entire audio track and bilingual notes locally; the icon smoothly transitions to a green checkmark `[✓ Cached]`.

---

### 2.2 Screen 2: Classroom Rewind Player (`/lectures/[id]`)

- **Sticky Audio Header:**
  - Waveform visualizer synced with playback.
  - Controls: -10s rewind, Play/Pause, +10s forward, Speed toggle (`0.75x`, `1.0x`, `1.25x`, `1.5x`).
- **Segmented Content Switcher:**
  - **Tab A — Notes (नोट्स):**
    - Segment toggle: **English** / **हिंदी** / **ગુજરાતી**.
    - Rich typography with bulleted key concepts, bold definitions, and real-world examples.
  - **Tab B — Formulas (सूत्र):**
    - KaTeX rendered math and chemical equations with single-tap copy.
  - **Tab C — Flashcards (याद रखें):**
    - Swipeable flip cards for rapid vocabulary and definition recall.

---

### 2.3 Screen 3: "Guru AI" Doubt Solver (`/doubts`)

#### Visual Wireframe:
```
┌────────────────────────────────────────────────────────┐
│ ‹ Back       🤖 गुरु AI (Guru Tutor)        [Clear Chat]│
├────────────────────────────────────────────────────────┤
│                                                        │
│ [Student]:                                             │
│ 📷 [Photo: Quadratic Equation Exercise 4.2 Q3]         │
│ "Sir, how do I find the roots for this?"               │
│                                                        │
│ [Guru AI]:                                             │
│ "Good question, Aarav! Let's break it down together.   │
│ Here the equation is: $2x^2 - 5x + 3 = 0$.             │
│                                                        │
│ 💡 First Hint (पहला संकेत):                            │
│ We need two numbers whose product is $2 \times 3 = 6$  │
│ and whose sum is $-5$. Can you identify those numbers? │
│                                                        │
│ [🔘 Try Answering]   [🔊 Listen (Hindi)]  [Show Step 2] │
│                                                        │
├────────────────────────────────────────────────────────┤
│ [ 📷 Scan Book ]  [ Type your doubt here... ]   [ 🎙️ ] │
└────────────────────────────────────────────────────────┘
```

#### Multimodal Camera Crop Modal:
- Custom crop overlay allowing students to draw a bounding box around a single question on a crowded textbook page.
- "Enhance Contrast" button automatically converts dark or shadowed notebook photos into crisp, high-contrast monochrome images suitable for OCR.

---

### 2.4 Screen 4: Gyan Kendra (Practice, Quizzes & Homework) (`/practice`)

- **Homework Inbox ("Grihakarya"):**
  - Cards labeled with Due Dates (e.g., *"Due Tomorrow, 8:00 AM"*).
  - Status indicators: `Pending`, `Ready for AI Pre-check`, `Submitted`, `Graded (A+)`.
- **Micro-Quiz Engine:**
  - Clean, distraction-free cards with 4 large, easy-to-tap touch targets for options A, B, C, and D.
  - Immediate visual feedback: Green fill for correct, soft red for incorrect with an explanatory accordion.
  - End-of-Quiz Reward Screen: Confetti animation, +25 Vidya Coins banner, and streak increment.

---

### 2.5 Screen 5: Offline Download Vault (`/vault`)

- **Storage Meter:**
  - Visual circular gauge indicating internal phone storage used by cached lectures (e.g., *"85 MB used / 450 MB safe limit"*).
- **Auto-Cleanup Rules:**
  - Option to *"Keep only last 7 days of audio"* to prevent filling memory on budget 16GB/32GB devices.
  - Text notes, formulas, and flashcards are kept permanently (<50KB each).

---

## 3. Empty States & Offline Experience

1. **No Internet Banner:**
   - Instead of blocking errors, a warm banner appears: *"Offline Mode Active — Notes and downloaded lectures are fully accessible."*
2. **Zero Lectures Empty State:**
   - Friendly graphic of a smiling school smartboard with text: *"No lectures uploaded for today yet. Your teacher's notes will appear here right after class!"*
3. **Low-Bandwidth Fallback:**
   - If internet speed drops below 50 Kbps, the app automatically disables high-res image previews and streams lower-bitrate audio (16 kbps Opus).
