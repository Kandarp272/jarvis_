# 📜 Shikshak Sahayak — Student App (छात्र सहायक)
## Changelog & Release History (`CHANGELOG.md`)

All notable changes to the **Shikshak Sahayak Student App** specification and codebase are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [0.1.0-spec] — 2026-10-06

### Added
- **Initial Engineering Specification Suite:**
  - Created [`PRD.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/PRD.md): Product Requirements Document covering user personas, problem statements, functional requirements (FR-1 to FR-8), and non-functional targets.
  - Created [`AGENTS.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/AGENTS.md): Full AI multi-agent architecture defining Guru AI, Lecture Distiller, Adaptive Quiz Agent, and the Gemini multi-model fallback ladder.
  - Created [`README.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/README.md): Repository overview, ecosystem integration map, and developer quickstart guide.
  - Created [`ARCHITECTURE.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/ARCHITECTURE.md): System architecture diagrams, triple-network topology (Cloud, LAN Mesh, Offline), sequence diagrams, and DPDP Act 2023 privacy boundaries.
  - Created [`TECH_STACK.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/TECH_STACK.md): Tech stack specification detailing React Native, Expo SDK 51+, TypeScript, NativeWind, WatermelonDB, and Supabase.
  - Created [`DATABASE.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/DATABASE.md): PostgreSQL 15 DDL schemas, Row Level Security (RLS) policies, and client-side WatermelonDB offline schema.
  - Created [`API.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/API.md): Complete REST endpoint documentation, SSE streaming specifications, and Supabase Realtime channels.
  - Created [`UI.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/UI.md): UI layout specifications, wireframe ASCII art, screen flows, and offline interaction states.
  - Created [`DESIGN_SYSTEM.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/DESIGN_SYSTEM.md): Visual design tokens, color palette (`#F9F6F0`, `#4A6741`, `#E27D60`), typography hierarchy, and Tailwind configuration.
  - Created [`ENV.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/ENV.md): Environment variable catalog and secret rotation policies.
  - Created [`TODO.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/TODO.md): Phased sprint checklist from Alpha through Beta to v1.0 launch.
  - Created [`CHANGELOG.md`](file:///c:/Users/project/Desktop/Mark-LV-main/student_app_data/CHANGELOG.md): Initial version tracking.

---

## [Roadmap Milestones]

### [0.2.0-beta] — Scheduled Q3 2026
- Mobile prototype compiled for Android via EAS.
- Smartboard edge node local sync over school Wi-Fi (`dashboard/server.py` :8000).
- Live bilingual voice tutoring stream via Gemini 3.1 Flash Live WebSockets.
- Rollout to initial 10 pilot classrooms in Ahmedabad, Gujarat.

### [1.0.0] — Scheduled Q4 2026
- Production launch on Google Play Store.
- Support for full 50 pilot schools across Gujarat.
- Complete DPDP Act 2023 compliance audit certification.
- Live public pricing and commercial school onboarding.

### [1.1.0] — Scheduled 2027
- Multi-language expansion to Marathi, Tamil, and Telugu state boards.
- Offline peer-to-peer Wi-Fi Direct mesh sync between student devices.
