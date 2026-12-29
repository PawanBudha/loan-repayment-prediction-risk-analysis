"""
ML Service — Read-only loader for the saved Tuned XGBoost pipeline & metadata.
Preserves exact 16 input features, order, preprocessing, and 0.6 decision threshold.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
ARTIFACTS_DIR = PROJECT_ROOT / "models_xgb_final"
PIPELINE_PATH = ARTIFACTS_DIR / "final_xgb_pipeline.joblib"
METADATA_PATH = ARTIFACTS_DIR / "feature_metadata.json"
EVAL_SUMMARY_PATH = ARTIFACTS_DIR / "model_evaluation_summary.json"

# Exact dataset-verified numerical bounds (from loan_default_npr.csv)
NUMERICAL_RULES: dict[str, dict[str, Any]] = {
    "Age": {
        "label": "Age",
        "type": "int",
        "min": 18,
        "max": 69,
        "step": 1,
        "placeholder": "e.g. 38",
        "hint": "Range: 18 – 69 years",
    },
    "Income": {
        "label": "Income",
        "type": "int",
        "min": 15000,
        "max": 149999,
        "step": 1,
        "placeholder": "e.g. 82000",
        "hint": "Range: 15,000 – 149,999 (currency undocumented)",
    },
    "LoanAmount": {
        "label": "Loan Amount",
        "type": "float",
        "min": 737500.0,
        "max": 36874852.5,
        "step": 0.5,
        "placeholder": "e.g. 18800000",
        "hint": "Range: 737,500 – 36,874,852.5 (currency undocumented)",
    },
    "CreditScore": {
        "label": "Credit Score",
        "type": "int",
        "min": 300,
        "max": 849,
        "step": 1,
        "placeholder": "e.g. 620",
        "hint": "Range: 300 – 849",
    },
    "MonthsEmployed": {
        "label": "Months Employed",
        "type": "int",
        "min": 0,
        "max": 119,
        "step": 1,
        "placeholder": "e.g. 60",
        "hint": "Range: 0 – 119 months",
    },
    "NumCreditLines": {
        "label": "Number of Credit Lines",
        "type": "int",
        "min": 1,
        "max": 4,
        "step": 1,
        "placeholder": "e.g. 2",
        "hint": "Range: 1 – 4 active lines",
    },
    "InterestRate": {
        "label": "Interest Rate (%)",
        "type": "float",
        "min": 2.0,
        "max": 25.0,
        "step": 0.01,
        "placeholder": "e.g. 13.5",
        "hint": "Range: 2.0 – 25.0%",
    },
    "LoanTerm": {
        "label": "Loan Term (Months)",
        "type": "int",
        "min": 12,
        "max": 60,
        "allowed_values": [12, 24, 36, 48, 60],
        "step": 12,
        "placeholder": "Select loan term",
        "hint": "Valid terms: 12, 24, 36, 48, 60 months",
    },
    "DTIRatio": {
        "label": "Debt-to-Income (DTI) Ratio",
        "type": "float",
        "min": 0.1,
        "max": 0.9,
        "step": 0.01,
        "placeholder": "e.g. 0.45",
        "hint": "Range: 0.10 – 0.90",
    },
}

RISK_CATEGORIES_ORDER = ["Lower Risk", "Moderate Risk", "Elevated Risk", "High Risk"]


class LoanModelService:
    """Wrapper that loads the saved XGBoost pipeline once at startup for reuse."""

    def __init__(self) -> None:
        if not METADATA_PATH.is_file() or not PIPELINE_PATH.is_file():
            raise FileNotFoundError("Required model artifacts missing in models_xgb_final/.")

        self.metadata: dict[str, Any] = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
        self.eval_summary: dict[str, Any] = (
            json.loads(EVAL_SUMMARY_PATH.read_text(encoding="utf-8"))
            if EVAL_SUMMARY_PATH.is_file()
            else {}
        )
        self.pipeline: Any = joblib.load(PIPELINE_PATH)
        self.raw_features: list[str] = list(self.metadata["raw_input_features"])
        self.numerical_features: list[str] = list(self.metadata["numerical_features"])
        self.categorical_features: list[str] = list(self.metadata["categorical_features"])
        self.categorical_values: dict[str, list[str]] = {
            k: list(v) for k, v in self.metadata["categorical_unique_values"].items()
        }
        self.threshold: float = float(self.metadata.get("selected_threshold", 0.6))
        self.model_name: str = str(self.metadata.get("selected_model_name", "Tuned XGBoost"))
        logger.info("Loaded trained XGBoost pipeline and metadata successfully.")

    @property
    def metrics_view(self) -> dict[str, Any]:
        fm = self.eval_summary.get("final_metrics", {})
        return {
            "model_name": self.model_name,
            "threshold": self.threshold,
            "feature_count": len(self.raw_features),
            "train_size": self.eval_summary.get("train_size", 178742),
            "test_size": self.eval_summary.get("test_size", 76605),
            "test_default_rate": self.eval_summary.get("test_default_rate", 0.116128),
            "accuracy": fm.get("Accuracy"),
            "precision": fm.get("Precision"),
            "recall": fm.get("Recall"),
            "f1_score": fm.get("F1-Score"),
            "roc_auc": fm.get("ROC-AUC"),
            "pr_auc": fm.get("PR-AUC"),
            "specificity": fm.get("Specificity"),
            "fpr": fm.get("False Positive Rate"),
            "fnr": fm.get("False Negative Rate"),
            "confusion_matrix": self.eval_summary.get("confusion_matrix", {}),
            "model_comparison": self.eval_summary.get("model_comparison", []),
            "hyperparameters": self.metadata.get("best_hyperparameters", {}),
            "scale_pos_weight": self.metadata.get("scale_pos_weight"),
        }

    def validate_and_parse(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """Validate and parse all 16 input fields strictly on the server side."""
        errors: dict[str, str] = {}
        cleaned: dict[str, Any] = {}

        if not isinstance(payload, dict):
            return None, {"_form": "Invalid request format. Please submit valid form values."}

        for feature in self.numerical_features:
            rule = NUMERICAL_RULES[feature]
            raw_val = payload.get(feature)

            if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
                errors[feature] = f"{rule['label']} is required."
                continue

            if isinstance(raw_val, bool):
                errors[feature] = f"{rule['label']} must be a valid number."
                continue

            try:
                num_val = float(raw_val)
            except (ValueError, TypeError):
                errors[feature] = f"{rule['label']} must be a valid number."
                continue

            if not math.isfinite(num_val):
                errors[feature] = f"{rule['label']} must be a finite number."
                continue

            if rule["type"] == "int":
                if not num_val.is_integer():
                    errors[feature] = f"{rule['label']} must be a whole number."
                    continue
                parsed_val: int | float = int(num_val)
            else:
                parsed_val = float(num_val)

            if "allowed_values" in rule and parsed_val not in rule["allowed_values"]:
                allowed_str = ", ".join(str(v) for v in rule["allowed_values"])
                errors[feature] = f"{rule['label']} must be one of: {allowed_str}."
                continue

            if parsed_val < rule["min"] or parsed_val > rule["max"]:
                errors[feature] = (
                    f"{rule['label']} must be between {rule['min']:g} and {rule['max']:g}."
                )
                continue

            cleaned[feature] = parsed_val

        for feature in self.categorical_features:
            raw_val = payload.get(feature)
            allowed = self.categorical_values[feature]

            if raw_val is None or not isinstance(raw_val, str) or raw_val.strip() == "":
                errors[feature] = f"Please select a valid value for {feature}."
                continue

            val = raw_val.strip()
            if val not in allowed:
                errors[feature] = f"Invalid option selected for {feature}."
                continue

            cleaned[feature] = val

        if errors:
            return None, errors
        return cleaned, {}

    def classify_risk(self, score: float) -> dict[str, str]:
        """Return risk category, tone, summary, and guidance based on score and threshold (0.60)."""
        if score < 0.40:
            return {
                "level": "Lower Risk",
                "tone": "low",
                "summary": (
                    "This borrower profile scored well below the 60% decision threshold "
                    "and is classified as 'No Default' by the model."
                ),
                "guidance": "Proceed with standard document verification and normal underwriting review.",
            }
        if score < self.threshold:
            return {
                "level": "Moderate Risk",
                "tone": "moderate",
                "summary": (
                    "This score is below the 60% threshold ('No Default'), "
                    "but close enough to warrant careful review as a borderline case."
                ),
                "guidance": "Review income stability, existing debt obligations, and repayment capacity carefully before deciding.",
            }
        if score < 0.75:
            return {
                "level": "Elevated Risk",
                "tone": "elevated",
                "summary": (
                    "This score exceeds the 60% decision threshold and is flagged as 'Default' risk. "
                    "On the test set, scores in this range also include false positives."
                ),
                "guidance": "Perform additional manual review, collateral or co-signer assessment, and financial verification.",
            }
        return {
            "level": "High Risk",
            "tone": "high",
            "summary": (
                "This profile scored above 75% and exceeded the 60% threshold, "
                "indicating a strong default risk signal from the model."
            ),
            "guidance": "Thorough human underwriting review is required; do not rely on this output as an automated decision.",
        }

    def predict(self, cleaned_input: dict[str, Any]) -> dict[str, Any]:
        """Build an exact-order DataFrame and predict using the saved pipeline."""
        input_df = pd.DataFrame(
            [[cleaned_input[col] for col in self.raw_features]],
            columns=self.raw_features,
        )
        score = float(self.pipeline.predict_proba(input_df)[0, 1])
        predicted_class = 1 if score >= self.threshold else 0
        predicted_label = "Default" if predicted_class == 1 else "No Default"
        risk_info = self.classify_risk(score)

        return {
            "class_value": predicted_class,
            "label": predicted_label,
            "score": round(score, 6),
            "score_percent": round(score * 100, 2),
            "threshold": self.threshold,
            "threshold_percent": round(self.threshold * 100, 1),
            "risk": risk_info,
        }
