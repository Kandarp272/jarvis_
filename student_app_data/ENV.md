# 🔐 Shikshak Sahayak — Student App (छात्र सहायक)
## Environment Configuration & Secrets (`ENV.md`)

This document defines all environment variables, public client tokens, backend secrets, and local development configurations required to build and deploy the **Shikshak Sahayak Student App**.

---

## 1. Environment Variable Catalog

### 1.1 Mobile Client Public Variables (`.env.local` / `.env.production`)
Variables prefixed with `EXPO_PUBLIC_` are bundled into the client application binary by Expo Metro bundler. **Never put private master keys or service role secrets here.**

| Variable Name | Required | Default / Example | Purpose |
|---|---|---|---|
| `EXPO_PUBLIC_APP_ENV` | Yes | `development` / `production` | Active runtime environment. |
| `EXPO_PUBLIC_SUPABASE_URL` | Yes | `https://xyzproject.supabase.co` | Supabase Cloud API URL. |
| `EXPO_PUBLIC_SUPABASE_ANON_KEY` | Yes | `eyJhbGciOi...` | Supabase Public Anonymous API Key (guarded by RLS). |
| `EXPO_PUBLIC_API_BASE_URL` | Yes | `https://api.shikshak-sahayak.in/v1` | Production API gateway endpoint. |
| `EXPO_PUBLIC_SMARTBOARD_LAN_PORT` | No | `8000` | Local port of `dashboard/server.py` on the classroom smartboard node. |
| `EXPO_PUBLIC_ENABLE_LAN_DISCOVERY`| No | `true` | Enables automatic local school Wi-Fi detection of the smartboard node. |
| `EXPO_PUBLIC_DEFAULT_LANGUAGE` | No | `en` | Default UI language fallback (`en`, `hi`, `gu`). |

---

### 1.2 Backend Serverless Secrets (Supabase Edge Vault & Railway)
These secrets reside exclusively inside encrypted cloud serverless environments and never reach student mobile devices.

| Variable Name | Required | Purpose |
|---|---|---|
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | Master administrative key for bypassing RLS in serverless edge functions. |
| `GEMINI_API_KEY` | Yes | Google Gemini API key used by the multi-model ladder (`core/gemini.py`). |
| `OPENROUTER_API_KEY` | Optional | Fallback API key used when the Gemini free tier hits quota limits. |
| `SMARTBOARD_NODE_HMAC_SECRET` | Yes | Shared HMAC secret used to verify that lecture audio uploads originate from genuine classroom machines running `Mark-LV-main`. |
| `NOTIFICATION_FCM_SERVER_KEY` | Optional | Firebase Cloud Messaging key for sending homework and attendance alerts. |

---

## 2. Environment Templates

### 2.1 Mobile Client Template (`.env.example`)
Create a file named `.env.local` in `student_app_data/` and copy the following contents:

```ini
# Shikshak Sahayak Student App - Local Environment Configuration
EXPO_PUBLIC_APP_ENV=development

# Supabase Cloud Project Credentials
EXPO_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
EXPO_PUBLIC_SUPABASE_ANON_KEY=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...

# Backend API Gateway
EXPO_PUBLIC_API_BASE_URL=http://localhost:3000/api/v1

# Smartboard Edge Node Direct Sync (Mark-LV-main running on LAN)
EXPO_PUBLIC_SMARTBOARD_LAN_PORT=8000
EXPO_PUBLIC_ENABLE_LAN_DISCOVERY=true

# Language & Region
EXPO_PUBLIC_DEFAULT_LANGUAGE=hi
```

---

### 2.2 Supabase Edge Functions Secret Setup
To configure backend secrets using the Supabase CLI:

```bash
# Set Gemini ladder key
supabase secrets set GEMINI_API_KEY="AIzaSy..."

# Set OpenRouter fallback key
supabase secrets set OPENROUTER_API_KEY="sk-or-v1-..."

# Set Smartboard edge authentication token
supabase secrets set SMARTBOARD_NODE_HMAC_SECRET="shikshak_secret_salt_2026_alpha"
```

---

## 3. Security & Key Rotation Policies

1. **Zero Client Biometrics:** Under no circumstances should facial recognition models, API keys, or raw student embeddings be referenced in client environment variables.
2. **Key Rotation:** `GEMINI_API_KEY` and `OPENROUTER_API_KEY` are rotated automatically on the 1st of every calendar month.
3. **Repository Cleanliness:** `.env.local`, `.env.staging`, and `.env.production` are strictly tracked in `.gitignore` to prevent credential leakage.
