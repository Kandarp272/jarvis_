# 📐 Shikshak Sahayak — Student App (छात्र सहायक)
## Design System & Brand Identity (`DESIGN_SYSTEM.md`)

This document defines the visual foundations, color palette, typography hierarchy, component tokens, and styling guidelines for the **Shikshak Sahayak Student App**. The design language is directly derived from the official web presence at [shikshak-website.vercel.app](https://shikshak-website.vercel.app) and optimized for low-cost Android displays.

---

## 1. Brand Philosophy: "Built for Bharat" 🇮🇳

1. **Warmth Over Cold Corporate EdTech:** Uses traditional earthy tones (warm chalkboard cream, terracotta earth, and deep forest green) rather than intimidating neon blues.
2. **High Sunlight Contrast:** High-contrast text `#2D2926` against `#F9F6F0` background ensures readability under direct Indian sunlight and on dim, inexpensive LCD screens.
3. **Organic, Soft Forms:** Generous border radii (`24px`, `32px`, `rounded-full`) create a welcoming, friendly, and non-stressful atmosphere for students.

---

## 2. Color Palette & Semantic Tokens

### 2.1 Core Palette

| Token Name | Hex Code | Tailwind Class | Semantic Usage |
|---|---|---|---|
| **Background Cream** | `#F9F6F0` | `bg-background` | Global app background, replaces stark #FFFFFF to reduce eye strain. |
| **Primary Forest Green** | `#4A6741` | `bg-primary`, `text-primary` | Main CTA buttons, active state tabs, presence indicators, brand mark. |
| **Secondary Terracotta** | `#E27D60` | `bg-secondary`, `text-secondary-accent` | Streaks, homework alerts, secondary badges, energetic accents. |
| **Student Accent Lavender** | `#F3F1FD` | `bg-student-surface` | Card background for student-specific features (Rewind & Guru AI). |
| **Student Accent Indigo** | `#6C5CE7` | `text-student-accent` | Guru AI badges, AI speech bubbles, interactive quiz accents. |
| **Charcoal Slate** | `#2D2926` | `text-text-primary` | Primary body text, headings, high-contrast labels. |
| **Warm Muted** | `#7A7265` | `text-text-secondary` | Timestamps, secondary subtitles, disabled icons, board tags. |
| **Glass Border** | `rgba(45, 41, 38, 0.08)` | `border-glass-border` | Subtle dividers and card borders that maintain clean visual structure. |
| **Success Emerald** | `#22C55E` | `text-success`, `bg-success` | Hazri present checkmark, 100% quiz score, correct answer fill. |
| **Warning Amber** | `#D97706` | `text-warning`, `bg-warning` | Due date approaching, slow sync alert. |
| **Error Coral** | `#EF4444` | `text-error`, `bg-error` | Absent status, incorrect answer state. |

---

## 3. Typography & Vernacular Script Hierarchy

The app pairs an elegant Indian Serif for titles with a clean, highly legible Sans-Serif for body copy and formulas:

| Style | Font Family | Size | Line Height | Usage |
|---|---|---|---|---|
| **Display Heading** | *Playfair Display* / *Noto Serif Devanagari* | 28px - 32px | 1.2 | Screen titles ("आज का अभ्यास", "कक्षा रीवाइंड") |
| **Section Heading** | *Playfair Display* / *Noto Serif Devanagari* | 20px - 22px | 1.3 | Card headers, subject titles, chapter names |
| **Subheading** | *Plus Jakarta Sans* / *Noto Sans Devanagari* | 16px - 18px | 1.4 | Bold subtitles, quiz questions |
| **Body Regular** | *Plus Jakarta Sans* / *Noto Sans Devanagari* | 14px - 15px | 1.5 | Bilingual study notes, AI responses, instructions |
| **Caption / Tag** | *Plus Jakarta Sans* / *Noto Sans Gujarati* | 11px - 12px | 1.4 | Class badge ("VII-B"), duration ("35 min"), streak counter |

---

## 4. Component Tokens (NativeWind / Tailwind)

### 4.1 Buttons
- **Primary Action Button (Pill):**
  ```html
  <button class="bg-[#4A6741] text-[#F9F6F0] px-7 py-3.5 rounded-full font-medium shadow-md active:scale-95 transition-all">
    Ask Guru AI
  </button>
  ```
- **Secondary Ghost Pill:**
  ```html
  <button class="bg-white/70 border border-[rgba(45,41,38,0.1)] text-[#2D2926] px-5 py-2.5 rounded-full font-medium active:scale-95">
    Download Notes
  </button>
  ```

### 4.2 Cards & Surfaces
- **Interactive Lecture Card:**
  ```html
  <div class="bg-white rounded-[28px] p-5 border border-[rgba(45,41,38,0.08)] shadow-sm hover:shadow-md transition-all">
    <!-- Header with subject tag and download icon -->
    <!-- Content preview with bilingual translation snippet -->
  </div>
  ```
- **Guru AI Speech Bubble:**
  ```html
  <div class="bg-[#F3F1FD] rounded-3xl rounded-tl-sm p-4 text-[#2D2926] border border-[#6C5CE7]/15">
    <!-- Socratic guidance and KaTeX math formulas -->
  </div>
  ```

### 4.3 Chips & Badges
- **Hazri Present Badge:**
  ```html
  <span class="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold bg-[#4A6741]/10 text-[#4A6741]">
    <span class="w-2 h-2 rounded-full bg-[#4A6741] animate-pulse"></span>
    उपस्थित (Present)
  </span>
  ```
- **Streak Fire Badge:**
  ```html
  <span class="inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-bold bg-[#E27D60]/10 text-[#E27D60]">
    🔥 8 Days Streak
  </span>
  ```

---

## 5. Tailwind Configuration Snippet (`tailwind.config.js`)

```javascript
module.exports = {
  content: ['./app/**/*.{js,jsx,ts,tsx}', './components/**/*.{js,jsx,ts,tsx}'],
  theme: {
    extend: {
      colors: {
        background: '#F9F6F0',
        primary: {
          DEFAULT: '#4A6741',
          light: '#E8F3E5',
        },
        secondary: {
          DEFAULT: '#E27D60',
          light: '#FDF2F0',
        },
        student: {
          surface: '#F3F1FD',
          accent: '#6C5CE7',
        },
        text: {
          primary: '#2D2926',
          secondary: '#7A7265',
          muted: '#9E9589',
        },
        'glass-border': 'rgba(45, 41, 38, 0.08)',
      },
      fontFamily: {
        serif: ['PlayfairDisplay-Bold', 'NotoSerifDevanagari-Bold'],
        sans: ['PlusJakartaSans-Regular', 'NotoSansDevanagari-Regular'],
      },
      borderRadius: {
        '2xl': '16px',
        '3xl': '24px',
        '4xl': '32px',
      },
    },
  },
};
```
