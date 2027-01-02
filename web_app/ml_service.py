"""
ML Service — Read-only loader for the saved Tuned XGBoost pipeline & metadata.
Uses the Nepal NPR-oriented rescaled LoanAmount scale (Original / 7.375:
NPR 100,000.00 – 4,999,980.00) and dynamic threshold loaded from metadata.

Note: Validation rules below enforce technical input integrity (finite numbers,
positive financial amounts, valid categories, and training-scale bounds). They
do NOT represent official Nepal Rastra Bank (NRB) or commercial bank lending policy.
"""

from __future__ import annotations

import copy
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

# Project-specific numerical rescaling factor (NOT a verified FX exchange rate)
LOAN_AMOUNT_RESCALE_FACTOR = 7.375

# Default technical validation bounds aligned with data/loan_default_npr_rescaled.csv.
# LoanAmount bounds are synchronized dynamically with feature_metadata.json on load.
NUMERICAL_RULES: dict[str, dict[str, Any]] = {
    "Age": {
        "label": "Age",
        "type": "int",
        "min": 18,
        "max": 69,
        "must_be_positive": True,
        "step": 1,
        "placeholder": "e.g. 38",
        "hint": "Range: 18 – 69 years",
    },
    "Income": {
        "label": "Income (NPR)",
        "type": "int",
        "min": 15000,
        "max": 149999,
        "must_be_positive": True,
        "step": 1,
        "placeholder": "e.g. 82000",
        "hint": "Range: 15,000 – 149,999 (demo scale; period undocumented)",
    },
    "LoanAmount": {
        "label": "Loan Amount (NPR)",
        "type": "float",
        "min": 100000.0,
        "max": 4999980.0,
        "must_be_positive": True,
        "step": 0.01,
        "placeholder": "e.g. 2550000",
        "hint": "Range: NPR 100,000 – 4,999,980 (project-specific scale)",
    },
    "CreditScore": {
        "label": "Credit Score",
        "type": "int",
        "min": 300,
        "max": 849,
        "must_be_positive": True,
        "step": 1,
        "placeholder": "e.g. 620",
        "hint": "Range: 300 – 849",
    },
    "MonthsEmployed": {
        "label": "Months Employed",
        "type": "int",
        "min": 0,
        "max": 119,
        "must_be_non_negative": True,
        "step": 1,
        "placeholder": "e.g. 60",
        "hint": "Range: 0 – 119 months",
    },
    "NumCreditLines": {
        "label": "Number of Credit Lines",
        "type": "int",
        "min": 1,
        "max": 4,
        "must_be_positive": True,
        "step": 1,
        "placeholder": "e.g. 2",
        "hint": "Range: 1 – 4 active lines",
    },
    "InterestRate": {
        "label": "Interest Rate (%)",
        "type": "float",
        "min": 2.0,
        "max": 25.0,
        "must_be_positive": True,
        "step": 0.01,
        "placeholder": "e.g. 13.5",
        "hint": "Range: 2.0 – 25.0%",
    },
    "LoanTerm": {
        "label": "Loan Term (Months)",
        "type": "int",
        "min": 12,
        "max": 60,
        "must_be_positive": True,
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
        "must_be_positive": True,
        "step": 0.01,
        "placeholder": "e.g. 0.45",
        "hint": "Range: 0.10 – 0.90",
    },
}

RISK_CATEGORIES_ORDER = ["Lower Risk", "Moderate Risk", "Elevated Risk", "High Risk"]


def _format_bound(val: int | float) -> str:
    if isinstance(val, int) or float(val).is_integer():
        return f"{int(val):,}"
    return f"{float(val):,.2f}"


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
        self.rescaling_factor: float = float(
            self.metadata.get("loan_amount_rescaling_factor", LOAN_AMOUNT_RESCALE_FACTOR)
        )

        # Keep LoanAmount/numerical rules synced with the saved model's exact training bounds
        self.numerical_rules: dict[str, dict[str, Any]] = copy.deepcopy(NUMERICAL_RULES)
        meta_bounds = self.metadata.get("numerical_bounds") or {}
        if isinstance(meta_bounds.get("LoanAmount"), dict):
            b = meta_bounds["LoanAmount"]
            lo = float(b["min"])
            hi = float(b["max"])
            self.numerical_rules["LoanAmount"]["min"] = lo
            self.numerical_rules["LoanAmount"]["max"] = hi
            self.numerical_rules["LoanAmount"]["hint"] = (
                f"Range: NPR {_format_bound(lo)} – {_format_bound(hi)} (project-specific scale)"
            )
            # Keep module-level default synced for templates reading NUMERICAL_RULES directly
            NUMERICAL_RULES["LoanAmount"]["min"] = lo
            NUMERICAL_RULES["LoanAmount"]["max"] = hi
            NUMERICAL_RULES["LoanAmount"]["hint"] = self.numerical_rules["LoanAmount"]["hint"]

        logger.info(
            "Loaded %s pipeline (threshold=%.2f, LoanAmount=[%.2f, %.2f]).",
            self.model_name,
            self.threshold,
            self.numerical_rules["LoanAmount"]["min"],
            self.numerical_rules["LoanAmount"]["max"],
        )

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
            "rescaling_factor": self.rescaling_factor,
            "dataset_file": self.metadata.get("dataset_file", "data/loan_default_npr_rescaled.csv"),
            "currency_disclaimer": self.metadata.get("currency_unit_disclaimer", ""),
        }

    def _parse_numerical_field(
        self, feature: str, raw_val: Any
    ) -> tuple[int | float | None, str | None]:
        """Parse and validate a single numerical borrower field safely."""
        rule = self.numerical_rules[feature]
        label = rule["label"]

        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            return None, f"{label} is required."

        if isinstance(raw_val, (bool, list, dict)):
            return None, f"{label} must be a valid number."

        if isinstance(raw_val, str):
            text = raw_val.strip()
            if text.lower() in {"nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "true", "false"}:
                return None, f"{label} must be a finite number."
            try:
                num_val = float(text)
            except ValueError:
                return None, f"{label} must be a valid number."
        else:
            try:
                num_val = float(raw_val)
            except (ValueError, TypeError):
                return None, f"{label} must be a valid number."

        if not math.isfinite(num_val):
            return None, f"{label} must be a finite number."

        if rule.get("must_be_positive") and num_val <= 0:
            return None, f"{label} must be greater than zero."
        if rule.get("must_be_non_negative") and num_val < 0:
            return None, f"{label} cannot be negative."

        if rule["type"] == "int":
            if not num_val.is_integer():
                return None, f"{label} must be a whole number."
            parsed_val: int | float = int(num_val)
        else:
            parsed_val = float(num_val)

        allowed_values = rule.get("allowed_values")
        if allowed_values is not None and parsed_val not in allowed_values:
            allowed_str = ", ".join(str(v) for v in allowed_values)
            return None, f"{label} must be one of: {allowed_str}."

        if parsed_val < rule["min"] or parsed_val > rule["max"]:
            return (
                None,
                f"{label} must be between {_format_bound(rule['min'])} and {_format_bound(rule['max'])}.",
            )

        return parsed_val, None

    def _parse_categorical_field(
        self, feature: str, raw_val: Any
    ) -> tuple[str | None, str | None]:
        """Parse and validate a single categorical field against allowed metadata values."""
        allowed = self.categorical_values[feature]
        if raw_val is None or not isinstance(raw_val, str) or raw_val.strip() == "":
            return None, f"Please select a valid value for {feature}."

        val = raw_val.strip()
        if val not in allowed:
            return None, f"Invalid option selected for {feature}."

        return val, None

    def validate_and_parse(
        self, payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """Validate and parse all 16 input fields strictly on the server side."""
        if not isinstance(payload, dict):
            return None, {"_form": "Invalid request format. Please submit valid form values."}

        errors: dict[str, str] = {}
        cleaned: dict[str, Any] = {}

        for feature in self.numerical_features:
            val, err = self._parse_numerical_field(feature, payload.get(feature))
            if err is not None:
                errors[feature] = err
            elif val is not None:
                cleaned[feature] = val

        for feature in self.categorical_features:
            val, err = self._parse_categorical_field(feature, payload.get(feature))
            if err is not None:
                errors[feature] = err
            elif val is not None:
                cleaned[feature] = val

        if errors:
            return None, errors
        return cleaned, {}

    def classify_risk(self, score: float) -> dict[str, str]:
        """Return logically consistent risk category and guidance synced to self.threshold."""
        if not isinstance(score, (int, float)) or not math.isfinite(score):
            raise ValueError("Model returned a non-finite risk score.")

        clamped = max(0.0, min(1.0, float(score)))
        threshold_pct = int(round(self.threshold * 100))
        low_cutoff = min(0.40, max(0.05, round(self.threshold - 0.15, 2)))
        high_cutoff = max(0.75, min(0.95, round(self.threshold + 0.15, 2)))
        low_pct = int(round(low_cutoff * 100))
        high_pct = int(round(high_cutoff * 100))

        if clamped < low_cutoff:
            return {
                "level": "Lower Risk",
                "tone": "low",
                "summary": (
                    f"This borrower profile scored below {low_pct}% (well under the {threshold_pct}% "
                    "decision threshold) and is classified as 'No Default' by the model."
                ),
                "guidance": "Proceed with standard document verification and normal underwriting review.",
            }
        if clamped < self.threshold:
            return {
                "level": "Moderate Risk",
                "tone": "moderate",
                "summary": (
                    f"This score is below the {threshold_pct}% threshold ('No Default'), "
                    "but close enough to warrant careful review as a borderline case."
                ),
                "guidance": "Review income stability, existing debt obligations, and repayment capacity carefully before deciding.",
            }
        if clamped < high_cutoff:
            return {
                "level": "Elevated Risk",
                "tone": "elevated",
                "summary": (
                    f"This score exceeds the {threshold_pct}% decision threshold and is flagged as 'Default' risk. "
                    "Scores in this range can still include false positives."
                ),
                "guidance": "Perform additional manual review, collateral or guarantor/co-signer assessment, and financial verification.",
            }
        return {
            "level": "High Risk",
            "tone": "high",
            "summary": (
                f"This profile scored at or above {high_pct}% and exceeded the {threshold_pct}% threshold, "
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
        raw_score = float(self.pipeline.predict_proba(input_df)[0, 1])
        if not math.isfinite(raw_score):
            raise RuntimeError("Prediction pipeline produced a non-finite score.")

        score = max(0.0, min(1.0, raw_score))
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
