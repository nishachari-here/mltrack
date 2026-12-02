import numpy as np

from train_model import classification_metrics, model_candidates


def test_classification_metrics_include_macro_and_per_class_results():
    actual = np.array([0, 0, 1, 1, 2, 2])
    predictions = np.array([0, 1, 1, 1, 2, 0])
    probabilities = np.array([
        [0.8, 0.1, 0.1],
        [0.4, 0.5, 0.1],
        [0.1, 0.8, 0.1],
        [0.2, 0.7, 0.1],
        [0.1, 0.2, 0.7],
        [0.5, 0.1, 0.4],
    ])

    metrics = classification_metrics(
        actual,
        predictions,
        probabilities,
        [0, 1, 2],
        elapsed_seconds=0.25,
        train_samples=24,
        feature_count=4,
    )

    assert metrics["accuracy"] == 4 / 6
    assert "roc_auc_ovr_macro" in metrics
    assert metrics["class_2_f1_score"] < 1
    assert metrics["confusion_true_2_pred_0"] == 1
    assert metrics["train_samples"] == 24


def test_classification_metrics_calculate_binary_roc_auc():
    actual = np.array([0, 0, 1, 1])
    predictions = np.array([0, 0, 1, 1])
    probabilities = np.array([
        [0.9, 0.1],
        [0.7, 0.3],
        [0.2, 0.8],
        [0.1, 0.9],
    ])

    metrics = classification_metrics(
        actual,
        predictions,
        probabilities,
        [0, 1],
        elapsed_seconds=0.1,
        train_samples=16,
        feature_count=3,
    )

    assert metrics["roc_auc_ovr_macro"] == 1


def test_demo_uses_multiple_estimators_and_varied_hyperparameters():
    first_dataset = model_candidates(0)
    second_dataset = model_candidates(1)

    assert {name for name, _, _ in first_dataset} == {
        "Logistic Regression",
        "Random Forest",
        "Gradient Boosting",
        "Support Vector Classifier",
    }
    assert first_dataset[1][2]["n_estimators"] != second_dataset[1][2]["n_estimators"]
    assert first_dataset[2][2]["learning_rate"] != second_dataset[2][2]["learning_rate"]
