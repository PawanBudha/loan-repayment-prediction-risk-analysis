# Loan Risk Studio — Flask Web Application

Multi-page Flask web application with **Local Demo Mode** (no login required, ideal for sharing locally) and **Production Mode** (full authentication, role-based access control, and CSRF protection). Powered by the saved Tuned XGBoost pipeline (`../models_xgb_final/final_xgb_pipeline.joblib`, threshold `0.60`, 16 input features).

## Running in Local Demo Mode (No `.env` Required)
Clone the repository and run directly:
```powershell
cd web_app
python app.py
```
Open `http://127.0.0.1:5000` in your browser.
- When `DEMO_MODE` is not set and production keys are absent, the app defaults to **Local Demo Mode**.
- Home, Predict Loan Risk, Prediction History (including individual delete and Clear All History), and Analytics Dashboard open directly without a login page.
- A fresh local `demo_loan_predictions.db` SQLite database is created automatically and excluded via `.gitignore`.
- A secure random `SECRET_KEY` is generated automatically in memory on startup.
- Admin management and account/password routes are safely disabled (`403`).

## Running in Production Mode (Authentication & RBAC Enabled)
Copy `.env.example` to `.env` (excluded via `.gitignore`) and configure:
- `DEMO_MODE=0`
- `SECRET_KEY`
- `MAIN_ADMIN_KEY`
- `PASSWORD_RESET_SECRET`
- `SESSION_COOKIE_SECURE` (`0` for local HTTP, `1` for HTTPS production)
- `SESSION_LIFETIME_MINUTES` (`60`)

Then run:
```powershell
cd web_app
python app.py
```
