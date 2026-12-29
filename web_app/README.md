# Loan Risk Studio — Admin Management System

Multi-page Flask Admin Management System with authentication, role-based access control, permanent SQLite prediction history, Light/Dark Navy Blue, Cool Off-White & Soft Blue UI, interactive analytics, and predictions powered by the saved Tuned XGBoost pipeline (`../models_xgb_final/final_xgb_pipeline.joblib`, threshold `0.60`, 16 input features).

## Environment Configuration
Copy `.env.example` to `.env` (already generated locally in `web_app/.env` and excluded via `.gitignore`) and configure:
- `SECRET_KEY`
- `MAIN_ADMIN_KEY`
- `PASSWORD_RESET_SECRET`
- `SESSION_COOKIE_SECURE` (`0` for local HTTP, `1` for HTTPS production)
- `SESSION_LIFETIME_MINUTES` (`60`)

## Run Locally
```powershell
cd web_app
python app.py
```
Open `http://127.0.0.1:5000` in your browser.
